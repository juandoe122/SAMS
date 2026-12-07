import unittest

import numpy as np

from app.face_recognition.matcher import cosine_similarity, decide, match_probe, score_gallery


class MatcherTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(0)
        self.rng = rng
        self.person_a = rng.normal(size=128).astype(np.float32)
        self.person_b = rng.normal(size=128).astype(np.float32)
        self.stranger = rng.normal(size=128).astype(np.float32)
        noisy_a = self.person_a + 0.05 * rng.normal(size=128)
        self.gallery = {
            "a": np.stack([self.person_a, noisy_a]),
            "b": self.person_b.reshape(1, -1),
        }

    def test_cosine_basics(self):
        v = self.person_a
        self.assertAlmostEqual(cosine_similarity(v, v), 1.0, places=5)
        self.assertAlmostEqual(cosine_similarity(v, -v), -1.0, places=5)
        self.assertAlmostEqual(cosine_similarity(v, 5 * v), 1.0, places=5)

    def test_exact_match_is_accepted(self):
        result = match_probe(self.person_a, self.gallery)
        self.assertTrue(result.matched)
        self.assertEqual(result.candidate_id, "a")
        self.assertEqual(result.reason, "match")
        self.assertAlmostEqual(result.score, 1.0, places=4)

    def test_unknown_person_is_rejected_not_guessed(self):
        result = match_probe(self.stranger, self.gallery)
        self.assertFalse(result.matched)
        self.assertEqual(result.reason, "below_threshold")
        self.assertLess(result.score, 0.363)

    def test_strict_threshold_rejects_noisy_probe(self):
        probe = self.person_a + 0.5 * self.rng.normal(size=128)
        self.assertTrue(match_probe(probe, self.gallery, threshold=0.3).matched)
        self.assertFalse(match_probe(probe, self.gallery, threshold=0.999).matched)

    def test_person_score_is_best_template(self):
        scores = score_gallery(self.person_a, self.gallery)
        self.assertAlmostEqual(scores["a"], 1.0, places=4)

    def test_margin_flags_ambiguous_candidates(self):
        twin = self.person_a + 0.02 * self.rng.normal(size=128)
        gallery = {"a": self.person_a.reshape(1, -1), "twin": twin.reshape(1, -1)}
        probe = self.person_a + 0.01 * self.rng.normal(size=128)
        self.assertTrue(match_probe(probe, gallery, margin=0.0).matched)
        result = match_probe(probe, gallery, margin=0.2)
        self.assertFalse(result.matched)
        self.assertEqual(result.reason, "ambiguous")

    def test_empty_gallery(self):
        self.assertEqual(match_probe(self.person_a, {}).reason, "no_templates")
        self.assertEqual(match_probe(self.person_a, {"x": np.empty((0, 128))}).reason, "no_templates")

    def test_zero_vector_does_not_crash_or_match(self):
        result = match_probe(np.zeros(128, dtype=np.float32), self.gallery)
        self.assertFalse(result.matched)
        self.assertEqual(result.score, 0.0)

    def test_decide_reports_second_score(self):
        result = decide({"a": 0.9, "b": 0.5})
        self.assertEqual(result.candidate_id, "a")
        self.assertEqual(result.second_score, 0.5)


if __name__ == "__main__":
    unittest.main()