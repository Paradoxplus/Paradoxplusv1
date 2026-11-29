import json
import unittest
from datetime import datetime, timezone

from paradoxplus.database import _json_safe


class DatabaseHelperTests(unittest.TestCase):
    def test_snapshot_values_are_json_serializable(self):
        value = {
            "created_at": datetime(2026, 11, 29, tzinfo=timezone.utc),
            "nested": {"items": [1, {"ok": True}]},
            "jsonb": '[{"url":"https://example.invalid"}]',
        }
        encoded = json.dumps(_json_safe(value))
        decoded = json.loads(encoded)
        self.assertEqual(decoded["created_at"], "2026-11-29T00:00:00+00:00")
        self.assertEqual(decoded["nested"]["items"][1]["ok"], True)
        self.assertEqual(decoded["jsonb"][0]["url"], "https://example.invalid")


if __name__ == "__main__":
    unittest.main()
