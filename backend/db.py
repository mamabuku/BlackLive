"""SQLite database layer and caption contract normalizer for BlackLive."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

BASE_DIR = Path(__file__).resolve().parent
STUDIO_ROOT = BASE_DIR.parent
DB_PATH = Path(os.environ.get("BLACKLIVE_DB_PATH") or (BASE_DIR / "liveclip.db"))

REMOTION_DIR = STUDIO_ROOT / "remotion"
if str(REMOTION_DIR) not in sys.path:
    sys.path.insert(0, str(REMOTION_DIR))

try:
    from text_polish import tokenize_highlights
except Exception:  # pragma: no cover
    def tokenize_highlights(text: str) -> list[tuple[str, bool]]:
        return [(text, False)] if text else []


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False, timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=15000")
    except sqlite3.OperationalError:
        pass
    return conn


@contextmanager
def db_conn() -> Iterator[sqlite3.Connection]:
    """Context manager yielding an auto-closed SQLite connection."""
    conn = get_conn()
    try:
        yield conn
    finally:
        conn.close()


def init_db() -> None:
    conn = get_conn()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                source_url TEXT NOT NULL,
                duration_sec REAL DEFAULT 0.0,
                status TEXT DEFAULT 'completed',
                progress_msg TEXT DEFAULT '',
                product_id TEXT DEFAULT '',
                transcript_path TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS clips (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                title TEXT NOT NULL,
                video_url TEXT NOT NULL,
                poster_url TEXT NOT NULL,
                props_path TEXT DEFAULT '',
                duration_sec REAL DEFAULT 0.0,
                start_sec REAL DEFAULT 0.0,
                end_sec REAL DEFAULT 0.0,
                score INTEGER DEFAULT 90,
                selling_angle TEXT DEFAULT '',
                hook_text TEXT DEFAULT '',
                badge_text TEXT DEFAULT '',
                cta_text TEXT DEFAULT '',
                vision_mode TEXT DEFAULT 'single_face_ready',
                risk_words_json TEXT DEFAULT '[]',
                captions_json TEXT DEFAULT '[]',
                status TEXT DEFAULT 'completed',
                parent_clip_id TEXT DEFAULT NULL,
                review_status TEXT DEFAULT 'pending',
                product_id TEXT DEFAULT '',
                ad_titles_json TEXT DEFAULT '[]',
                variant_style TEXT DEFAULT 'gold',
                prev_snapshot_json TEXT DEFAULT '',
                score_detail_json TEXT DEFAULT '',
                updated_at INTEGER DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS products (
                id TEXT PRIMARY KEY,
                spu_code TEXT NOT NULL,
                name TEXT NOT NULL,
                price_rmb REAL DEFAULT 0.0,
                category TEXT DEFAULT '通用电商',
                selling_points TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS live_rooms (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                room_url TEXT NOT NULL,
                spu_id TEXT DEFAULT '',
                status TEXT DEFAULT 'idle',
                segment_sec INTEGER DEFAULT 600,
                clip_dur_mode TEXT DEFAULT 'cart_30_50',
                last_check_msg TEXT DEFAULT '',
                active_session_id TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS publish_batches (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                channel TEXT DEFAULT 'qianchuan_hide_hp',
                clip_ids_json TEXT DEFAULT '[]',
                zip_url TEXT NOT NULL,
                export_dir TEXT NOT NULL,
                clip_count INTEGER DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS lexicon (
                id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                source_term TEXT NOT NULL,
                target_term TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS anchors (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                preview_url TEXT NOT NULL,
                bg_preview_url TEXT NOT NULL,
                style TEXT NOT NULL,
                status TEXT DEFAULT 'ready'
            );

            CREATE TABLE IF NOT EXISTS ledger (
                id TEXT PRIMARY KEY,
                action TEXT NOT NULL,
                clip_id TEXT DEFAULT '',
                cost INTEGER NOT NULL,
                detail TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        for alter_sql in (
            "ALTER TABLE sessions ADD COLUMN progress_msg TEXT DEFAULT ''",
            "ALTER TABLE sessions ADD COLUMN product_id TEXT DEFAULT ''",
            "ALTER TABLE sessions ADD COLUMN transcript_path TEXT DEFAULT ''",
            "ALTER TABLE clips ADD COLUMN updated_at INTEGER DEFAULT 0",
            "ALTER TABLE clips ADD COLUMN review_status TEXT DEFAULT 'pending'",
            "ALTER TABLE clips ADD COLUMN product_id TEXT DEFAULT ''",
            "ALTER TABLE clips ADD COLUMN ad_titles_json TEXT DEFAULT '[]'",
            "ALTER TABLE clips ADD COLUMN variant_style TEXT DEFAULT 'gold'",
            "ALTER TABLE clips ADD COLUMN mirror_horizontal INTEGER DEFAULT 0",
            "ALTER TABLE clips ADD COLUMN prev_snapshot_json TEXT DEFAULT ''",
            "ALTER TABLE clips ADD COLUMN score_detail_json TEXT DEFAULT ''",
            "ALTER TABLE live_rooms ADD COLUMN clip_dur_mode TEXT DEFAULT 'cart_30_50'",
        ):
            try:
                conn.execute(alter_sql)
            except sqlite3.OperationalError:
                pass
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_clips_session_review ON clips(session_id, review_status)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_clips_review_status ON clips(review_status, status)"
        )
        conn.commit()
    finally:
        conn.close()


def normalize_captions(captions: list[dict[str, Any]] | None, fps: int = 30) -> list[dict[str, Any]]:
    """Ensure every caption item carries both Remotion frame fields + tokens AND UI second fields."""
    if not captions:
        return []
    fps = max(1, int(fps or 30))
    normalized: list[dict[str, Any]] = []
    for raw in captions:
        if not isinstance(raw, dict):
            continue
        text = str(raw.get("text") or "").strip()
        if not text:
            continue

        if raw.get("startFrame") is not None:
            start_frame = max(0, int(round(float(raw["startFrame"]))))
        else:
            s_sec = float(raw.get("start_sec") if raw.get("start_sec") is not None else (raw.get("start") or 0.0))
            start_frame = max(0, int(round(s_sec * fps)))

        if raw.get("endFrame") is not None:
            end_frame = max(start_frame + 1, int(round(float(raw["endFrame"]))))
        else:
            e_sec_raw = raw.get("end_sec") if raw.get("end_sec") is not None else raw.get("end")
            e_sec = float(e_sec_raw) if e_sec_raw is not None else (start_frame / fps + 1.2)
            end_frame = max(start_frame + 2, int(round(e_sec * fps)))

        start_sec = round(start_frame / fps, 2)
        end_sec = round(end_frame / fps, 2)

        existing_tokens = raw.get("tokens")
        joined_tokens = (
            "".join(str(t.get("text", "")) for t in existing_tokens if isinstance(t, dict))
            if isinstance(existing_tokens, list) and existing_tokens
            else None
        )

        if joined_tokens == text and isinstance(existing_tokens, list):
            tokens = existing_tokens
        else:
            tokens_raw = tokenize_highlights(text) or [(text, False)]
            total_chars = max(1, sum(len(tok_t) for tok_t, _ in tokens_raw))
            span_frames = max(1, end_frame - start_frame)
            cur_f = float(start_frame)
            tokens = []
            for idx, (tok_text, is_hl) in enumerate(tokens_raw):
                tok_span = span_frames * (len(tok_text) / total_chars)
                t_start = int(round(cur_f))
                t_end = end_frame if idx == len(tokens_raw) - 1 else max(t_start + 1, int(round(cur_f + tok_span)))
                tokens.append(
                    {
                        "text": tok_text,
                        "highlight": bool(is_hl),
                        "startFrame": t_start,
                        "endFrame": max(t_start + 1, t_end),
                    }
                )
                cur_f += tok_span

        normalized.append(
            {
                "text": text,
                "startFrame": start_frame,
                "endFrame": end_frame,
                "start_sec": start_sec,
                "end_sec": end_sec,
                "tokens": tokens,
            }
        )
    return normalized


def _with_cache_buster(url: str, updated_at: int) -> str:
    if not url or updated_at <= 0:
        return url
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}v={updated_at}"


def row_to_clip(row: sqlite3.Row) -> dict[str, Any]:
    keys = row.keys()
    updated_at = int(row["updated_at"] or 0) if "updated_at" in keys else 0
    raw_captions = json.loads(row["captions_json"] or "[]")
    captions = normalize_captions(raw_captions, fps=30)
    risk_words = json.loads(row["risk_words_json"] or "[]")
    duration_sec = float(row["duration_sec"] or 0.0)
    vision_mode = row["vision_mode"] or "single_face_ready"
    cta_text = row["cta_text"] or ""

    score_detail: dict[str, Any] | None = None
    if "score_detail_json" in keys and row["score_detail_json"]:
        try:
            parsed_sd = json.loads(row["score_detail_json"])
            if isinstance(parsed_sd, dict) and "hook_3s" in parsed_sd:
                score_detail = parsed_sd
        except Exception:
            score_detail = None

    if score_detail is None:
        try:
            from vision import evaluate_qianchuan_clip
            cap_txt = " ".join(str(c.get("text") or "") for c in captions)
            score_detail = evaluate_qianchuan_clip(
                duration_sec=duration_sec,
                title=row["title"] or "",
                hook_text=row["hook_text"] or "",
                selling_angle=row["selling_angle"] or "",
                captions_text=cap_txt,
                risk_words=risk_words,
                cta_text=cta_text,
                vision_mode=vision_mode,
                captions=captions,
            )
        except Exception:
            score_detail = None

    return {
        "id": row["id"],
        "session_id": row["session_id"],
        "title": row["title"],
        "video_url": _with_cache_buster(row["video_url"], updated_at),
        "poster_url": _with_cache_buster(row["poster_url"], updated_at),
        "duration_sec": duration_sec,
        "start_sec": float(row["start_sec"] or 0.0),
        "end_sec": float(row["end_sec"] or 0.0),
        "score": int(row["score"] or 90),
        "score_detail": score_detail,
        "selling_angle": row["selling_angle"] or "",
        "hook_text": row["hook_text"] or "",
        "badge_text": row["badge_text"] or "",
        "cta_text": cta_text,
        "vision_mode": vision_mode,
        "risk_words": risk_words,
        "captions": captions,
        "status": row["status"] or "completed",
        "parent_clip_id": row["parent_clip_id"],
        "review_status": (row["review_status"] or "pending") if "review_status" in keys else "pending",
        "product_id": (row["product_id"] or "") if "product_id" in keys else "",
        "ad_titles": json.loads(row["ad_titles_json"] or "[]") if "ad_titles_json" in keys else [],
        "variant_style": (row["variant_style"] or "gold") if "variant_style" in keys else "gold",
        "mirror_horizontal": bool(row["mirror_horizontal"]) if "mirror_horizontal" in keys else False,
        "has_prev_version": bool(row["prev_snapshot_json"]) if "prev_snapshot_json" in keys else False,
        "updated_at": updated_at,
    }


def add_ledger_record(action: str, clip_id: str, cost: int, detail: str) -> dict[str, Any]:
    rec_id = f"led_{uuid.uuid4().hex[:8]}"
    created_at = _now_iso()
    conn = get_conn()
    try:
        conn.execute(
            "INSERT INTO ledger (id, action, clip_id, cost, detail, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (rec_id, action, clip_id, cost, detail, created_at),
        )
        conn.commit()
    finally:
        conn.close()
    return {
        "id": rec_id,
        "action": action,
        "clip_id": clip_id,
        "cost": cost,
        "detail": detail,
        "created_at": created_at,
    }


def get_ledger_summary(initial_balance: int = 0) -> dict[str, Any]:
    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM ledger ORDER BY created_at DESC, rowid DESC").fetchall()
        records = [dict(r) for r in rows]
        if not records and initial_balance == 0:
            return {"balance": 1000, "unit": "Token", "records": []}
        total_delta = sum(int(r["cost"]) for r in records)
        return {
            "balance": initial_balance + total_delta,
            "unit": "Token",
            "records": records,
        }
    finally:
        conn.close()
