import unittest

from src.statistics.data_quality import EDITABLE_FIELDS, parse_non_negative_integer


class DataQualityValidationTests(unittest.TestCase):
    def test_blank_remains_unknown(self):
        self.assertIsNone(parse_non_negative_integer(""))
        self.assertIsNone(parse_non_negative_integer("   "))

    def test_zero_is_distinct_from_null(self):
        self.assertEqual(parse_non_negative_integer("0"), 0)
        self.assertIsNone(parse_non_negative_integer(""))

    def test_non_negative_integer_is_accepted(self):
        self.assertEqual(parse_non_negative_integer("90"), 90)

    def test_negative_and_decimal_values_are_rejected(self):
        with self.assertRaises(ValueError):
            parse_non_negative_integer("-1")
        with self.assertRaises(ValueError):
            parse_non_negative_integer("1.5")

    def test_editable_fields_are_explicitly_whitelisted(self):
        self.assertEqual(len(EDITABLE_FIELDS), 8)
        self.assertNotIn("player_name", EDITABLE_FIELDS)


if __name__ == "__main__":
    unittest.main()
