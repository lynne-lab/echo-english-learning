from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from sidecar.app import conversation, transcribe


SCENARIO = {"setting": "casual everyday small talk"}


class NormaliseFeedbackTests(unittest.TestCase):
    def test_keeps_context_and_issues(self) -> None:
        feedback = conversation._normalise_feedback(
            {
                "context_fit": "GOOD",
                "context_note": "直接回答了问题。",
                "grammar_correct": True,
                "issues": [
                    {
                        "original": "I go",
                        "correction": "I went",
                        "note": "昨天的事用过去式。",
                    }
                ],
                "corrected": "I went to the park yesterday.",
            },
            "I go to the park yesterday.",
        )
        self.assertEqual(feedback["context_fit"], "good")
        self.assertEqual(feedback["context_note"], "直接回答了问题。")
        self.assertFalse(feedback["grammar_correct"])
        self.assertEqual(feedback["issues"][0]["correction"], "I went")
        self.assertEqual(feedback["corrected"], "I went to the park yesterday.")

    def test_limits_issues_to_three_and_drops_empty_corrections(self) -> None:
        feedback = conversation._normalise_feedback(
            {
                "issues": [
                    {"original": "a", "correction": "A"},
                    {"original": "b", "correction": ""},
                    {"original": "c", "correction": "C"},
                    {"original": "d", "correction": "D"},
                    {"original": "e", "correction": "E"},
                ],
                "corrected": "fixed",
            },
            "original",
        )
        self.assertEqual(len(feedback["issues"]), 3)

    def test_corrected_falls_back_to_original_when_clean(self) -> None:
        feedback = conversation._normalise_feedback(
            {"grammar_correct": True, "context_fit": "good"},
            "  It is fine.  ",
        )
        self.assertEqual(feedback["corrected"], "It is fine.")

    def test_empty_feedback_is_dropped(self) -> None:
        self.assertEqual(conversation._normalise_feedback({}, "hello"), {})
        self.assertEqual(conversation._normalise_feedback(None, "hello"), {})

    def test_unknown_fit_is_ignored(self) -> None:
        feedback = conversation._normalise_feedback(
            {"context_fit": "excellent", "corrected": "Hello there."},
            "hello there",
        )
        self.assertEqual(feedback["context_fit"], "")

    def test_chinese_translation_is_kept_without_english_correction(self) -> None:
        feedback = conversation._normalise_feedback(
            {
                "context_fit": "good",
                "context_note": "你想说的是…，英文可以说…",
                "grammar_correct": True,
                "issues": [],
                "corrected": "",
                "translation": "I couldn't put it into words earlier.",
            },
            "我刚刚不知道怎么说。",
        )
        self.assertEqual(
            feedback["translation"], "I couldn't put it into words earlier."
        )
        self.assertEqual(feedback["corrected"], "")

    def test_translation_is_dropped_for_english_speech(self) -> None:
        feedback = conversation._normalise_feedback(
            {
                "context_fit": "good",
                "translation": "I went to the park.",
            },
            "I went to the park.",
        )
        self.assertEqual(feedback["translation"], "")


class ConversationModelTests(unittest.TestCase):
    def test_en_model_maps_to_multilingual_twin(self) -> None:
        with patch.object(
            transcribe.db, "get_setting", return_value="small.en"
        ):
            self.assertEqual(transcribe.conversation_model_size(), "small")
        with patch.object(
            transcribe.db, "get_setting", return_value="base.en"
        ):
            self.assertEqual(transcribe.conversation_model_size(), "base")

    def test_multilingual_setting_is_reused(self) -> None:
        with patch.object(
            transcribe.db, "get_setting", return_value="medium"
        ):
            self.assertEqual(transcribe.conversation_model_size(), "medium")
        with patch.object(
            transcribe.db, "get_setting", return_value=None
        ):
            self.assertEqual(transcribe.conversation_model_size(), "small")


SETTINGS = {"base_url": "http://llm.test", "api_key": "key", "model": "model"}


class ReplyTextTests(unittest.TestCase):
    def test_latest_utterance_is_sent_to_the_model(self) -> None:
        captured: dict = {}

        def fake_chat(**kwargs):
            captured.update(kwargs)
            return "Nice! Which park did you go to?"

        with patch.object(conversation, "llm_settings", return_value=SETTINGS), patch.object(
            conversation,
            "_history",
            return_value=[{"role": "assistant", "content": "What did you do?"}],
        ), patch.object(conversation.llm, "chat", side_effect=fake_chat):
            reply = conversation._reply_text(
                "conversation-id",
                SCENARIO,
                "intermediate",
                "I went to the park yesterday.",
            )

        self.assertEqual(reply, "Nice! Which park did you go to?")
        last = captured["messages"][-1]
        self.assertEqual(
            last, {"role": "user", "content": "I went to the park yesterday."}
        )

    def test_empty_reply_raises(self) -> None:
        with patch.object(conversation, "llm_settings", return_value=SETTINGS), patch.object(
            conversation, "_history", return_value=[]
        ), patch.object(conversation.llm, "chat", return_value="   "):
            with self.assertRaises(Exception):
                conversation._reply_text(
                    "conversation-id", SCENARIO, "intermediate", "Hello."
                )


class FeedbackForTests(unittest.TestCase):
    def test_parses_json_feedback(self) -> None:
        raw = json.dumps(
            {
                "context_fit": "good",
                "context_note": "直接回答了问题。",
                "grammar_correct": False,
                "issues": [
                    {
                        "original": "I go",
                        "correction": "I went",
                        "note": "过去的事情用一般过去时。",
                    }
                ],
                "corrected": "I went to the park yesterday.",
            }
        )
        captured: dict = {}

        def fake_chat_json(messages, **_kwargs):
            captured["messages"] = messages
            return raw

        with patch.object(conversation, "_chat_json", side_effect=fake_chat_json):
            feedback = conversation._feedback_for(
                SCENARIO,
                "intermediate",
                "What did you do?",
                "I go to the park yesterday.",
            )

        self.assertEqual(feedback["context_fit"], "good")
        self.assertEqual(feedback["issues"][0]["correction"], "I went")
        prompt = captured["messages"][0]["content"]
        self.assertIn("What did you do?", prompt)
        self.assertIn("I go to the park yesterday.", prompt)

    def test_failure_returns_empty_feedback(self) -> None:
        with patch.object(
            conversation, "_chat_json", side_effect=conversation.llm.LLMError("boom")
        ), patch.object(conversation, "llm_settings", return_value=SETTINGS), patch.object(
            conversation.llm, "chat", side_effect=RuntimeError("offline")
        ):
            feedback = conversation._feedback_for(
                SCENARIO, "intermediate", "Previous?", "Hello."
            )
        self.assertEqual(feedback, {})


if __name__ == "__main__":
    unittest.main()
