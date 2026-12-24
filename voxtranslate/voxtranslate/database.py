"""SQLite persistence layer for VoxLingo translation and transcript history."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DB_PATH = Path(__file__).parent / "voxlingo_history.db"


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def init_db() -> None:
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_type TEXT NOT NULL,
                title TEXT NOT NULL,
                source_ref TEXT DEFAULT '',
                youtube_id TEXT DEFAULT '',
                thumbnail_url TEXT DEFAULT '',
                source_lang TEXT NOT NULL DEFAULT 'auto',
                target_lang TEXT NOT NULL DEFAULT 'en',
                original_text TEXT NOT NULL,
                translated_text TEXT NOT NULL,
                segments_json TEXT DEFAULT '[]',
                duration_sec REAL DEFAULT 0,
                engine_used TEXT DEFAULT '',
                is_favorite INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_history_created ON history(created_at DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_history_type ON history(source_type)"
        )
        conn.commit()


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    try:
        data["segments"] = json.loads(data.get("segments_json") or "[]")
    except (json.JSONDecodeError, TypeError):
        data["segments"] = []
    data.pop("segments_json", None)
    data["is_favorite"] = bool(data.get("is_favorite", 0))
    return data


def save_history_item(
    *,
    source_type: str,
    title: str,
    source_ref: str = "",
    youtube_id: str = "",
    thumbnail_url: str = "",
    source_lang: str = "auto",
    target_lang: str = "en",
    original_text: str,
    translated_text: str,
    segments: list[dict[str, Any]] | None = None,
    duration_sec: float = 0.0,
    engine_used: str = "",
) -> dict[str, Any]:
    created_at = datetime.now(timezone.utc).isoformat()
    segments_json = json.dumps(segments or [], ensure_ascii=False)
    with _connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO history (
                source_type, title, source_ref, youtube_id, thumbnail_url,
                source_lang, target_lang, original_text, translated_text,
                segments_json, duration_sec, engine_used, is_favorite, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                source_type,
                title.strip() or "Untitled Transcript",
                source_ref,
                youtube_id,
                thumbnail_url,
                source_lang,
                target_lang,
                original_text,
                translated_text,
                segments_json,
                float(duration_sec or 0.0),
                engine_used,
                created_at,
            ),
        )
        item_id = cur.lastrowid
        conn.commit()
        row = conn.execute("SELECT * FROM history WHERE id = ?", (item_id,)).fetchone()
    return _row_to_dict(row)


def list_history(
    *,
    q: str = "",
    source_type: str = "",
    target_lang: str = "",
    favorites_only: bool = False,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    clauses: list[str] = []
    params: list[Any] = []

    if q and q.strip():
        like = f"%{q.strip()}%"
        clauses.append(
            "(title LIKE ? OR source_ref LIKE ? OR original_text LIKE ? OR translated_text LIKE ?)"
        )
        params.extend([like, like, like, like])

    if source_type and source_type != "all":
        clauses.append("source_type = ?")
        params.append(source_type)

    if target_lang and target_lang != "all":
        clauses.append("target_lang = ?")
        params.append(target_lang)

    if favorites_only:
        clauses.append("is_favorite = 1")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    with _connect() as conn:
        total_all = conn.execute("SELECT COUNT(*) FROM history").fetchone()[0]
        total_filtered = conn.execute(
            f"SELECT COUNT(*) FROM history {where_sql}", params
        ).fetchone()[0]
        rows = conn.execute(
            f"""
            SELECT * FROM history
            {where_sql}
            ORDER BY created_at DESC, id DESC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        ).fetchall()

    return {
        "items": [_row_to_dict(r) for r in rows],
        "total": total_filtered,
        "total_all": total_all,
    }


def get_history_item(item_id: int) -> dict[str, Any] | None:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM history WHERE id = ?", (item_id,)).fetchone()
    return _row_to_dict(row) if row else None


def update_history_item(
    item_id: int,
    *,
    title: str | None = None,
    is_favorite: bool | None = None,
) -> dict[str, Any] | None:
    updates: list[str] = []
    params: list[Any] = []

    if title is not None:
        updates.append("title = ?")
        params.append(title.strip() or "Untitled Transcript")
    if is_favorite is not None:
        updates.append("is_favorite = ?")
        params.append(1 if is_favorite else 0)

    if not updates:
        return get_history_item(item_id)

    params.append(item_id)
    with _connect() as conn:
        cur = conn.execute(
            f"UPDATE history SET {', '.join(updates)} WHERE id = ?", params
        )
        conn.commit()
        if cur.rowcount == 0:
            return None
        row = conn.execute("SELECT * FROM history WHERE id = ?", (item_id,)).fetchone()
    return _row_to_dict(row) if row else None


def delete_history_item(item_id: int) -> bool:
    with _connect() as conn:
        cur = conn.execute("DELETE FROM history WHERE id = ?", (item_id,))
        conn.commit()
        return cur.rowcount > 0


def clear_history() -> int:
    with _connect() as conn:
        cur = conn.execute("DELETE FROM history")
        conn.commit()
        return cur.rowcount
