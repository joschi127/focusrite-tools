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
