"""Hardware-free tests for tools/lib/fc2_client.py (OCP.1 encoding, naming). Run: python -m unittest discover tests"""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "lib"))

import fc2_client as fc2  # noqa: E402


class CodecTest(unittest.TestCase):
    def test_string_round_trip_counts_code_points(self):
        data = fc2.Writer().string("Mix Ä €").bytes()
        self.assertEqual(struct.unpack(">H", data[:2])[0], 7)  # code points, not bytes
        self.assertEqual(fc2.Reader(data).string(), "Mix Ä €")

    def test_command_and_message_framing(self):
        params = fc2.Writer().f32(-10.0)
        command = fc2.build_command(7, 6066, 4, 2, params)
        self.assertEqual(struct.unpack(">IIIHHB", command[:17]), (21, 7, 6066, 4, 2, 1))
        message = fc2.build_message(fc2.PDU_COMMAND_RRQ, [command])
        self.assertEqual(message[0], 0x3B)
        self.assertEqual(struct.unpack(">HIBH", message[1:10]), (1, 9 + len(command), 1, 1))

    def test_parse_messages_keeps_incomplete_rest(self):
        response = struct.pack(">IIBB", 14, 7, 0, 1) + struct.pack(">f", -10.0)
        message = fc2.build_message(fc2.PDU_RESPONSE, [response])
        keepalive = fc2.build_message(fc2.PDU_KEEPALIVE, [struct.pack(">H", 5)])
        messages, rest = fc2.parse_messages(message + keepalive + message[:5])
        self.assertEqual([m[0] for m in messages], [fc2.PDU_RESPONSE, fc2.PDU_KEEPALIVE])
        self.assertEqual(messages[0][1][0], response)
        self.assertEqual(rest, message[:5])

    def test_class_name_uses_most_specific_known_class(self):
        self.assertEqual(fc2.class_name((1, 1, 1, 5)), "OcaGain")
        self.assertEqual(fc2.class_name((1, 1, 1, 1, 1)), "OcaBooleanActuator")
        self.assertEqual(fc2.class_name((1, 1, 3, 65535, 1)), "OcaBlock")  # custom subclass

    def test_default_client_name(self):
        self.assertEqual(fc2.default_client_name("AUDIOBOY"), "focusrite-tools-audioboy")
        self.assertEqual(fc2.default_client_name("Dev-NAS i.local"), "focusrite-tools-devnasi")
        self.assertEqual(fc2.default_client_name("---"), "focusrite-tools-unknown")


if __name__ == "__main__":
    unittest.main()


class FindServerTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "fc2_identity.json")
        self.identity = fc2.Fc2Identity.create(self.path)
        self.mdns_server = fc2.Fc2Server("192.168.5.80", 58323, 58322, "ab" * 32, "mdns")
        self.orig = (fc2.discover, fc2._port_open, fc2.resolve_host)
        fc2.discover = lambda timeout=5.0, host=None: self.mdns_server
        fc2.resolve_host = lambda host: "10.0.0.5" if host == "audioboy" else host

    def tearDown(self):
        fc2.discover, fc2._port_open, fc2.resolve_host = self.orig

    def test_mdns_result_is_remembered_and_used_directly_by_host_name(self):
        fc2._port_open = lambda host, port, timeout=1.0: True
        self.assertEqual(fc2.find_server(None, self.identity).name, "mdns")
        reloaded = fc2.Fc2Identity.load(self.path)
        self.assertEqual(reloaded.server["publicKeyHex"], "ab" * 32)
        fc2.discover = lambda timeout=5.0, host=None: self.fail("mDNS must not be used")
        server = fc2.find_server("audioboy", reloaded)
        self.assertEqual((server.host, server.secure_port, server.name), ("10.0.0.5", 58322, "direct"))

    def test_closed_port_falls_back_to_mdns(self):
        self.identity.remember_server(self.mdns_server)
        fc2._port_open = lambda host, port, timeout=1.0: False
        self.assertEqual(fc2.find_server("192.168.5.80", self.identity).name, "mdns")
