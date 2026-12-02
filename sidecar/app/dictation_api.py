from __future__ import annotations

import difflib
import json
import random
import re
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from . import db, llm, shadow_review

router = APIRouter(prefix="/api/dictation", tags=["dictation"])

WORD_RE = re.compile(r"[A-Za-z]+(?:['’\-][A-Za-z]+)*|\d+(?:[.,]\d+)*")
PUNCT_RE = re.compile(r"[.!?,;:…]")

STOPWORDS = {
    "the", "a", "an", "this", "that", "these", "those", "is", "are", "was",
    "were", "be", "been", "being", "am", "do", "does", "did", "have", "has",
    "had", "of", "to", "in", "on", "at", "for", "with", "and", "or", "but",
    "so", "if", "then", "i", "you", "he", "she", "it", "we", "they", "me",
    "him", "her", "us", "them", "my", "your", "his", "its", "our", "their",
    "will", "would", "can", "could", "should", "may", "might", "must", "not",
    "no", "yes", "as", "by", "from", "about", "into", "over", "after",
    "before", "up", "down", "out", "off", "than", "too", "very", "just",
    "also", "there", "here", "what", "which", "who", "whom", "whose", "when",
    "where", "why", "how", "some", "any", "all", "one", "two", "more", "most",
}


def _pair_replace(
    expected_words: list[str], actual_words: list[str]
) -> list[tuple[str | None, str | None, float]]:
    # Match similar spellings first, then pair whatever is left in order as
    # wrong words. Without the second step a substitution like it → we became
    # "missing" + "extra", which counted the same mistake twice in accuracy.
    assigned: list[tuple[str, str, float] | None] = [None] * len(expected_words)
    used: set[int] = set()
    for position, expected in enumerate(expected_words):
        best_index = None
        best_ratio = 0.0
        for index, actual in enumerate(actual_words):
            if index in used:
                continue
            ratio = difflib.SequenceMatcher(
                None, expected.lower(), actual.lower(), autojunk=False
            ).ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                best_index = index
        if best_index is not None and best_ratio >= 0.55:
            used.add(best_index)
            assigned[position] = (expected, actual_words[best_index], best_ratio)

    unmatched_positions = [i for i, pair in enumerate(assigned) if pair is None]
    unmatched_actual = [i for i in range(len(actual_words)) if i not in used]
    for position, actual_index in zip(unmatched_positions, unmatched_actual):
        assigned[position] = (
            expected_words[position],
            actual_words[actual_index],
            0.0,
        )
        used.add(actual_index)

    pairs: list[tuple[str | None, str | None, float]] = []
    for position, pair in enumerate(assigned):
        if pair is not None:
            pairs.append(pair)
        else:
            pairs.append((expected_words[position], None, 0.0))
    for index, actual in enumerate(actual_words):
        if index not in used:
            pairs.append((None, actual, 0.0))
    return pairs


def grade_text(expected: str, actual: str) -> dict[str, Any]:
    expected_words = WORD_RE.findall(expected)
    actual_words = WORD_RE.findall(actual)
    matcher = difflib.SequenceMatcher(
        None,
        [word.lower() for word in expected_words],
        [word.lower() for word in actual_words],
        autojunk=False,
    )

    tokens: list[dict[str, Any]] = []
    errors = {"missing": 0, "extra": 0, "typo": 0, "wrong": 0, "punctuation": 0}
    correct = 0

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                tokens.append(
                    {
                        "kind": "correct",
                        "expected": expected_words[i1 + offset],
                        "actual": actual_words[j1 + offset],
                    }
                )
                correct += 1
        elif tag == "delete":
            for index in range(i1, i2):
                tokens.append(
                    {"kind": "missing", "expected": expected_words[index], "actual": None}
                )
                errors["missing"] += 1
        elif tag == "insert":
            for index in range(j1, j2):
                tokens.append(
                    {"kind": "extra", "expected": None, "actual": actual_words[index]}
                )
                errors["extra"] += 1
        else:
            pairs = _pair_replace(expected_words[i1:i2], actual_words[j1:j2])
            for expected_word, actual_word, ratio in pairs:
                if expected_word is not None and actual_word is not None:
                    kind = "typo" if ratio >= 0.55 else "wrong"
                    tokens.append(
                        {
                            "kind": kind,
                            "expected": expected_word,
                            "actual": actual_word,
                            "similarity": round(ratio, 2),
                        }
                    )
                    errors[kind] += 1
                elif expected_word is not None:
                    tokens.append(
                        {"kind": "missing", "expected": expected_word, "actual": None}
                    )
                    errors["missing"] += 1
                else:
                    tokens.append(
                        {"kind": "extra", "expected": None, "actual": actual_word}
                    )
                    errors["extra"] += 1

    expected_punct = "".join(PUNCT_RE.findall(expected))
    actual_punct = "".join(PUNCT_RE.findall(actual))
    punctuation_ok = expected_punct == actual_punct
    if not punctuation_ok:
        errors["punctuation"] = 1

    word_total = len(expected_words)
    scored_total = word_total + errors["extra"]
    accuracy = (correct / scored_total) if scored_total else (1.0 if not expected.strip() else 0.0)

    return {
        "tokens": tokens,
        "accuracy": round(accuracy, 4),
        "word_total": word_total,
        "word_correct": correct,
        "scored_total": scored_total,
        "errors": errors,
        "punctuation_ok": punctuation_ok,
        "expected_punctuation": expected_punct,
        "actual_punctuation": actual_punct,
    }


def _cloze_segments(text: str, rng: random.Random) -> list[dict[str, Any]]:
    matches = list(WORD_RE.finditer(text))
    if len(matches) <= 1:
        return [{"text": text, "blank": False}]

    words = [match.group(0) for match in matches]
    candidates = [
        index
        for index, word in enumerate(words)
        if len(word) >= 4 and word.lower() not in STOPWORDS
    ]
    if len(candidates) < 2:
        candidates = [index for index, word in enumerate(words) if len(word) >= 3]
    if not candidates:
        candidates = list(range(len(words)))

    target = max(1, min(len(candidates), round(len(words) * 0.3)))
    target = min(target, len(words) - 1)
    blank_indices = set(rng.sample(candidates, target)) if target > 0 else set()

    segments: list[dict[str, Any]] = []
    cursor = 0
    for index, match in enumerate(matches):
        if index not in blank_indices:
            continue
        prefix = text[cursor : match.start()]
        if prefix:
            segments.append({"text": prefix, "blank": False})
        segments.append({"text": match.group(0), "blank": True})
        cursor = match.end()
    tail = text[cursor:]
    if tail:
        segments.append({"text": tail, "blank": False})
    return segments or [{"text": text, "blank": False}]


TRANSLATION_LEVEL_RANGES = {
    "exact": (90, 100),
    "good": (70, 89),
    "partial": (40, 69),
    "wrong": (0, 39),
}
TRANSLATION_LEVEL_ALIASES = {
    "exact": "exact",
    "完全正确": "exact",
    "正确": "exact",
    "good": "good",
    "基本正确": "good",
    "partial": "partial",
    "部分正确": "partial",
    "wrong": "wrong",
    "理解错误": "wrong",
    "错误": "wrong",
    "完全错误": "wrong",
    "完全不正确": "wrong",
}


def _parse_json_object(text: str) -> dict[str, Any]:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start >= 0 and end > start:
        cleaned = cleaned[start : end + 1]
    try:
        data = json.loads(cleaned)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _translation_chat(messages: list[dict[str, str]], max_tokens: int = 450) -> str:
    settings = shadow_review.llm_settings()
    kwargs = {
        "base_url": settings["base_url"],
        "api_key": settings["api_key"],
        "model": settings["model"],
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0.2,
        "timeout": 60,
    }
    try:
        return llm.chat(**kwargs, response_format={"type": "json_object"})
    except llm.LLMError as exc:
        lower = str(exc).lower()
        if "response_format" in lower or "http 400" in lower:
            return llm.chat(**kwargs)
        raise


def grade_translation(
    sentence: str, translation: str
) -> dict[str, Any] | None:
    """Ask the configured LLM how well a Chinese translation conveys the sentence.

    The level is the UI's main signal; the score is clamped into that level's
    band so the two can never contradict each other.
    """
    if not shadow_review.llm_configured():
        return None
    prompt = f"""英文原句：{sentence}
学习者的中文翻译：{translation}

判断译文是否准确传达了原句意思。只评价“有没有听懂”，不评价中文文采、语序或同义表达。
只输出一个 JSON 对象，不要 Markdown、不要额外文字：
{{
  "level": "exact" | "good" | "partial" | "wrong",
  "score": 0-100,
  "comment": "简体中文一两句点评：哪里对，哪里漏掉或译错",
  "missing": ["遗漏或误解的关键信息，最多 3 条"],
  "reference": "自然、准确的中文参考译文"
}}

标准（以“中文读者能否得到与原句相同的信息”为准，不要求逐字对应英语的时态、语态或冠词）：
- exact 完全正确：人物、动作、时间、数量、关系等关键信息完整准确，允许不同的自然说法；例如把现在完成进行时译成“她在这家公司工作五年了”也算完全正确，90-100 分
- good 基本正确：主要意思正确，只漏掉或模糊了次要细节，70-89 分
- partial 部分正确：只理解了一部分，漏掉或误解了关键信息，40-69 分
- wrong 理解错误：与原句意思不符或基本无关，0-39 分

参考译文必须与英文原句对应，不要添加原文没有的信息。"""
    try:
        raw = _translation_chat(
            [
                {
                    "role": "system",
                    "content": "你是英语听力理解评分员，只输出 JSON。",
                },
                {"role": "user", "content": prompt},
            ]
        )
    except Exception:  # noqa: BLE001 - grading is optional, never block submission
        return None

    data = _parse_json_object(raw)
    if not data:
        return None

    raw_level = str(data.get("level") or "").strip().lower()
    level = TRANSLATION_LEVEL_ALIASES.get(raw_level)
    try:
        score = int(round(float(data.get("score"))))
    except (TypeError, ValueError):
        score = None
    if level is None and score is not None:
        if score >= 90:
            level = "exact"
        elif score >= 70:
            level = "good"
        elif score >= 40:
            level = "partial"
        else:
            level = "wrong"
    level = level or "partial"
    low, high = TRANSLATION_LEVEL_RANGES[level]
    if score is None:
        score = (low + high) // 2
    score = max(low, min(high, score))

    missing: list[str] = []
    raw_missing = data.get("missing")
    if isinstance(raw_missing, list):
        for entry in raw_missing:
            text = str(entry).strip()
            if text and text not in missing:
                missing.append(text)
            if len(missing) >= 3:
                break

    return {
        "level": level,
        "score": score,
        "comment": str(data.get("comment") or "").strip(),
        "missing": missing,
        "reference": str(data.get("reference") or "").strip(),
    }


def _session_summary(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "material_id": row["material_id"],
        "material_title": row["material_title"],
        "mode": row["mode"],
        "item_count": row["item_count"],
        "completed_count": row["completed_count"],
        "correct_count": row["correct_count"],
        "word_total": row["word_total"],
        "scored_total": row["scored_total"],
        "word_correct": row["word_correct"],
        "accuracy": row["accuracy"],
        "created_at": row["created_at"],
        "completed_at": row["completed_at"],
        "last_index": (
            row["last_index"] if "last_index" in row.keys() else 0
        ),
        "last_active_at": (
            row["last_active_at"]
            if "last_active_at" in row.keys()
            else row["created_at"]
        ),
        "draft_text": (
            row["draft_text"] if "draft_text" in row.keys() else None
        ),
        "completed": bool(row["completed_at"])
        or row["completed_count"] >= row["item_count"],
    }


def _session_payload(row: Any, include_items: bool = True) -> dict[str, Any]:
    payload = _session_summary(row)
    payload["translation_available"] = shadow_review.llm_configured()
    if include_items:
        payload["items"] = json.loads(row["items_json"])
    return payload


def _dictation_progress(material_id: str, mode: str) -> dict[str, Any]:
    """Sequential progress: the first sentence not yet attempted in this mode."""
    sentences = db.list_sentences(material_id)
    total = len(sentences)
    if total == 0:
        return {"total": 0, "completed": 0, "next_idx": 0, "restart": False}

    with db.get_conn() as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT a.sentence_id
            FROM dictation_attempts a
            JOIN dictation_sessions s ON s.id = a.session_id
            WHERE a.material_id = ? AND s.mode = ?
            """,
            (material_id, mode),
        ).fetchall()
    attempted = {row["sentence_id"] for row in rows}
    completed = sum(1 for sentence in sentences if sentence["id"] in attempted)

    if completed >= total:
        return {
            "total": total,
            "completed": completed,
            "next_idx": 0,
            "restart": True,
        }

    next_idx = next(
        (
            int(sentence["idx"])
            for sentence in sentences
            if sentence["id"] not in attempted
        ),
        0,
    )
    return {
        "total": total,
        "completed": completed,
        "next_idx": next_idx,
        "restart": False,
    }


@router.get("/progress")
def dictation_progress(
    material_id: str, mode: str = "full"
) -> dict[str, Any]:
    if mode not in ("full", "cloze"):
        raise HTTPException(status_code=400, detail="不支持的默写方式")
    if not db.get_material(material_id):
        raise HTTPException(status_code=404, detail="素材不存在")
    return _dictation_progress(material_id, mode)


class CreateSession(BaseModel):
    material_id: str
    mode: str = Field(pattern="^(full|cloze)$")
    count: int = Field(default=10, ge=0, le=200)


@router.post("/sessions")
def create_session(payload: CreateSession) -> dict[str, Any]:
    material = db.get_material(payload.material_id)
    if not material:
        raise HTTPException(status_code=404, detail="素材不存在")
    if material["status"] != "ready":
        raise HTTPException(status_code=400, detail="素材还在处理中，暂时不能默写")

    sentences = db.list_sentences(payload.material_id)
    if not sentences:
        raise HTTPException(status_code=400, detail="这个素材还没有可默写的句子")

    if 0 < payload.count < len(sentences):
        progress = _dictation_progress(payload.material_id, payload.mode)
        start_idx = int(progress["next_idx"])
        start_pos = next(
            (
                position
                for position, sentence in enumerate(sentences)
                if int(sentence["idx"]) >= start_idx
            ),
            0,
        )
        # Continue from the first unfinished sentence; at the end of the
        # material the session is simply shorter than the requested count.
        chosen = sentences[start_pos : start_pos + payload.count]
        if not chosen:
            chosen = sentences[: payload.count]
    else:
        chosen = sentences

    session_id = uuid.uuid4().hex
    now = db.now_iso()
    items: list[dict[str, Any]] = []
    for sentence in chosen:
        item = {
            "sentence_id": sentence["id"],
            "idx": sentence["idx"],
            "start": sentence["start"],
            "end": sentence["end"],
            "text": sentence["text"],
        }
        if payload.mode == "cloze":
            rng = random.Random(f"{session_id}:{sentence['id']}")
            item["cloze_segments"] = _cloze_segments(sentence["text"], rng)
        items.append(item)

    with db.get_conn() as conn:
        # Starting a new session supersedes any older unfinished one.
        conn.execute(
            """
            UPDATE dictation_sessions
            SET completed_at = COALESCE(completed_at, ?)
            WHERE completed_at IS NULL
            """,
            (now,),
        )
        conn.execute(
            """
            INSERT INTO dictation_sessions
                (id, material_id, material_title, mode, item_count, items_json,
                 completed_count, correct_count, word_total, scored_total,
                 word_correct, accuracy, created_at, completed_at,
                 last_index, last_active_at)
            VALUES (?, ?, ?, ?, ?, ?, 0, 0, 0, 0, 0, 0, ?, NULL, 0, ?)
            """,
            (
                session_id,
                material["id"],
                material["title"],
                payload.mode,
                len(items),
                json.dumps(items, ensure_ascii=False),
                now,
                now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM dictation_sessions WHERE id = ?", (session_id,)
        ).fetchone()
    return _session_payload(row)


class PositionSave(BaseModel):
    index: int = Field(ge=0)
    draft_text: str | None = None


@router.get("/active")
def active_session() -> dict[str, Any] | None:
    """The most recently touched unfinished session, if any."""
    with db.get_conn() as conn:
        row = conn.execute(
            """
            SELECT s.*
            FROM dictation_sessions s
            JOIN materials m ON m.id = s.material_id
            WHERE s.completed_at IS NULL
            ORDER BY COALESCE(s.last_active_at, s.created_at) DESC
            LIMIT 1
            """
        ).fetchone()
        if not row:
            return None
        attempts = conn.execute(
            "SELECT sentence_id FROM dictation_attempts WHERE session_id = ?",
            (row["id"],),
        ).fetchall()

    payload = _session_payload(row)
    attempted = {attempt["sentence_id"] for attempt in attempts}
    # Sessions created before v0.8 have last_index=0; fall back to the first
    # sentence the learner has not submitted yet.
    if payload["last_index"] == 0 and attempted:
        first_open = next(
            (
                index
                for index, item in enumerate(payload["items"])
                if item["sentence_id"] not in attempted
            ),
            None,
        )
        if first_open is not None:
            payload["last_index"] = first_open
    return payload


@router.patch("/sessions/{session_id}/position")
def save_position(
    session_id: str, payload: PositionSave
) -> dict[str, Any]:
    now = db.now_iso()
    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT item_count FROM dictation_sessions WHERE id = ?",
            (session_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="默写记录不存在")
        index = min(payload.index, max(0, int(row["item_count"]) - 1))
        conn.execute(
            """
            UPDATE dictation_sessions
            SET last_index = ?, last_active_at = ?, draft_text = ?
            WHERE id = ?
            """,
            (index, now, payload.draft_text, session_id),
        )
    return {"ok": True, "last_index": index}


@router.get("/sessions")
def list_sessions(limit: int = Query(default=20, ge=1, le=100)) -> list[dict[str, Any]]:
    with db.get_conn() as conn:
        rows = conn.execute(
            """
            SELECT * FROM dictation_sessions
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [_session_payload(row, include_items=False) for row in rows]


@router.delete("/sessions/{session_id}")
def delete_session(session_id: str) -> dict[str, bool]:
    with db.get_conn() as conn:
        cursor = conn.execute(
            "DELETE FROM dictation_sessions WHERE id = ?", (session_id,)
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="默写记录不存在")
    return {"ok": True}


@router.get("/sessions/{session_id}")
def get_session(session_id: str) -> dict[str, Any]:
    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM dictation_sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="默写记录不存在")
        attempts = conn.execute(
            """
            SELECT * FROM dictation_attempts
            WHERE session_id = ?
            ORDER BY created_at ASC
            """,
            (session_id,),
        ).fetchall()

    payload = _session_payload(row)
    payload["attempts"] = []
    for attempt in attempts:
        item = dict(attempt)
        diff = json.loads(item.pop("diff_json"))
        errors = json.loads(item.pop("errors_json"))
        translation_json = item.pop("translation_json", None)
        item["translation_text"] = item.get("translation_text") or ""
        item["translation_review"] = (
            _parse_json_object(translation_json) if translation_json else None
        )
        item["diff"] = diff
        item["errors"] = errors
        item["grade"] = {
            "accuracy": item["accuracy"],
            "word_total": item["word_total"],
            "word_correct": item["word_correct"],
            "scored_total": item["scored_total"],
            "errors": errors,
            "tokens": diff.get("tokens", []),
            "punctuation_ok": diff.get(
                "punctuation_ok", errors.get("punctuation", 0) == 0
            ),
            "expected_punctuation": diff.get("expected_punctuation", ""),
            "actual_punctuation": diff.get("actual_punctuation", ""),
            "expected_text": item["sentence_text"],
        }
        payload["attempts"].append(item)
    return payload


class AttemptRequest(BaseModel):
    sentence_id: str
    user_text: str = ""
    translation: str = Field(default="", max_length=1000)


@router.post("/sessions/{session_id}/attempts")
def submit_attempt(session_id: str, payload: AttemptRequest) -> dict[str, Any]:
    with db.get_conn() as conn:
        session = conn.execute(
            "SELECT * FROM dictation_sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if not session:
            raise HTTPException(status_code=404, detail="默写记录不存在")

        items = json.loads(session["items_json"])
        item = next(
            (entry for entry in items if entry["sentence_id"] == payload.sentence_id),
            None,
        )
        if item is None:
            raise HTTPException(status_code=400, detail="这句话不属于本次默写")

        material_id = session["material_id"]
        mode = session["mode"]
        item_count = int(session["item_count"])
        completed_at_before = session["completed_at"]

    user_text = payload.user_text.strip()
    translation = payload.translation.strip()
    if mode != "full":
        translation = ""

    # Grade the Chinese meaning outside the DB connection: it is a network call
    # and optional, so a failure must not block the dictation result.
    translation_review: dict[str, Any] | None = None
    translation_error: str | None = None
    if translation:
        if not shadow_review.llm_configured():
            translation_error = "还没有配置 AI 服务，暂时无法点评翻译。"
        else:
            translation_review = grade_translation(item["text"], translation)
            if translation_review is None:
                translation_error = "翻译点评生成失败，请稍后重试。"

    grade = grade_text(item["text"], user_text)
    now = db.now_iso()

    with db.get_conn() as conn:
        conn.execute(
            """
            INSERT INTO dictation_attempts
                (id, session_id, material_id, sentence_id, sentence_text,
                 user_text, translation_text, translation_json,
                 accuracy, word_total, scored_total, word_correct,
                 diff_json, errors_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_id, sentence_id) DO UPDATE SET
                user_text = excluded.user_text,
                translation_text = excluded.translation_text,
                translation_json = excluded.translation_json,
                accuracy = excluded.accuracy,
                word_total = excluded.word_total,
                scored_total = excluded.scored_total,
                word_correct = excluded.word_correct,
                diff_json = excluded.diff_json,
                errors_json = excluded.errors_json,
                updated_at = excluded.updated_at
            """,
            (
                uuid.uuid4().hex,
                session_id,
                material_id,
                item["sentence_id"],
                item["text"],
                user_text,
                translation or None,
                (
                    json.dumps(translation_review, ensure_ascii=False)
                    if translation_review
                    else None
                ),
                grade["accuracy"],
                grade["word_total"],
                grade["scored_total"],
                grade["word_correct"],
                json.dumps(
                    {
                        "tokens": grade["tokens"],
                        "punctuation_ok": grade["punctuation_ok"],
                        "expected_punctuation": grade["expected_punctuation"],
                        "actual_punctuation": grade["actual_punctuation"],
                    },
                    ensure_ascii=False,
                ),
                json.dumps(grade["errors"], ensure_ascii=False),
                now,
                now,
            ),
        )

        aggregate = conn.execute(
            """
            SELECT COUNT(*) AS completed,
                   COALESCE(SUM(word_total), 0) AS word_total,
                   COALESCE(SUM(scored_total), 0) AS scored_total,
                   COALESCE(SUM(word_correct), 0) AS word_correct,
                   COALESCE(SUM(CASE WHEN accuracy >= 0.999 THEN 1 ELSE 0 END), 0) AS correct
            FROM dictation_attempts
            WHERE session_id = ?
            """,
            (session_id,),
        ).fetchone()

        completed = int(aggregate["completed"])
        word_total = int(aggregate["word_total"])
        scored_total = int(aggregate["scored_total"])
        word_correct = int(aggregate["word_correct"])
        correct = int(aggregate["correct"])
        accuracy = (word_correct / scored_total) if scored_total else 0.0
        completed_at = completed_at_before
        if completed >= item_count and not completed_at:
            completed_at = now
            # Finishing this session supersedes any older unfinished ones.
            conn.execute(
                """
                UPDATE dictation_sessions
                SET completed_at = COALESCE(completed_at, ?)
                WHERE completed_at IS NULL AND id != ?
                """,
                (now, session_id),
            )

        conn.execute(
            """
            UPDATE dictation_sessions
            SET completed_count = ?, correct_count = ?, word_total = ?,
                scored_total = ?, word_correct = ?, accuracy = ?,
                completed_at = ?, last_active_at = ?
            WHERE id = ?
            """,
            (
                completed,
                correct,
                word_total,
                scored_total,
                word_correct,
                round(accuracy, 4),
                completed_at,
                now,
                session_id,
            ),
        )
        updated = conn.execute(
            "SELECT * FROM dictation_sessions WHERE id = ?", (session_id,)
        ).fetchone()

    return {
        "accuracy": grade["accuracy"],
        "word_total": grade["word_total"],
        "word_correct": grade["word_correct"],
        "scored_total": grade["scored_total"],
        "errors": grade["errors"],
        "tokens": grade["tokens"],
        "punctuation_ok": grade["punctuation_ok"],
        "expected_punctuation": grade["expected_punctuation"],
        "actual_punctuation": grade["actual_punctuation"],
        "expected_text": item["text"],
        "translation_text": translation,
        "translation_review": translation_review,
        "translation_error": translation_error,
        "session": _session_payload(updated, include_items=False),
    }
