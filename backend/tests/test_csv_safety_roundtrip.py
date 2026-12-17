import unittest

from services.csv_safety import csv_safe_cell, csv_unguard_cell


class CsvSafetyRoundtripTests(unittest.TestCase):
    def test_literal_apostrophes_survive_export_and_import(self):
        for prefix in ("", "'", "''", "'''", "'" * 100):
            for value in ("-1st Edition", "=literal", "+1", "@Tag", "\t-1", " =literal", "Pikachu", ""):
                original = prefix + value
                with self.subTest(original=original):
                    self.assertEqual(csv_unguard_cell(csv_safe_cell(original)), original)

    def test_locale_formula_prefixes_are_guarded(self):
        for value in ("＝1+1", "＋1", "－1", "＠SUM(A1)", " ＝1+1"):
            with self.subTest(value=value):
                self.assertEqual(csv_safe_cell(value), "'" + value)
                self.assertEqual(csv_unguard_cell(csv_safe_cell(value)), value)


if __name__ == '__main__':
    unittest.main()
