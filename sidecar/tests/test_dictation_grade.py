from __future__ import annotations

import unittest

from sidecar.app.dictation_api import grade_text


class SubstitutionTests(unittest.TestCase):
    def test_wrong_word_counts_once(self) -> None:
        result = grade_text("Would it be possible?", "would we be possible")
        self.assertEqual(result["word_correct"], 3)
        self.assertEqual(result["scored_total"], 4)
        self.assertAlmostEqual(result["accuracy"], 0.75)
        self.assertEqual(result["errors"]["missing"], 0)
        self.assertEqual(result["errors"]["extra"], 0)
        self.assertEqual(result["errors"]["wrong"], 1)
        wrong = [token for token in result["tokens"] if token["kind"] == "wrong"]
        self.assertEqual(len(wrong), 1)
        self.assertEqual(wrong[0]["expected"], "it")
        self.assertEqual(wrong[0]["actual"], "we")

    def test_tokens_follow_sentence_order(self) -> None:
        result = grade_text("Would it be possible?", "would we be possible")
        expected_words = [
            token["expected"]
            for token in result["tokens"]
            if token["expected"] is not None
        ]
        self.assertEqual(expected_words, ["Would", "it", "be", "possible"])


class ErrorCountTests(unittest.TestCase):
    def test_extra_word_still_dilutes_accuracy(self) -> None:
        result = grade_text("Would it be possible?", "would it be possible now")
        self.assertEqual(result["scored_total"], 5)
        self.assertAlmostEqual(result["accuracy"], 0.8)
        self.assertEqual(result["errors"]["extra"], 1)

    def test_missing_words_are_counted(self) -> None:
        result = grade_text("She went to the park", "she went park")
        self.assertEqual(result["word_total"], 5)
        self.assertEqual(result["scored_total"], 5)
        self.assertAlmostEqual(result["accuracy"], 0.6)
        self.assertEqual(result["errors"]["missing"], 2)

    def test_similar_spelling_is_a_typo(self) -> None:
        result = grade_text("Would it be possible?", "wold it be possble")
        self.assertEqual(result["errors"]["typo"], 2)
        self.assertEqual(result["errors"]["wrong"], 0)
        self.assertAlmostEqual(result["accuracy"], 0.5)


if __name__ == "__main__":
    unittest.main()
