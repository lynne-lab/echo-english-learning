from __future__ import annotations

import unittest
from unittest import mock

from sidecar.app import api


class ConversationAutoStopSettingsTests(unittest.TestCase):
    def _read(self, store: dict[str, str]) -> dict[str, object]:
        def get_setting(key: str, default: str | None = None) -> str | None:
            return store.get(key, default)

        with mock.patch.object(api.db, "get_setting", side_effect=get_setting):
            return api._conversation_settings()

    def test_defaults_to_enabled_with_1500ms(self) -> None:
        values = self._read({})
        self.assertTrue(values["conversation_auto_stop"])
        self.assertEqual(values["conversation_auto_stop_seconds"], 1.5)
        self.assertEqual(values["conversation_hint_seconds"], 20)

    def test_reads_stored_values(self) -> None:
        values = self._read(
            {
                "conversation_auto_stop": "0",
                "conversation_auto_stop_seconds": "3",
            }
        )
        self.assertFalse(values["conversation_auto_stop"])
        self.assertEqual(values["conversation_auto_stop_seconds"], 3.0)

    def test_clamps_invalid_seconds(self) -> None:
        values = self._read(
            {
                "conversation_auto_stop": "1",
                "conversation_auto_stop_seconds": "20",
                "conversation_hint_seconds": "120",
            }
        )
        self.assertEqual(values["conversation_auto_stop_seconds"], 10.0)
        self.assertEqual(values["conversation_hint_seconds"], 60)

    def test_patch_writes_settings(self) -> None:
        store: dict[str, str] = {}

        def get_setting(key: str, default: str | None = None) -> str | None:
            return store.get(key, default)

        def set_setting(key: str, value: str) -> None:
            store[key] = value

        with (
            mock.patch.object(api.db, "get_setting", side_effect=get_setting),
            mock.patch.object(api.db, "set_setting", side_effect=set_setting),
            mock.patch.object(api, "get_settings", return_value={}),
        ):
            api.patch_settings(
                api.SettingsPatch(
                    conversation_auto_stop=False,
                    conversation_auto_stop_seconds=2.5,
                    conversation_hint_seconds=45,
                )
            )

        self.assertEqual(store["conversation_auto_stop"], "0")
        self.assertEqual(store["conversation_auto_stop_seconds"], "2.5")
        self.assertEqual(store["conversation_hint_seconds"], "45")


if __name__ == "__main__":
    unittest.main()
