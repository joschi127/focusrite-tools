"""Hardware-free tests for the switcher configuration (tools/switcher/switcher_config.py).

Run: python -m unittest discover tests
"""
import os
import sys
import tempfile
import unittest

SWITCHER_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "switcher")
sys.path.insert(0, SWITCHER_DIR)

import switcher_config as sc  # noqa: E402

DEFAULT_CONFIG_PATH = os.path.join(SWITCHER_DIR, "config.default.yml")


def write_yaml(directory, text):
    path = os.path.join(directory, "config.yml")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


class ConfigLoadingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def load(self, text=None):
        path = write_yaml(self.tmp.name, text) if text is not None else os.path.join(self.tmp.name, "missing.yml")
        return sc.load_config(DEFAULT_CONFIG_PATH, path)

    def test_defaults_without_config_yml(self):
        config, loaded = self.load()
        self.assertEqual(loaded, {})
        self.assertEqual(sc.get_backend(config), "legacy")  # compatible with existing installations
        self.assertEqual(config["network"]["port_range"], [49670, 50000])
        self.assertEqual(config["fc2"], {"identity_file": None, "host": None, "wait_seconds": 60})
        self.assertIn("computer", config["profiles"])
        self.assertIn("standalone", config["profiles_fc2"])

    def test_existing_legacy_config_yml_keeps_working(self):
        config, loaded = self.load("network:\n    client_key: '12345678'\n    last_successful_port: 49670\n")
        self.assertEqual(sc.get_backend(config), "legacy")
        self.assertEqual(config["network"]["client_key"], "12345678")
        self.assertEqual(config["network"]["host"], "127.0.0.1")
        self.assertEqual(loaded, {"network": {"client_key": "12345678", "last_successful_port": 49670}})
        self.assertEqual(sc.legacy_profile(config, "computer"),
                         ['<set devid="{{devid}}"><item id="6" value="System Playback"/></set>'])

    def test_null_values_fall_back_to_defaults(self):
        config, _ = self.load("backend: ~\nfc2:\n    wait_seconds: ~\n    host: 192.168.5.80\n")
        self.assertEqual(sc.get_backend(config), "legacy")
        self.assertEqual(config["fc2"]["wait_seconds"], 60)
        self.assertEqual(config["fc2"]["host"], "192.168.5.80")

    def test_profile_in_config_yml_replaces_default_profile(self):
        config, _ = self.load("backend: fc2\nprofiles_fc2:\n    computer:\n        Mixes/0/Gain: -6\n"
                              "    night:\n        Mixes/0/Mute: true\n")
        self.assertEqual(sc.get_backend(config), "fc2")
        self.assertEqual(sc.fc2_profile(config, "computer"), {"Mixes/0/Gain": -6})
        self.assertEqual(sc.fc2_profile(config, "night"), {"Mixes/0/Mute": True})
        self.assertIn("Mixes/0/Channels/0/Gain", sc.fc2_profile(config, "standalone"))  # default kept

    def test_unknown_backend_and_override(self):
        config, _ = self.load("backend: foo\n")
        with self.assertRaises(sc.ConfigError):
            sc.get_backend(config)
        self.assertEqual(sc.get_backend(config, "fc2"), "fc2")

    def test_invalid_yaml_in_config_yml_is_ignored_with_warning(self):
        config, loaded = self.load("network: [unclosed\n")
        self.assertEqual(loaded, {})
        self.assertEqual(sc.get_backend(config), "legacy")

    def test_missing_default_config_is_an_error(self):
        with self.assertRaises(sc.ConfigError):
            sc.load_config(os.path.join(self.tmp.name, "nope.yml"), os.path.join(self.tmp.name, "config.yml"))


class DefaultProfilesTest(unittest.TestCase):
    """The default FC2 profiles mirror the legacy presets "System Playback" and "8 Channel Analogue"."""

    def setUp(self):
        self.config = sc.merge_config(sc.load_yaml(DEFAULT_CONFIG_PATH, required=True), {})

    def test_computer_profile(self):
        profile = sc.fc2_profile(self.config, "computer")
        for output in range(1, 7):
            self.assertEqual(profile["Outputs/{}/RoutedSource".format(output)], "Mix A")
        for channel in range(8):  # Analogue 1-8 off
            self.assertEqual(profile["Mixes/0/Channels/{}/Gain".format(channel)], -128)
        for channel in (8, 9):  # Playback 1/2 at unity, unmuted
            self.assertEqual(profile["Mixes/0/Channels/{}/Gain".format(channel)], 0)
            self.assertIs(profile["Mixes/0/Channels/{}/Mute".format(channel)], False)

    def test_standalone_profile(self):
        profile = sc.fc2_profile(self.config, "standalone")
        for output in range(1, 7):
            self.assertEqual(profile["Outputs/{}/RoutedSource".format(output)], "Mix A")
        for channel in range(10):  # Analogue 1-8 and Playback 1/2 at unity, unmuted
            self.assertEqual(profile["Mixes/0/Channels/{}/Gain".format(channel)], 0)
            self.assertIs(profile["Mixes/0/Channels/{}/Mute".format(channel)], False)


class ProfileValidationTest(unittest.TestCase):
    def config(self, profiles):
        return sc.merge_config({"profiles_fc2": profiles}, {})

    def test_missing_profile(self):
        with self.assertRaises(sc.ConfigError):
            sc.fc2_profile(self.config({}), "computer")
        with self.assertRaises(sc.ConfigError):
            sc.legacy_profile(sc.merge_config({"profiles": {}}, {}), "computer")

    def test_profile_must_be_a_map_of_scalars(self):
        with self.assertRaises(sc.ConfigError):
            sc.fc2_profile(self.config({"p": ["Mixes/0/Gain"]}), "p")
        with self.assertRaises(sc.ConfigError):
            sc.fc2_profile(self.config({"p": {"Mixes/0/Gain": None}}), "p")
        with self.assertRaises(sc.ConfigError):
            sc.fc2_profile(self.config({"p": {"Mixes/0/Gain": [1, 2]}}), "p")

    def test_leading_and_trailing_slashes_are_removed(self):
        self.assertEqual(sc.fc2_profile(self.config({"p": {"/Mixes/0/Gain/": 0}}), "p"), {"Mixes/0/Gain": 0})


class Fc2SettingsTest(unittest.TestCase):
    def settings(self, fc2, **overrides):
        config = sc.merge_config({"fc2": {"identity_file": None, "host": None, "wait_seconds": 60}}, {"fc2": fc2})
        return sc.fc2_settings(config, os.path.join(os.sep, "opt", "switcher"), **overrides)

    def test_identity_next_to_config_by_default(self):
        identity, host, wait = self.settings({})
        self.assertEqual(identity, os.path.join(os.sep, "opt", "switcher", "fc2_identity.json"))
        self.assertIsNone(host)
        self.assertEqual(wait, 60.0)

    def test_relative_and_absolute_identity_and_overrides(self):
        identity, _, _ = self.settings({"identity_file": "keys/id.json"})
        self.assertEqual(identity, os.path.join(os.sep, "opt", "switcher", "keys", "id.json"))
        absolute = os.path.join(os.sep, "etc", "id.json")
        identity, host, _ = self.settings({"identity_file": "x.json", "host": "127.0.0.1"},
                                          identity_override=absolute, host_override="192.168.5.80")
        self.assertEqual(identity, absolute)
        self.assertEqual(host, "192.168.5.80")

    def test_wait_seconds(self):
        self.assertEqual(self.settings({"wait_seconds": 0})[2], 0.0)
        self.assertEqual(self.settings({"wait_seconds": -5})[2], 0.0)
        with self.assertRaises(sc.ConfigError):
            self.settings({"wait_seconds": "soon"})


if __name__ == "__main__":
    unittest.main()
