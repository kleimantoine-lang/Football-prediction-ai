import unittest

from src.statistics.audacious_bets import extract_recorded_prices


class AudaciousBetSafetyTests(unittest.TestCase):
    def test_only_real_recorded_decimal_odds_are_returned(self):
        rows = [
            (1, "2026-12-13", "League", "A", "B",
             '{"over_2.5":0.55}', '{"Winamax":{"over_2.5":2.4,"btts":1}}'),
            (2, "2026-12-14", "League", "C", "D",
             "{}", '{"Betclic":{"over_1.5":"3.1","unknown":"bad"}}'),
        ]
        result = extract_recorded_prices(rows)
        self.assertEqual([item["Cote"] for item in result], [3.1, 2.4])
        self.assertEqual(result[0]["Bookmaker"], "Betclic")

    def test_no_prices_means_no_fabricated_picks(self):
        self.assertEqual(extract_recorded_prices([]), [])

    def test_flat_legacy_odds_are_not_misread_as_bookmaker_prices(self):
        rows = [(1, "2026-12-13", "League", "A", "B", "{}", '{"over_2.5":2.2}')]
        self.assertEqual(extract_recorded_prices(rows), [])


if __name__ == "__main__":
    unittest.main()
