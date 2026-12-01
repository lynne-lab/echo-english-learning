from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from sidecar.app import dictation_api


SENTENCE = "He went to the park yesterday."


def grade(raw: str, translation: str = "他昨天去了公园。") -> dict | None:
    with patch.object(
        dictation_api.shadow_review, "llm_configured", return_value=True
    ), patch.object(
        dictation_api, "_translation_chat", return_value=raw
    ):
        return dictation_api.grade_translation(SENTENCE, translation)


class GradeTranslationTests(unittest.TestCase):
    def test_exact_translation(self) -> None:
        result = grade(
            json.dumps(
                {
                    "level": "exact",
                    "score": 96,
                    "comment": "意思完整。",
                    "missing": [],
                    "reference": "他昨天去了公园。",
                }
            )
        )
        self.assertEqual(result["level"], "exact")
        self.assertEqual(result["score"], 96)
        self.assertEqual(result["reference"], "他昨天去了公园。")

    def test_score_is_clamped_into_the_level_band(self) -> None:
        result = grade(
            json.dumps(
                {
                    "level": "exact",
                    "score": 75,
                    "comment": "",
                    "missing": [],
                    "reference": "他昨天去了公园。",
                }
            )
        )
        self.assertEqual(result["level"], "exact")
        self.assertEqual(result["score"], 90)

    def test_level_is_derived_from_score_when_missing(self) -> None:
        result = grade(
            json.dumps(
                {
                    "score": 55,
                    "comment": "",
                    "missing": [],
                    "reference": "他昨天去了公园。",
                }
            )
        )
        self.assertEqual(result["level"], "partial")
        self.assertEqual(result["score"], 55)

    def test_invalid_level_and_score_fall_back_to_midpoint(self) -> None:
        result = grade(
            json.dumps(
                {
                    "level": "unknown",
                    "score": "bad",
                    "comment": "有偏差。",
                    "missing": [],
                    "reference": "他昨天去了公园。",
                }
            )
        )
        self.assertEqual(result["level"], "partial")
        self.assertEqual(result["score"], 54)

    def test_missing_items_are_limited_and_deduplicated(self) -> None:
        result = grade(
            json.dumps(
                {
                    "level": "partial",
                    "score": 50,
                    "comment": "",
                    "missing": ["时间", "地点", "时间", "人物"],
                    "reference": "他昨天去了公园。",
                }
            )
        )
        self.assertEqual(result["missing"], ["时间", "地点", "人物"])

    def test_fenced_json_is_parsed(self) -> None:
        result = grade(
            '```json\n'
            + json.dumps(
                {
                    "level": "wrong",
                    "score": 10,
                    "comment": "完全无关。",
                    "missing": [],
                    "reference": "他昨天去了公园。",
                },
                ensure_ascii=False,
            )
            + '\n```'
        )
        self.assertEqual(result["level"], "wrong")
        self.assertEqual(result["score"], 10)

    def test_llm_failure_returns_none(self) -> None:
        with patch.object(
            dictation_api.shadow_review, "llm_configured", return_value=True
        ), patch.object(
            dictation_api, "_translation_chat", side_effect=RuntimeError("offline")
        ):
            self.assertIsNone(
                dictation_api.grade_translation(SENTENCE, "他去了公园。")
            )

    def test_unconfigured_llm_returns_none(self) -> None:
        with patch.object(
            dictation_api.shadow_review, "llm_configured", return_value=False
        ):
            self.assertIsNone(
                dictation_api.grade_translation(SENTENCE, "他去了公园。")
            )


if __name__ == "__main__":
    unittest.main()
