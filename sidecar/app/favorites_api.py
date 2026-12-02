from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import db

router = APIRouter(prefix="/api/favorites", tags=["favorites"])


def _favorite_payload(row: Any, available: bool) -> dict[str, Any]:
    return {
        "id": row["id"],
        "sentence_id": row["sentence_id"],
        "material_id": row["material_id"],
        "material_title": row["material_title"],
        "text": row["text"],
        "start": row["start"],
        "end": row["end"],
        "created_at": row["created_at"],
        "available": available,
    }


def _available_sentence_ids(conn: Any) -> set[str]:
    rows = conn.execute(
        """
        SELECT s.id, m.file_path
        FROM sentences s
        JOIN materials m ON m.id = s.material_id
        """
    ).fetchall()
    available: set[str] = set()
    for row in rows:
        path = row["file_path"]
        if not path:
            continue
        try:
            if Path(path).is_file():
                available.add(row["id"])
        except OSError:
            continue
    return available


@router.get("")
def list_favorites() -> list[dict[str, Any]]:
    with db.get_conn() as conn:
        rows = conn.execute(
            """
            SELECT * FROM sentence_favorites
            ORDER BY created_at DESC, rowid DESC
            """
        ).fetchall()
        available = _available_sentence_ids(conn)
    return [
        _favorite_payload(row, row["sentence_id"] in available) for row in rows
    ]


@router.get("/ids")
def favorite_ids() -> list[str]:
    with db.get_conn() as conn:
        return [
            row["sentence_id"]
            for row in conn.execute(
                "SELECT sentence_id FROM sentence_favorites"
            ).fetchall()
        ]


class FavoriteCreate(BaseModel):
    sentence_id: str = Field(min_length=1, max_length=128)


@router.post("")
def add_favorite(payload: FavoriteCreate) -> dict[str, Any]:
    with db.get_conn() as conn:
        sentence = conn.execute(
            """
            SELECT s.*, m.title AS material_title
            FROM sentences s
            JOIN materials m ON m.id = s.material_id
            WHERE s.id = ?
            """,
            (payload.sentence_id,),
        ).fetchone()
        if not sentence:
            raise HTTPException(status_code=404, detail="句子不存在")

        existing = conn.execute(
            "SELECT * FROM sentence_favorites WHERE sentence_id = ?",
            (payload.sentence_id,),
        ).fetchone()
        if existing:
            return _favorite_payload(existing, True)

        favorite_id = uuid.uuid4().hex
        conn.execute(
            """
            INSERT INTO sentence_favorites
                (id, sentence_id, material_id, material_title, text,
                 start, end, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                favorite_id,
                sentence["id"],
                sentence["material_id"],
                sentence["material_title"],
                sentence["text"],
                sentence["start"],
                sentence["end"],
                db.now_iso(),
            ),
        )
        row = conn.execute(
            "SELECT * FROM sentence_favorites WHERE id = ?", (favorite_id,)
        ).fetchone()
    return _favorite_payload(row, True)


class FavoritesRemove(BaseModel):
    sentence_ids: list[str] = Field(default_factory=list)


@router.post("/remove")
def remove_many(payload: FavoritesRemove) -> dict[str, int]:
    ids = [str(item) for item in payload.sentence_ids if str(item).strip()]
    if not ids:
        return {"removed": 0}
    placeholders = ",".join("?" for _ in ids)
    with db.get_conn() as conn:
        cursor = conn.execute(
            f"DELETE FROM sentence_favorites WHERE sentence_id IN ({placeholders})",
            tuple(ids),
        )
    return {"removed": int(cursor.rowcount or 0)}


@router.delete("/{sentence_id}")
def remove_favorite(sentence_id: str) -> dict[str, bool]:
    with db.get_conn() as conn:
        conn.execute(
            "DELETE FROM sentence_favorites WHERE sentence_id = ?",
            (sentence_id,),
        )
    return {"ok": True}
