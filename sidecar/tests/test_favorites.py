from __future__ import annotations

import tempfile
import unittest
import uuid
from pathlib import Path

from sidecar.app import config, db, favorites_api


class FavoritesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        for sub in ("media", "recordings", "clips", "logs", "models"):
            (self.root / sub).mkdir()
        config.init(self.root)
        db.init_db()

        self.material_id = uuid.uuid4().hex
        self.sentence_id = uuid.uuid4().hex
        media = self.root / "media" / "test.mp3"
        media.write_bytes(b"fake audio")
        now = db.now_iso()
        with db.get_conn() as conn:
            conn.execute(
                """
                INSERT INTO materials
                    (id, title, source_type, source_url, file_path, media_type,
                     duration, status, stage, progress, language, created_at,
                     updated_at)
                VALUES (?, 'Test material', 'local', NULL, ?, 'audio', 10,
                        'ready', NULL, 1, 'en', ?, ?)
                """,
                (self.material_id, str(media), now, now),
            )
            conn.execute(
                """
                INSERT INTO sentences
                    (id, material_id, idx, start, end, text, original_text, words_json)
                VALUES (?, ?, 0, 0, 2, 'How are you today?', NULL, NULL)
                """,
                (self.sentence_id, self.material_id),
            )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _add(self) -> dict:
        return favorites_api.add_favorite(
            favorites_api.FavoriteCreate(sentence_id=self.sentence_id)
        )

    def test_add_and_list_favorite(self) -> None:
        favorite = self._add()
        self.assertEqual(favorite["text"], "How are you today?")
        self.assertEqual(favorite["material_title"], "Test material")
        self.assertTrue(favorite["available"])

        listed = favorites_api.list_favorites()
        self.assertEqual(len(listed), 1)
        self.assertTrue(listed[0]["available"])
        self.assertEqual(favorites_api.favorite_ids(), [self.sentence_id])

        # Adding the same sentence again is idempotent.
        again = self._add()
        self.assertEqual(again["id"], favorite["id"])
        self.assertEqual(len(favorites_api.list_favorites()), 1)

    def test_favorite_survives_material_deletion_but_audio_is_unavailable(self) -> None:
        self._add()
        with db.get_conn() as conn:
            conn.execute(
                "DELETE FROM materials WHERE id = ?", (self.material_id,)
            )
        listed = favorites_api.list_favorites()
        self.assertEqual(len(listed), 1)
        self.assertFalse(listed[0]["available"])
        self.assertEqual(listed[0]["text"], "How are you today?")

    def test_remove_one(self) -> None:
        self._add()
        result = favorites_api.remove_favorite(self.sentence_id)
        self.assertTrue(result["ok"])
        self.assertEqual(favorites_api.list_favorites(), [])

    def test_bulk_remove(self) -> None:
        self._add()
        result = favorites_api.remove_many(
            favorites_api.FavoritesRemove(sentence_ids=[self.sentence_id])
        )
        self.assertEqual(result["removed"], 1)
        self.assertEqual(favorites_api.favorite_ids(), [])

    def test_unknown_sentence_is_rejected(self) -> None:
        with self.assertRaises(Exception):
            favorites_api.add_favorite(
                favorites_api.FavoriteCreate(sentence_id="missing")
            )


if __name__ == "__main__":
    unittest.main()
