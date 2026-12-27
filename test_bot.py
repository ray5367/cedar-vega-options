"""Unit tests for the pure helpers in bot.py (no network)."""
import unittest
from datetime import datetime, timezone

import bot


class TestHelpers(unittest.TestCase):
    def test_occ_symbol(self):
        sym = bot.occ("SPY", datetime(2027, 1, 8), "C", 740)
        self.assertEqual(sym, "SPY270108C00740000")
        sym = bot.occ("SPY", datetime(2027, 1, 8), "P", 730)
        self.assertEqual(sym, "SPY270108P00730000")

    def test_nearest_strike(self):
        self.assertEqual(bot.nearest([48000, 50000, 52000], 49771), 50000)
        self.assertEqual(bot.nearest([1500, 1600, 1700], 1590), 1600)

    def test_fmt_strike(self):
        self.assertEqual(bot.fmt_strike(50000.0), "50000")
        self.assertEqual(bot.fmt_strike(0.5), "0.5")

    def test_nyse_closed_weekend(self):
        saturday = datetime(2027, 1, 2, 15, 0, tzinfo=timezone.utc)
        self.assertFalse(bot.nyse_open(saturday))

    def test_nyse_closed_new_year(self):
        jan1 = datetime(2027, 1, 1, 15, 0, tzinfo=timezone.utc)  # Friday
        self.assertFalse(bot.nyse_open(jan1))

    def test_nyse_open_monday_session(self):
        monday = datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)  # 10:00 NY
        self.assertTrue(bot.nyse_open(monday))

    def test_nyse_closed_before_open(self):
        early = datetime(2026, 12, 28, 13, 0, tzinfo=timezone.utc)  # 08:00 NY
        self.assertFalse(bot.nyse_open(early))

    def test_budgets_capped(self):
        total = sum(bot.BUDGETS.values())
        self.assertLessEqual(total, 3000)  # <=3% of $100k premium at risk

    def test_exit_multipliers(self):
        self.assertGreater(bot.TP_MULT, 1.0)
        self.assertLess(bot.SL_MULT, 1.0)
        self.assertLess(bot.DAY_LOSS, 0)
        self.assertGreater(bot.DAY_GAIN, 0)


if __name__ == "__main__":
    unittest.main()
