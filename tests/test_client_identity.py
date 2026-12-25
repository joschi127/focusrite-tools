"""Hardware-free tests for tools/lib/client_identity.py. Run: python -m unittest discover tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "lib"))

import client_identity  # noqa: E402
import focusrite_client  # noqa: E402


class ClientIdentityTest(unittest.TestCase):
    def test_default_client_name(self):
        self.assertEqual(client_identity.default_client_name("AUDIOBOY"), "focusrite-tools-audioboy")
        self.assertEqual(client_identity.default_client_name("Dev-NAS i.local"), "focusrite-tools-devnasi")
        self.assertEqual(client_identity.default_client_name("---"), "focusrite-tools-unknown")
        self.assertEqual(client_identity.default_client_name("A" * 20), "focusrite-tools-" + "a" * 15)

    def test_default_client_name_uses_host_name(self):
        self.assertTrue(client_identity.default_client_name().startswith("focusrite-tools-"))

    def test_generate_client_key(self):
        key = client_identity.generate_client_key()
        self.assertRegex(key, r"^[0-9]{8}$")

    def test_legacy_client_reexports_shared_helpers(self):
        self.assertIs(focusrite_client.default_client_name, client_identity.default_client_name)
        self.assertIs(focusrite_client.generate_client_key, client_identity.generate_client_key)


if __name__ == "__main__":
    unittest.main()
