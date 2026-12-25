"""Hardware-free tests for the switcher's FC2 backend and pairing helpers (fake client, no network).

Run: python -m unittest discover tests
"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "tools", "lib"))
sys.path.insert(0, os.path.join(ROOT, "tools", "switcher"))

import fc2_backend as backend  # noqa: E402
import fc2_pairing  # noqa: E402
from fc2_client import Fc2Error, Fc2NotPairedError, Fc2Object, Fc2Server  # noqa: E402

POSITIONS = ["None", "Mix A", "Mix B", "Mix C", "Mix D", "Mix E"]
CLASSES = {"Outputs/1/RoutedSource": "OcaSwitch", "Mixes/0/Channels/0/Gain": "OcaGain",
           "Mixes/0/Channels/0/Mute": "OcaMute", "Mixes/0/Name": "OcaStringSensor"}


class FakeClient:
    """Stands in for fc2_client.Fc2Client: objects by path, values in a dict, records set_many calls."""

    def __init__(self, values, apply_sets=True):
        self.values = dict(values)
        self.apply_sets = apply_sets
        self.sets = []

    def resolve(self, path):
        if path not in CLASSES:
            raise Fc2Error("Object not found: {}".format(path))
        return Fc2Object(path, 1, (1,), CLASSES[path])

    def position_names(self, path):
        return POSITIONS

    def get_many(self, paths):
        return {p: self.values[p] for p in paths}

    def set_many(self, values):
        self.sets.append(dict(values))
        if self.apply_sets:
            for path, value in values.items():
                self.values[path] = POSITIONS.index(value) if isinstance(value, str) else value


class ValuesMatchTest(unittest.TestCase):
    def test_switch_by_name_and_number(self):
        self.assertTrue(backend.values_match("OcaSwitch", 1, "Mix A", POSITIONS))
        self.assertFalse(backend.values_match("OcaSwitch", 0, "Mix A", POSITIONS))
        self.assertTrue(backend.values_match("OcaSwitch", 2, 2))
        self.assertTrue(backend.values_match("OcaSwitch", 2, "2"))

    def test_gain_with_tolerance_and_bool(self):
        self.assertTrue(backend.values_match("OcaGain", -127.99, -128))
        self.assertFalse(backend.values_match("OcaGain", -6.0, 0))
        self.assertTrue(backend.values_match("OcaMute", False, False))
        self.assertFalse(backend.values_match("OcaMute", True, False))


class ProfileTest(unittest.TestCase):
    profile = {"Outputs/1/RoutedSource": "Mix A", "Mixes/0/Channels/0/Gain": -128, "Mixes/0/Channels/0/Mute": False}

    def test_plan_reads_without_writing(self):
        client = FakeClient({"Outputs/1/RoutedSource": 1, "Mixes/0/Channels/0/Gain": 0.0,
                             "Mixes/0/Channels/0/Mute": False})
        entries = backend.plan(client, self.profile)
        self.assertEqual(client.sets, [])
        self.assertEqual([e["matches"] for e in entries], [True, False, True])
        lines = backend.describe_plan(entries)
        self.assertEqual(lines[0], "    Outputs/1/RoutedSource: Mix A (1) -> Mix A")
        self.assertEqual(lines[1], "    Mixes/0/Channels/0/Gain: 0 -> -128  (change)")

    def test_plan_rejects_unknown_path_position_and_read_only_objects(self):
        client = FakeClient({})
        for profile in ({"Outputs/9/RoutedSource": "Mix A"}, {"Outputs/1/RoutedSource": "Mix Z"},
                        {"Mixes/0/Name": "x"}):
            with self.assertRaises(Fc2Error):
                backend.plan(client, profile)
        self.assertEqual(client.sets, [])

    def test_apply_sets_all_values_in_one_batch_and_verifies(self):
        client = FakeClient({"Outputs/1/RoutedSource": 0, "Mixes/0/Channels/0/Gain": 0.0,
                             "Mixes/0/Channels/0/Mute": True})
        self.assertEqual(backend.apply_profile(client, self.profile, log=lambda *_: None, force=False), [])
        self.assertEqual(client.sets, [self.profile])

    def test_apply_forced_writes_a_nearby_value_first(self):
        client = FakeClient({"Outputs/1/RoutedSource": 1, "Mixes/0/Channels/0/Gain": -128.0,
                             "Mixes/0/Channels/0/Mute": False})
        self.assertEqual(backend.apply_profile(client, self.profile, log=lambda *_: None), [])
        self.assertEqual(len(client.sets), 2)
        nudge, final = client.sets
        self.assertEqual(final, self.profile)
        for path, value in nudge.items():
            self.assertNotEqual(value, self.profile[path] if path != "Outputs/1/RoutedSource" else 1, path)

    def test_apply_reports_mismatches(self):
        client = FakeClient({"Outputs/1/RoutedSource": 0, "Mixes/0/Channels/0/Gain": 0.0,
                             "Mixes/0/Channels/0/Mute": True}, apply_sets=False)
        mismatches = backend.apply_profile(client, self.profile, log=lambda *_: None)
        self.assertEqual(len(mismatches), 3)
        self.assertIn("Outputs/1/RoutedSource: expected Mix A, read back None (0)", mismatches)


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class ConnectTest(unittest.TestCase):
    server = Fc2Server("127.0.0.1", 58322, 58323, "00")

    def make_client_factory(self, error=None):
        created = []

        class Client:
            def __init__(self, server, identity):
                self.closed = False
                created.append(self)

            def connect(self):
                if error:
                    raise error

            def close(self):
                self.closed = True

        return Client, created

    def test_retries_until_server_appears(self):
        clock = FakeClock()
        attempts = []

        def discover_fn(timeout, host):
            attempts.append(host)
            clock.now += timeout
            if len(attempts) < 3:
                raise Fc2Error("not found")
            return self.server

        factory, created = self.make_client_factory()
        client = backend.connect(None, "127.0.0.1", 60, log=lambda *_: None, discover_fn=discover_fn,
                                 client_factory=factory, sleep=clock.sleep, clock=clock)
        self.assertIs(client, created[0])
        self.assertEqual(attempts, ["127.0.0.1"] * 3)

    def test_gives_up_after_wait_seconds(self):
        clock = FakeClock()

        def discover_fn(timeout, host):
            clock.now += timeout
            raise Fc2Error("not found")

        factory, _ = self.make_client_factory()
        with self.assertRaises(Fc2Error) as ctx:
            backend.connect(None, None, 20, log=lambda *_: None, discover_fn=discover_fn, client_factory=factory,
                            sleep=clock.sleep, clock=clock)
        self.assertIn("waited 20 s", str(ctx.exception))
        self.assertGreaterEqual(clock.now, 20)

    def test_not_paired_is_not_retried(self):
        clock = FakeClock()
        factory, created = self.make_client_factory(Fc2NotPairedError("404"))
        with self.assertRaises(backend.PairingRequired):
            backend.connect(None, None, 60, log=lambda *_: None, discover_fn=lambda timeout, host: self.server,
                            client_factory=factory, sleep=clock.sleep, clock=clock, identity_path="x.json")
        self.assertEqual(len(created), 1)
        self.assertTrue(created[0].closed)

    def test_missing_identity_file_requires_pairing(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(backend.PairingRequired) as ctx:
                backend.load_identity(os.path.join(tmp, "fc2_identity.json"))
            self.assertIn("pair", str(ctx.exception))
            self.assertFalse(os.path.exists(os.path.join(tmp, "fc2_identity.json")))  # not created at runtime


class PairingHelpersTest(unittest.TestCase):
    def test_find_qr_hex(self):
        payload = "ab" * 64
        self.assertEqual(fc2_pairing.find_qr_hex(["https://example.com", " {} ".format(payload)]), payload)
        self.assertIsNone(fc2_pairing.find_qr_hex(["abc", "zz" * 64, "", None]))


if __name__ == "__main__":
    unittest.main()
