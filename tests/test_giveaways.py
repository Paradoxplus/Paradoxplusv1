import unittest
from paradoxplus.cogs.giveaways import duration_ms


class GiveawayDurationTests(unittest.TestCase):
    def test_valid_durations(self):
        self.assertEqual(duration_ms("30m"), 30 * 60_000)
        self.assertEqual(duration_ms("2h"), 2 * 60 * 60_000)
        self.assertEqual(duration_ms("1d"), 24 * 60 * 60_000)

    def test_rejects_invalid_or_out_of_range_durations(self):
        for value in ("0m", "30s", "31d", "2 hours", "abc", "-1h"):
            with self.subTest(value=value):
                self.assertIsNone(duration_ms(value))


if __name__ == "__main__":
    unittest.main()
