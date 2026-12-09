import unittest
from datetime import timedelta

from app.face_recognition.matcher import MatchResult, classify, decide
from app.utils.attendance_rules import status_for_elapsed


class AttendanceRulesTests(unittest.TestCase):
    def test_present_within_window_and_late_after(self):
        self.assertEqual(status_for_elapsed(timedelta(minutes=0), 15), "present")
        self.assertEqual(status_for_elapsed(timedelta(minutes=15), 15), "present")
        self.assertEqual(status_for_elapsed(timedelta(minutes=15, seconds=1), 15), "late")
        self.assertEqual(status_for_elapsed(timedelta(hours=2), 15), "late")

    def test_zero_minute_window(self):
        self.assertEqual(status_for_elapsed(timedelta(seconds=1), 0), "late")


class ClassifyTests(unittest.TestCase):
    THRESHOLD = 0.4
    BAND = 0.05

    def test_confident_match(self):
        self.assertEqual(classify(decide({"a": 0.8, "b": 0.1}, self.THRESHOLD), self.THRESHOLD, self.BAND), "match")

    def test_just_below_threshold_goes_to_review(self):
        result = decide({"a": 0.37, "b": 0.1}, self.THRESHOLD)
        self.assertEqual(classify(result, self.THRESHOLD, self.BAND), "review")

    def test_boundary_of_review_band(self):
        at_floor = decide({"a": 0.35}, self.THRESHOLD)
        below_floor = decide({"a": 0.349}, self.THRESHOLD)
        self.assertEqual(classify(at_floor, self.THRESHOLD, self.BAND), "review")
        self.assertEqual(classify(below_floor, self.THRESHOLD, self.BAND), "unknown")

    def test_far_below_threshold_is_unknown(self):
        self.assertEqual(classify(decide({"a": 0.1}, self.THRESHOLD), self.THRESHOLD, self.BAND), "unknown")

    def test_ambiguous_is_never_assigned(self):
        result = decide({"a": 0.80, "b": 0.78}, self.THRESHOLD, margin=0.1)
        self.assertEqual(result.reason, "ambiguous")
        self.assertEqual(classify(result, self.THRESHOLD, self.BAND), "ambiguous")

    def test_no_templates_is_unknown(self):
        self.assertEqual(classify(decide({}, self.THRESHOLD), self.THRESHOLD, self.BAND), "unknown")

    def test_zero_band_disables_review(self):
        result = decide({"a": 0.399}, self.THRESHOLD)
        self.assertEqual(classify(result, self.THRESHOLD, 0.0), "unknown")

class RateAndWeekTests(unittest.TestCase):
    def test_rate_counts_present_and_late_as_attended(self):
        from app.utils.attendance_rules import attendance_rate

        self.assertAlmostEqual(attendance_rate(2, 1, 1), 0.75)
        self.assertEqual(attendance_rate(0, 0, 0), None)
        self.assertEqual(attendance_rate(0, 0, 3), 0.0)
        self.assertEqual(attendance_rate(4, 0, 0), 1.0)

    def test_week_starts_on_monday(self):
        from datetime import date

        from app.utils.attendance_rules import week_start

        self.assertEqual(week_start(date(2026, 12, 9)), date(2026, 12, 7))  # Rabu -> Senin
        self.assertEqual(week_start(date(2026, 12, 7)), date(2026, 12, 7))  # Senin
        self.assertEqual(week_start(date(2026, 12, 13)), date(2026, 12, 7))  # Minggu
        
if __name__ == "__main__":
    unittest.main()