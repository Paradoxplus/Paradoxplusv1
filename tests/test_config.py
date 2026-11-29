import os
import unittest
from unittest.mock import patch

from paradoxplus.config import Settings


class SettingsTests(unittest.TestCase):
    def test_defaults_and_migration_gate(self):
        with patch.dict(os.environ, {"DISCORD_TOKEN": "test-token"}, clear=True):
            settings = Settings.from_env()
        self.assertEqual(settings.discord_token, "test-token")
        self.assertEqual(settings.owner_id, 1367968697884606524)
        self.assertEqual(settings.port, 8080)
        self.assertFalse(settings.migration_enabled)

    def test_migration_gate_requires_explicit_true(self):
        with patch.dict(os.environ, {"DISCORD_TOKEN": "test-token", "PYTHON_MIGRATION_ENABLE": "true"}, clear=True):
            self.assertTrue(Settings.from_env().migration_enabled)

    def test_missing_token_is_rejected(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "DISCORD_TOKEN"):
                Settings.from_env()


if __name__ == "__main__":
    unittest.main()
