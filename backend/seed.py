"""Seed neutral template products, demo room, lexicon, anchors, and optional sample clips into SQLite."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from db import get_conn, init_db, normalize_captions
from vision import analyze_clip_vision, scan_risk_words

logger = logging.getLogger("blacklive.seed")

STUDIO_ROOT = Path(__file__).resolve().parent.parent
MEDIA_DIR = STUDIO_ROOT / "media"
CLIPS_DIR = MEDIA_DIR / "clips"
ANCHORS_DIR = MEDIA_DIR / "anchors"
SAMPLE_DATA_DIR = Path(os.environ.get("BLACKLIVE_SAMPLE_DIR") or (MEDIA_DIR / "samples"))
SOURCE_ANCHOR_DIR = Path(os.environ.get("BLACKLIVE_SOURCE_ANCHOR_DIR") or (SAMPLE_DATA_DIR / "anchors"))
DEFAULT_CLIPS_PLAN = Path(os.environ.get("BLACKLIVE_DEFAULT_CLIPS_PLAN") or (SAMPLE_DATA_DIR / "clips_plan.json"))
DEFAULT_TRANSCRIPT_PATH = Path(os.environ.get("BLACKLIVE_DEFAULT_TRANSCRIPT") or (SAMPLE_DATA_DIR / "transcript.json"))


def seed_products_rooms_lexicon() -> None:
    now = "2026-11-24T09:00:00Z"
    conn = get_conn()
    try:
        prod_cnt = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        if prod_cnt == 0:
            conn.execute(
                """
                INSERT OR IGNORE INTO products (id, spu_code, name, price_rmb, category, selling_points, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "prod_sample_01",
                    "SPU-DEMO-01",
                    "示例商品 A · 316L不锈钢保温随行杯 500ml",
                    99.0,
                    "家居日用",
                    "316L母婴级内胆 · 12小时长效锁温 · 一键弹盖防漏 · 源头工厂直发",
                    now,
                ),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO products (id, spu_code, name, price_rmb, category, selling_points, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "prod_sample_02",
                    "SPU-DEMO-02",
                    "示例商品 B · 高速负离子便携吹风机",
                    199.0,
                    "个护电器",
                    "11万转高速无刷电机 · 2亿级负离子护发 · 59dB低噪速干 · 2年质保",
                    now,
                ),
            )

        room_cnt = conn.execute("SELECT COUNT(*) FROM live_rooms").fetchone()[0]
        if room_cnt == 0:
            conn.execute(
                """
                INSERT OR IGNORE INTO live_rooms (id, name, room_url, spu_id, status, segment_sec, last_check_msg, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "room_demo",
                    "示例抖音直播间（请替换为你的直播间链接）",
                    "https://live.douyin.com/",
                    "prod_sample_01",
                    "idle",
                    600,
                    "填入抖音直播间链接或房间号后点击「立即检测」",
                    now,
                ),
            )

        default_lexicon = [
            ("lex_t1", "typo", "列节", "链接"),
            ("lex_t2", "typo", "小黄测", "小黄车"),
            ("lex_t3", "typo", "运飞险", "运费险"),
            ("lex_t4", "typo", "优汇券", "优惠券"),
            ("lex_r1", "risk_word", "最", ""),
            ("lex_r2", "risk_word", "第一", ""),
            ("lex_r3", "risk_word", "100%", ""),
            ("lex_r4", "risk_word", "全网最低", ""),
        ]
        for lid, kind, src, tgt in default_lexicon:
            conn.execute(
                """
                INSERT OR IGNORE INTO lexicon (id, kind, source_term, target_term, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (lid, kind, src, tgt, now),
            )
        conn.commit()
    finally:
        conn.close()


def _probe_duration(mp4_path: Path) -> float:
    try:
        out = subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "quiet",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(mp4_path),
            ],
            text=True,
            timeout=5,
        ).strip()
        return round(float(out), 1)
    except Exception:
        return 30.0


def seed_ledger() -> None:
    conn = get_conn()
    try:
        conn.execute(
            """
            INSERT OR IGNORE INTO ledger (id, action, clip_id, cost, detail, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                "led_init_grant",
                "init_grant",
                "",
                1000,
                "BlackLive 初始算力额度赠送",
                "2026-11-24T09:00:00Z",
            ),
        )
        conn.commit()
    finally:
        conn.close()


def seed_anchors() -> None:
    ANCHORS_DIR.mkdir(parents=True, exist_ok=True)
    src_a = SOURCE_ANCHOR_DIR / "anchor_a.jpg"
    src_bg = SOURCE_ANCHOR_DIR / "bg_v4_1.jpg"
    dst_a = ANCHORS_DIR / "anchor_a.jpg"
    dst_bg = ANCHORS_DIR / "bg_v4_1.jpg"
    if src_a.exists() and not dst_a.exists():
        shutil.copy2(src_a, dst_a)
    if src_bg.exists() and not dst_bg.exists():
        shutil.copy2(src_bg, dst_bg)

    conn = get_conn()
    try:
        conn.execute(
            """
            INSERT OR REPLACE INTO anchors (id, name, preview_url, bg_preview_url, style, status)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                "anchor_a",
                "虚拟主播模板 A（示例）",
                "/media/anchors/anchor_a.jpg",
                "/media/anchors/bg_v4_1.jpg",
                "9:16 竖屏直播间通用模板",
                "ready",
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _load_plan_map() -> dict[int, dict[str, Any]]:
    if not DEFAULT_CLIPS_PLAN.exists():
        return {}
    try:
        items = json.loads(DEFAULT_CLIPS_PLAN.read_text(encoding="utf-8"))
        return {int(it["id"]): it for it in items if isinstance(it, dict) and "id" in it}
    except Exception:
        return {}


def seed_s1122_clips() -> None:
    """Optionally seed local sample clips when media/clips/clip_01..05.mp4 exist; otherwise leave DB clean."""
    available_indices = [idx for idx in range(1, 6) if (CLIPS_DIR / f"clip_0{idx}.mp4").exists()]
    if not available_indices:
        return

    conn = get_conn()
    try:
        existing_ids = {
            r[0]
            for r in conn.execute("SELECT id FROM clips WHERE session_id = 's_1122'").fetchall()
        }
        if {f"clip_0{idx}" for idx in available_indices}.issubset(existing_ids):
            return

        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        transcript_str = str(DEFAULT_TRANSCRIPT_PATH) if DEFAULT_TRANSCRIPT_PATH.exists() else ""
        conn.execute(
            """
            INSERT OR REPLACE INTO sessions (id, title, source_url, duration_sec, status, progress_msg, product_id, transcript_path, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "s_1122",
                "示例直播场次（本地样本）",
                "/media/sessions/s_1122/source_clean.mp4",
                726.5,
                "completed",
                f"已完成 {len(available_indices)} 条千川高光成片渲染与门禁扫描",
                "prod_sample_01",
                transcript_str,
                now,
            ),
        )

        plan_map = _load_plan_map()
        default_scores = [95, 92, 90, 89, 88]
        for idx in available_indices:
            clip_id = f"clip_0{idx}"
            if clip_id in existing_ids:
                continue
            mp4_path = CLIPS_DIR / f"{clip_id}.mp4"
            props_path = CLIPS_DIR / f"{clip_id}.props.json"

            props: dict[str, Any] = {}
            if props_path.exists():
                props = json.loads(props_path.read_text(encoding="utf-8"))

            plan_item = plan_map.get(idx, {})
            fps = int(props.get("fps") or 30)
            dur_frames = props.get("durationInFrames")
            if dur_frames:
                duration_sec = round(float(dur_frames) / max(1, fps), 1)
            elif props.get("durationSec"):
                duration_sec = float(props["durationSec"])
            else:
                duration_sec = _probe_duration(mp4_path)

            start_sec = float(plan_item.get("start") or props.get("startSec") or 0.0)
            end_sec = float(plan_item.get("end") or props.get("endSec") or round(start_sec + duration_sec, 1))

            title = str(plan_item.get("title") or props.get("title") or props.get("hookText") or f"电商高光切片 #{idx}")
            hook_text = str(props.get("hookText") or plan_item.get("hook_text") or title)
            badge_text = str(props.get("badgeText") or plan_item.get("badge_text") or "源头品质实拍")
            cta_text = str(props.get("ctaText") or "现货直发 · 7天无理由 · 运费险")
            selling_angle = str(
                plan_item.get("selling_angle") or props.get("sellingAngle") or "痛点反差+核心参数实证"
            )
            captions = normalize_captions(props.get("captions") or [], fps=fps)

            vision_mode = analyze_clip_vision(mp4_path)
            all_text = " ".join([title, hook_text, badge_text, cta_text] + [c.get("text", "") for c in captions])
            risk_words = scan_risk_words(all_text)
            mtime = int(mp4_path.stat().st_mtime)

            product_id = "prod_sample_01" if idx == 1 else "prod_sample_02"
            review_status = "pending" if risk_words else "basket"
            ad_titles = [
                f"{hook_text} #直播间实拍",
                f"实测对比再下单！{badge_text}，今天直接源头价",
                f"别再踩坑了，{title} 现场实拍给你看",
                f"真实参数实测：{badge_text}",
                f"7天无理由+运费险！{cta_text}",
            ]

            conn.execute(
                """
                INSERT INTO clips (
                    id, session_id, title, video_url, poster_url, props_path,
                    duration_sec, start_sec, end_sec, score, selling_angle,
                    hook_text, badge_text, cta_text, vision_mode,
                    risk_words_json, captions_json, status, parent_clip_id,
                    review_status, product_id, ad_titles_json, variant_style, updated_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clip_id,
                    "s_1122",
                    title,
                    f"/media/clips/{clip_id}.mp4",
                    f"/media/clips/{clip_id}.jpg",
                    str(props_path),
                    duration_sec,
                    start_sec,
                    end_sec,
                    default_scores[idx - 1],
                    selling_angle,
                    hook_text,
                    badge_text,
                    cta_text,
                    vision_mode,
                    json.dumps(risk_words, ensure_ascii=False),
                    json.dumps(captions, ensure_ascii=False),
                    "completed",
                    None,
                    review_status,
                    product_id,
                    json.dumps(ad_titles, ensure_ascii=False),
                    "gold",
                    mtime,
                    now,
                ),
            )
        conn.commit()
    finally:
        conn.close()


def run_seed() -> None:
    init_db()
    seed_products_rooms_lexicon()
    seed_ledger()
    seed_anchors()
    seed_s1122_clips()
