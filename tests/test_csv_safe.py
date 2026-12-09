import unittest

from app.utils.csv_safe import safe_cell


class SafeCellTests(unittest.TestCase):
    def test_formula_prefixes_are_neutralized(self):
        for dangerous in ("=1+1", "+SUM(A1)", "-2+3", "@cmd", '=HYPERLINK("http://x")'):
            self.assertEqual(safe_cell(dangerous), "'" + dangerous)

    def test_leading_whitespace_and_control_characters(self):
        self.assertEqual(safe_cell(" =1+1"), "' =1+1")
        self.assertEqual(safe_cell("\t=1+1"), "'\t=1+1")
        self.assertEqual(safe_cell("\r=1+1"), "'\r=1+1")
        self.assertEqual(safe_cell("\n=1+1"), "'\n=1+1")

    def test_normal_text_is_unchanged(self):
        for text in ("Budi Santoso", "DEMO101", "Budi - Santoso", "a=b", "2026-12-07", ""):
            self.assertEqual(safe_cell(text), text)

    def test_non_strings_are_unchanged(self):
        self.assertEqual(safe_cell(5), 5)
        self.assertEqual(safe_cell(66.7), 66.7)
        self.assertIsNone(safe_cell(None))


if __name__ == "__main__":
    unittest.main()