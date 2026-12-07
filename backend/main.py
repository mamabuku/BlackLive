"""BlackLive unified FastAPI backend + SPA host (:8080 & :5180)."""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel

import db as db_mod
from db import add_ledger_record, get_conn, get_ledger_summary, init_db, normalize_captions, row_to_clip
from exporter import build_jianying_draft_zip, build_qianchuan_bundle, export_clip_to_jianying
from live_recorder import flush_room_segment, probe_douyin_room, resolve_douyin_url, start_room_monitor, stop_room_monitor
from media_adapters import (
    build_h264_codec_args,
    get_runtime_health,
    load_env_file,
    parse_subtitle_file,
    run_ffmpeg_encode,
    transcribe_audio,
)
from magpie import (
    draft_cut_copy,
    generate_ad_titles,
    generate_ad_titles_with_mode,
    generate_fission_hooks,
    polish_clip_copy,
    proofread_clip_captions,
    select_highlights_from_transcript,
)
import seed as seed_mod
from seed import run_seed, seed_s1122_clips
from vision import (
    analyze_clip_vision,
    apply_dynamic_typos,
    auto_match_product_id,
    compute_qianchuan_score,
    evaluate_qianchuan_clip,
    invalidate_lexicon_cache,
    sanitize_risk_words,
    scan_risk_words,
)

load_env_file()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("blacklive.api")

STUDIO_ROOT = seed_mod.STUDIO_ROOT
FRONTEND_DIST = STUDIO_ROOT / "frontend" / "dist"
REMOTION_DIR = STUDIO_ROOT / "remotion"
REMOTION_RENDER_ONE = REMOTION_DIR / "render_one.py"

_RENDER_SEM = asyncio.Semaphore(1)
_BG_TASKS: set[asyncio.Task[Any]] = set()


def _media_dir() -> Path:
    return seed_mod.MEDIA_DIR


def _clips_dir() -> Path:
    return seed_mod.CLIPS_DIR


def _sessions_dir() -> Path:
    return seed_mod.MEDIA_DIR / "sessions"


def _exports_dir() -> Path:
    d = seed_mod.MEDIA_DIR / "exports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _spawn_bg(coro: Any) -> asyncio.Task[Any]:
    task = asyncio.create_task(coro)
    _BG_TASKS.add(task)
    task.add_done_callback(_BG_TASKS.discard)
    return task


def _migrate_existing_live_data() -> None:
    """Idempotently normalize live room states, Traditional->Simplified captions, and backfill SPU/titles."""
    conn = get_conn()
    try:
        conn.execute("UPDATE live_rooms SET status = 'idle' WHERE status IN ('monitoring', 'recording')")
        # Remove unused placeholder room_demo if real rooms exist
        real_rooms = conn.execute("SELECT COUNT(*) FROM live_rooms WHERE id != 'room_demo'").fetchone()[0]
        if real_rooms > 0:
            conn.execute("DELETE FROM live_rooms WHERE id = 'room_demo' AND room_url = 'https://live.douyin.com/'")

        prods = [dict(r) for r in conn.execute("SELECT * FROM products").fetchall()]

        # Convert Traditional Chinese captions & backfill missing product_id / ad_titles
        clip_rows = conn.execute("SELECT * FROM clips WHERE session_id LIKE 's_live_%'").fetchall()
        for cr in clip_rows:
            caps = json.loads(cr["captions_json"] or "[]")
            changed = False
            for c in caps:
                orig = str(c.get("text") or "")
                simp = apply_dynamic_typos(orig)
                if simp != orig:
                    c["text"] = simp
                    changed = True
            if changed:
                caps = normalize_captions(caps, fps=30)
                conn.execute(
                    "UPDATE clips SET captions_json = ? WHERE id = ?",
                    (json.dumps(caps, ensure_ascii=False), cr["id"]),
                )
            cap_txt = " ".join(str(c.get("text") or "") for c in caps)
            if not cr["product_id"]:
                matched_pid = auto_match_product_id(f"{cr['title']} {cr['hook_text']} {cap_txt}", prods)
                if matched_pid:
                    conn.execute("UPDATE clips SET product_id = ? WHERE id = ?", (matched_pid, cr["id"]))
            if not cr["ad_titles_json"] or cr["ad_titles_json"] == "[]":
                hk = cr["hook_text"] or cr["title"]
                titles = [
                    f"{hk} #直播间实拍",
                    f"直播间实拍！{cr['title']}，现场细节看过来",
                    "实测对比再下单！核心参数一眼看懂",
                    "现货直发+7天无理由+运费险",
                    f"今天重点推荐：{hk}",
                ]
                conn.execute(
                    "UPDATE clips SET ad_titles_json = ? WHERE id = ?",
                    (json.dumps(titles, ensure_ascii=False), cr["id"]),
                )

            if str(cr["title"] or "").startswith("直播精选高光片段 #1"):
                hk_short = str(cr["hook_text"] or "").replace("源头实拍：", "").strip()[:14]
                if hk_short:
                    suffix = " · 赛马" + str(cr["title"]).split("赛马")[-1] if "赛马" in str(cr["title"]) else ""
                    conn.execute("UPDATE clips SET title = ? WHERE id = ?", (f"{hk_short}{suffix}", cr["id"]))
            rw = json.loads(cr["risk_words_json"] or "[]")
            sd = evaluate_qianchuan_clip(
                float(cr["duration_sec"] or 0.0),
                str(cr["title"] or ""),
                str(cr["hook_text"] or ""),
                str(cr["selling_angle"] or ""),
                cap_txt,
                rw,
                cta_text=str(cr["cta_text"] or ""),
                vision_mode=str(cr["vision_mode"] or "single_face_ready"),
                captions=caps,
            )
            new_score = sd["score"]
            sd_json = json.dumps(sd, ensure_ascii=False)
            cur_sd = cr["score_detail_json"] if "score_detail_json" in cr.keys() else ""
            if new_score != cr["score"] or not cur_sd:
                conn.execute(
                    "UPDATE clips SET score = ?, score_detail_json = ? WHERE id = ?",
                    (new_score, sd_json, cr["id"]),
                )
        conn.commit()
    finally:
        conn.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    run_seed()
    _migrate_existing_live_data()
    yield


app = FastAPI(title="BlackLive", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Range", "Content-Length", "Accept-Ranges"],
)


def _cors_media_headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
        "Access-Control-Allow-Headers": "Range, Content-Type",
        "Access-Control-Expose-Headers": "Content-Range, Content-Length, Accept-Ranges",
        "Accept-Ranges": "bytes",
    }
    if extra:
        headers.update(extra)
    return headers


@app.api_route("/media/{file_path:path}", methods=["GET", "HEAD", "OPTIONS"])
async def serve_media(file_path: str, request: Request) -> Response:
    if request.method == "OPTIONS":
        return Response(status_code=204, headers=_cors_media_headers())

    media_root = _media_dir().resolve()
    target = (media_root / file_path).resolve()
    if not target.is_relative_to(media_root) or not target.is_file():
        raise HTTPException(status_code=404, detail="Media file not found")

    file_size = target.stat().st_size
    content_type, _ = mimetypes.guess_type(str(target))
    content_type = content_type or "application/octet-stream"

    range_header = request.headers.get("range")
    if range_header:
        m = re.match(r"bytes=(\d+)-(\d*)", range_header.strip())
        if not m:
            raise HTTPException(status_code=416, detail="Invalid Range header")
        start = int(m.group(1))
        end = int(m.group(2)) if m.group(2) else file_size - 1
        end = min(end, file_size - 1)
        if start > end or start >= file_size:
            raise HTTPException(status_code=416, detail="Range Not Satisfiable")
        chunk_len = end - start + 1
        headers = _cors_media_headers(
            {
                "Content-Range": f"bytes {start}-{end}/{file_size}",
                "Content-Length": str(chunk_len),
                "Content-Type": content_type,
            }
        )
        if request.method == "HEAD":
            return Response(status_code=206, headers=headers)

        def _iter_range():
            with open(target, "rb") as f:
                f.seek(start)
                remaining = chunk_len
                while remaining > 0:
                    data = f.read(min(65536, remaining))
                    if not data:
                        break
                    remaining -= len(data)
                    yield data

        return StreamingResponse(_iter_range(), status_code=206, headers=headers, media_type=content_type)

    headers = _cors_media_headers(
        {
            "Content-Length": str(file_size),
            "Content-Type": content_type,
        }
    )
    if request.method == "HEAD":
        return Response(status_code=200, headers=headers)

    def _iter_full():
        with open(target, "rb") as f:
            while chunk := f.read(65536):
                yield chunk

    return StreamingResponse(_iter_full(), status_code=200, headers=headers, media_type=content_type)


@app.get("/api/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "blacklive",
        "version": "2.0.0",
        **get_runtime_health(),
    }


@app.get("/api/sessions")
async def list_sessions() -> dict[str, Any]:
    conn = get_conn()
    try:
        rows = conn.execute(
            """
            SELECT s.*, COUNT(CASE WHEN c.review_status != 'trashed' THEN c.id END) AS clip_count
            FROM sessions s
            LEFT JOIN clips c ON c.session_id = s.id
            GROUP BY s.id
            ORDER BY s.created_at DESC
            """
        ).fetchall()
        return {"sessions": [dict(r) for r in rows]}
    finally:
        conn.close()


def _update_session_state(
    session_id: str,
    status: str,
    progress_msg: str = "",
    duration_sec: float | None = None,
    transcript_path: str | None = None,
) -> None:
    conn = get_conn()
    try:
        fields = ["status = ?", "progress_msg = ?"]
        params: list[Any] = [status, progress_msg]
        if duration_sec is not None:
            fields.append("duration_sec = ?")
            params.append(duration_sec)
        if transcript_path is not None:
            fields.append("transcript_path = ?")
            params.append(transcript_path)
        params.append(session_id)
        conn.execute(f"UPDATE sessions SET {', '.join(fields)} WHERE id = ?", params)
        conn.commit()
    finally:
        conn.close()


def _prep_clip_via_remotion(
    clip_id: int,
    source_video: Path,
    transcript_path: Path,
    clips_plan_path: Path,
    out_props_path: Path,
    uid_prefix: str | None = None,
    silence_cut: bool = True,
) -> Path:
    if str(REMOTION_DIR) not in sys.path:
        sys.path.insert(0, str(REMOTION_DIR))
    from render_one import prep_clip  # type: ignore

    return prep_clip(
        clip_id,
        source_video,
        transcript_path,
        clips_plan_path,
        out_props_path,
        uid_prefix=uid_prefix,
        silence_cut=silence_cut,
    )


def _render_clip_via_remotion(props_path: Path, out_mp4: Path) -> None:
    if str(REMOTION_DIR) not in sys.path:
        sys.path.insert(0, str(REMOTION_DIR))
    from render_one import render_with_remotion  # type: ignore

    render_with_remotion(props_path, out_mp4)


def _probe_video_meta(video_path: Path) -> tuple[float, int, int]:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height:format=duration",
        "-of",
        "json",
        str(video_path),
    ]
    out = json.loads(subprocess.check_output(cmd, text=True))
    dur = float(out.get("format", {}).get("duration") or 0.0)
    streams = out.get("streams") or [{}]
    w = int(streams[0].get("width") or 1080)
    h = int(streams[0].get("height") or 1920)
    return dur, w, h


def _prepare_clean_vertical_mp4(src_path: Path, clean_path: Path, width: int, height: int) -> Path:
    # Skip 10-min full re-encode when source is already 9:16 vertical MP4 (e.g. Douyin 1088x1920 or 1080x1920)
    if width > 0 and height > 0 and 0.52 <= (width / height) <= 0.60 and src_path.suffix.lower() == ".mp4":
        return src_path
    vf = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"
    if width > 0 and height / width > 2.0:
        # Strip iOS Dynamic Island & bottom bar cleanly for 9:19.5 screen recordings
        crop_h = int(round(width * 16 / 9))
        top_y = max(0, min(height - crop_h, int(round(height * 0.054))))
        vf = f"crop={width}:{crop_h}:0:{top_y},scale=1080:1920"
    run_ffmpeg_encode(
        lambda enc: [
            "ffmpeg",
            "-y",
            "-i",
            str(src_path),
            "-vf",
            vf,
            "-r",
            "30",
            *build_h264_codec_args(enc, bitrate="5000k"),
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            str(clean_path),
            "-loglevel",
            "error",
        ]
    )
    return clean_path


async def _run_upload_pipeline(session_id: str, src_path: Path, dur_mode: str = "cart_30_50") -> None:
    sess_dir = src_path.parent
    try:
        _update_session_state(session_id, "transcribing", "正在检测视频规格并标准化 9:16 画幅...")
        dur, w, h = await asyncio.to_thread(_probe_video_meta, src_path)
        clean_mp4 = await asyncio.to_thread(
            _prepare_clean_vertical_mp4, src_path, sess_dir / "source_clean.mp4", w, h
        )
        _update_session_state(session_id, "transcribing", "正在执行语音转写与电商热词纠错...", duration_sec=round(dur, 1))
        transcript = await asyncio.to_thread(transcribe_audio, clean_mp4, sess_dir)

        conn = get_conn()
        try:
            s_row = conn.execute("SELECT product_id FROM sessions WHERE id = ?", (session_id,)).fetchone()
            sess_product_id = (s_row["product_id"] or "") if s_row else ""
            sess_product = None
            if sess_product_id:
                p_row = conn.execute("SELECT * FROM products WHERE id = ?", (sess_product_id,)).fetchone()
                if p_row:
                    sess_product = dict(p_row)
        finally:
            conn.close()

        _update_session_state(session_id, "selecting", "正在提炼高转化卖点切片...")
        segments = transcript.get("segments") or []
        plan = await select_highlights_from_transcript(
            segments, dur, max_clips=4, dur_mode=dur_mode, product=sess_product
        )
        plan_path = sess_dir / "clips_plan.json"
        plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        transcript_path = sess_dir / "transcript.json"

        if str(REMOTION_DIR) not in sys.path:
            sys.path.insert(0, str(REMOTION_DIR))
        from render_one import prep_clip, render_with_remotion  # type: ignore

        clips_dir = _clips_dir()
        clips_dir.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        for idx, item in enumerate(plan, start=1):
            _update_session_state(session_id, "rendering", f"正在用 Remotion 渲染高光成片 ({idx}/{len(plan)})...")
            clip_uid = f"{session_id}_c{idx:02d}"
            props_path = clips_dir / f"{clip_uid}.props.json"
            out_mp4 = clips_dir / f"{clip_uid}.mp4"

            await asyncio.to_thread(
                prep_clip, int(item["id"]), clean_mp4, transcript_path, plan_path, props_path, clip_uid
            )
            props = json.loads(props_path.read_text(encoding="utf-8"))
            fps = int(props.get("fps") or 30)
            proofed_caps, ad_titles = await asyncio.gather(
                proofread_clip_captions(item["title"], item["selling_angle"], props.get("captions") or []),
                generate_ad_titles(
                    item["title"],
                    item["selling_angle"],
                    props.get("hookText", item["hook_text"]),
                    count=5,
                    product=sess_product,
                ),
            )
            captions = normalize_captions(proofed_caps, fps=fps)
            props["captions"] = captions
            props_path.write_text(json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8")

            async with _RENDER_SEM:
                await asyncio.to_thread(render_with_remotion, props_path, out_mp4)

            # Remove temporary Remotion public base MP4 to save disk space
            temp_base = REMOTION_DIR / "public" / str(props.get("videoFile") or "")
            if temp_base.exists():
                temp_base.unlink(missing_ok=True)

            c_dur = round(float(props.get("durationInFrames") or 900) / max(1, fps), 1)
            vision_mode = await asyncio.to_thread(analyze_clip_vision, out_mp4)
            all_text = " ".join(
                [item["title"], props.get("hookText", ""), props.get("badgeText", ""), props.get("ctaText", "")]
                + [c.get("text", "") for c in captions]
            )
            risk_words = scan_risk_words(all_text)
            cap_txt = " ".join(c.get("text", "") for c in captions)
            cta_val = props.get("ctaText", "现货直发 · 7天无理由 · 运费险")
            score_detail = evaluate_qianchuan_clip(
                c_dur,
                item["title"],
                props.get("hookText", item["hook_text"]),
                item["selling_angle"],
                cap_txt,
                risk_words,
                llm_score=item.get("score"),
                cta_text=cta_val,
                vision_mode=vision_mode,
                captions=captions,
                llm_dims=item.get("score_dims"),
                llm_bottleneck=str(item.get("bottleneck") or ""),
            )
            final_score = score_detail["score"]
            review_status = "pending" if risk_words else "basket"

            conn = get_conn()
            try:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO clips (
                        id, session_id, title, video_url, poster_url, props_path,
                        duration_sec, start_sec, end_sec, score, selling_angle,
                        hook_text, badge_text, cta_text, vision_mode,
                        risk_words_json, captions_json, status, parent_clip_id,
                        review_status, product_id, ad_titles_json, variant_style, score_detail_json, updated_at, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        clip_uid,
                        session_id,
                        item["title"],
                        f"/media/clips/{clip_uid}.mp4",
                        f"/media/clips/{clip_uid}.jpg",
                        str(props_path),
                        c_dur,
                        float(item["start"]),
                        float(item["end"]),
                        final_score,
                        item["selling_angle"],
                        props.get("hookText", item["hook_text"]),
                        props.get("badgeText", item["badge_text"]),
                        cta_val,
                        vision_mode,
                        json.dumps(risk_words, ensure_ascii=False),
                        json.dumps(captions, ensure_ascii=False),
                        "completed",
                        None,
                        review_status,
                        sess_product_id,
                        json.dumps(ad_titles, ensure_ascii=False),
                        "gold",
                        json.dumps(score_detail, ensure_ascii=False),
                        int(time.time()),
                        now,
                    ),
                )
                conn.commit()
            finally:
                conn.close()
            add_ledger_record("auto_clip", clip_uid, -15, f"智能高光切分与 Remotion 成片 ({item['title']})")

        _update_session_state(session_id, "completed", f"已完成 {len(plan)} 条高光成片渲染")
    except Exception as exc:
        logger.exception("Upload pipeline failed for %s", session_id)
        _update_session_state(session_id, "failed", f"流水线异常: {str(exc)[:180]}")


_ALLOWED_VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".ts", ".flv", ".webm", ".m4v"}
_ALLOWED_SUBTITLE_EXTS = {".srt", ".vtt", ".json"}
_VALID_REVIEW_STATUSES = {"pending", "basket", "archived", "trashed"}
_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "testclient"}


def _find_session_source_video(session_id: str) -> Path | None:
    sess_dir = _sessions_dir() / session_id
    for name in ("source_clean.mp4", "source.mp4"):
        cand = sess_dir / name
        if cand.is_file():
            return cand
    if sess_dir.is_dir():
        for cand in sorted(sess_dir.glob("source.*")):
            if cand.is_file() and cand.suffix.lower() in _ALLOWED_VIDEO_EXTS:
                return cand
    return None


class IngestSessionRequest(BaseModel):
    video_path: str
    title: str = ""
    product_id: str = ""
    subtitle_path: str | None = None
    mode: str = "transcribe_only"


async def _run_transcribe_only_pipeline(session_id: str, src_path: Path) -> None:
    """Normalize 9:16 video and run local/cloud ASR to transcript.json without calling any LLM."""
    sess_dir = src_path.parent
    try:
        _update_session_state(session_id, "transcribing", "正在检测视频规格并标准化 9:16 画幅...")
        dur, w, h = await asyncio.to_thread(_probe_video_meta, src_path)
        clean_mp4 = await asyncio.to_thread(
            _prepare_clean_vertical_mp4, src_path, sess_dir / "source_clean.mp4", w, h
        )
        _update_session_state(
            session_id,
            "transcribing",
            "正在执行语音转写与电商热词纠错（仅转写模式，不调用 LLM）...",
            duration_sec=round(dur, 1),
        )
        transcript = await asyncio.to_thread(transcribe_audio, clean_mp4, sess_dir)
        transcript_path = sess_dir / "transcript.json"
        seg_cnt = len(transcript.get("segments") or [])
        _update_session_state(
            session_id,
            "ready_for_plan",
            f"转写完成（{seg_cnt} 条字幕），等待生成切片方案",
            duration_sec=round(dur, 1),
            transcript_path=str(transcript_path),
        )
    except Exception as exc:
        logger.exception("Transcribe-only pipeline failed for %s", session_id)
        _update_session_state(session_id, "failed", f"转写流水线异常: {str(exc)[:180]}")


@app.post("/api/sessions/ingest")
async def ingest_session(req: IngestSessionRequest, request: Request) -> dict[str, Any]:
    client_host = request.client.host if request.client else ""
    if client_host not in _LOOPBACK_HOSTS:
        raise HTTPException(status_code=403, detail="本地路径直导仅允许本机回环访问 (127.0.0.1 / ::1)")

    mode = (req.mode or "transcribe_only").strip().lower()
    if mode not in {"transcribe_only", "full"}:
        raise HTTPException(status_code=400, detail="mode 仅支持 transcribe_only 或 full")

    src_video = Path(req.video_path).expanduser().resolve()
    if not src_video.is_file():
        raise HTTPException(status_code=400, detail=f"视频文件不存在: {req.video_path}")
    ext = src_video.suffix.lower()
    if ext not in _ALLOWED_VIDEO_EXTS:
        raise HTTPException(status_code=400, detail=f"不支持的视频格式: {ext or '未知'}")

    parsed_transcript: dict[str, Any] | None = None
    if req.subtitle_path and req.subtitle_path.strip():
        sub_path = Path(req.subtitle_path).expanduser().resolve()
        if not sub_path.is_file():
            raise HTTPException(status_code=400, detail=f"字幕文件不存在: {req.subtitle_path}")
        if sub_path.suffix.lower() not in _ALLOWED_SUBTITLE_EXTS:
            raise HTTPException(status_code=400, detail=f"不支持的字幕格式: {sub_path.suffix}")
        try:
            parsed_transcript = parse_subtitle_file(sub_path)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"字幕解析失败: {exc}") from exc

    session_id = f"s_{uuid.uuid4().hex[:6]}"
    sess_dir = _sessions_dir() / session_id
    sess_dir.mkdir(parents=True, exist_ok=True)
    dest = sess_dir / f"source{ext}"
    await asyncio.to_thread(shutil.copy2, src_video, dest)

    sess_title = req.title.strip() or src_video.stem or "直播录屏"
    product_id = req.product_id.strip()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    source_url = f"/media/sessions/{session_id}/source{ext}"

    if parsed_transcript is not None:
        transcript_path = sess_dir / "transcript.json"
        transcript_path.write_text(
            json.dumps(parsed_transcript, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        segments = parsed_transcript.get("segments") or []
        try:
            dur, _, _ = await asyncio.to_thread(_probe_video_meta, dest)
        except Exception:
            dur = max((float(s.get("end") or 0.0) for s in segments), default=0.0)
        status = "ready_for_plan"
        progress_msg = f"已免 ASR 导入字幕（{len(segments)} 条），等待渲染切片方案"
        conn = get_conn()
        try:
            conn.execute(
                """
                INSERT INTO sessions (id, title, source_url, duration_sec, status, progress_msg, product_id, transcript_path, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (session_id, sess_title, source_url, round(dur, 1), status, progress_msg, product_id, str(transcript_path), now),
            )
            conn.commit()
        finally:
            conn.close()
        return {
            "id": session_id,
            "title": sess_title,
            "source_url": source_url,
            "duration_sec": round(dur, 1),
            "status": status,
            "progress_msg": progress_msg,
            "product_id": product_id,
            "transcript_path": str(transcript_path),
            "segment_count": len(segments),
        }

    if mode == "transcribe_only":
        status = "transcribing"
        progress_msg = "视频已导入，正在标准化画幅并执行本地语音转写..."
        conn = get_conn()
        try:
            conn.execute(
                """
                INSERT INTO sessions (id, title, source_url, duration_sec, status, progress_msg, product_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (session_id, sess_title, source_url, 0.0, status, progress_msg, product_id, now),
            )
            conn.commit()
        finally:
            conn.close()
        _spawn_bg(_run_transcribe_only_pipeline(session_id, dest))
        return {
            "id": session_id,
            "title": sess_title,
            "source_url": source_url,
            "status": status,
            "progress_msg": progress_msg,
            "product_id": product_id,
        }

    status = "processing"
    progress_msg = "视频已导入，正在排队进入智能切片流水线..."
    conn = get_conn()
    try:
        conn.execute(
            """
            INSERT INTO sessions (id, title, source_url, duration_sec, status, progress_msg, product_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (session_id, sess_title, source_url, 0.0, status, progress_msg, product_id, now),
        )
        conn.commit()
    finally:
        conn.close()
    _spawn_bg(_run_upload_pipeline(session_id, dest))
    return {
        "id": session_id,
        "title": sess_title,
        "source_url": source_url,
        "status": status,
        "progress_msg": progress_msg,
        "product_id": product_id,
    }


class RenderPlanClipItem(BaseModel):
    title: str
    start: float
    end: float
    hook_text: str
    badge_text: str = "源头品质实拍"
    cta_text: str = "现货直发 · 7天无理由 · 运费险"
    selling_angle: str = "核心卖点提炼"
    score: int | None = None
    score_dims: dict[str, Any] | None = None
    bottleneck: str = ""
    ad_titles: list[str] | None = None
    captions: list[dict[str, Any]] | None = None


class RenderPlanRequest(BaseModel):
    clips: list[RenderPlanClipItem]
    silence_cut: bool = True


async def _bg_render_plan_pipeline(
    session_id: str,
    source_mp4: Path,
    transcript_path: Path,
    plan_path: Path,
    jobs: list[tuple[str, dict[str, Any]]],
    silence_cut: bool,
) -> None:
    """Render external/WorkBuddy clip plan via Remotion + VisionGate + risk scan with ZERO LLM calls."""
    clips_dir = _clips_dir()
    clips_dir.mkdir(parents=True, exist_ok=True)
    ok_count = 0
    total = len(jobs)
    try:
        for idx, (clip_uid, item) in enumerate(jobs, start=1):
            _update_session_state(session_id, "rendering", f"正在渲染外部方案成片 ({idx}/{total})...")
            props_path = clips_dir / f"{clip_uid}.props.json"
            out_mp4 = clips_dir / f"{clip_uid}.mp4"
            try:
                await asyncio.to_thread(
                    _prep_clip_via_remotion,
                    int(item["id"]),
                    source_mp4,
                    transcript_path,
                    plan_path,
                    props_path,
                    clip_uid,
                    silence_cut,
                )
                props: dict[str, Any] = (
                    json.loads(props_path.read_text(encoding="utf-8")) if props_path.exists() else {}
                )
                fps = int(props.get("fps") or 30)
                hook_val = apply_dynamic_typos(str(item.get("hook_text") or props.get("hookText") or ""))
                badge_val = apply_dynamic_typos(str(item.get("badge_text") or props.get("badgeText") or "源头品质实拍"))
                cta_val = apply_dynamic_typos(
                    str(item.get("cta_text") or props.get("ctaText") or "现货直发 · 7天无理由 · 运费险")
                )
                raw_caps = item.get("captions") if item.get("captions") is not None else (props.get("captions") or [])
                cleaned_caps = [
                    {**c, "text": apply_dynamic_typos(str(c.get("text") or ""))}
                    for c in raw_caps
                    if isinstance(c, dict)
                ]
                captions = normalize_captions(cleaned_caps, fps=fps)

                props["hookText"] = hook_val
                props["badgeText"] = badge_val
                props["ctaText"] = cta_val
                props["captions"] = captions
                props_path.parent.mkdir(parents=True, exist_ok=True)
                props_path.write_text(json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8")

                async with _RENDER_SEM:
                    await asyncio.to_thread(_render_clip_via_remotion, props_path, out_mp4)

                video_file = str(props.get("videoFile") or "").strip()
                if video_file:
                    temp_base = REMOTION_DIR / "public" / video_file
                    if temp_base.exists():
                        temp_base.unlink(missing_ok=True)

                fallback_dur = max(1.0, float(item["end"]) - float(item["start"]))
                dur_frames = props.get("durationInFrames")
                c_dur = round(float(dur_frames) / max(1, fps), 1) if dur_frames else round(fallback_dur, 1)
                vision_mode = await asyncio.to_thread(analyze_clip_vision, out_mp4)
                all_text = " ".join(
                    [item["title"], hook_val, badge_val, cta_val] + [c.get("text", "") for c in captions]
                )
                risk_words = scan_risk_words(all_text)
                cap_txt = " ".join(c.get("text", "") for c in captions)
                score_detail = evaluate_qianchuan_clip(
                    c_dur,
                    item["title"],
                    hook_val,
                    item["selling_angle"],
                    cap_txt,
                    risk_words,
                    llm_score=item.get("score"),
                    cta_text=cta_val,
                    vision_mode=vision_mode,
                    captions=captions,
                    llm_dims=item.get("score_dims"),
                    llm_bottleneck=str(item.get("bottleneck") or ""),
                )
                final_score = score_detail["score"]
                review_status = "pending" if risk_words else "basket"
                ad_titles = item.get("ad_titles") or [
                    f"{hook_val} #直播间实拍",
                    f"实拍细节看过来：{item['title']}",
                    f"核心卖点实测：{item['selling_angle'][:24]}",
                ]

                conn = get_conn()
                try:
                    conn.execute(
                        """
                        UPDATE clips
                        SET props_path = ?, duration_sec = ?, score = ?, hook_text = ?, badge_text = ?, cta_text = ?,
                            vision_mode = ?, risk_words_json = ?, captions_json = ?, status = 'completed',
                            review_status = ?, ad_titles_json = ?, score_detail_json = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            str(props_path),
                            c_dur,
                            final_score,
                            hook_val,
                            badge_val,
                            cta_val,
                            vision_mode,
                            json.dumps(risk_words, ensure_ascii=False),
                            json.dumps(captions, ensure_ascii=False),
                            review_status,
                            json.dumps(ad_titles, ensure_ascii=False),
                            json.dumps(score_detail, ensure_ascii=False),
                            int(time.time()),
                            clip_uid,
                        ),
                    )
                    conn.commit()
                finally:
                    conn.close()
                add_ledger_record("render_plan", clip_uid, -10, f"直驱方案 Remotion 渲染 ({item['title']})")
                ok_count += 1
            except Exception:
                logger.exception("Render-plan clip failed for %s", clip_uid)
                conn = get_conn()
                try:
                    conn.execute("UPDATE clips SET status = 'failed' WHERE id = ?", (clip_uid,))
                    conn.commit()
                finally:
                    conn.close()

        if ok_count > 0:
            _update_session_state(session_id, "completed", f"已完成 {ok_count}/{total} 条直驱方案成片渲染")
        else:
            _update_session_state(session_id, "failed", "直驱方案全部切片渲染失败，请检查日志")
    except Exception as exc:
        logger.exception("Render-plan pipeline failed for %s", session_id)
        _update_session_state(session_id, "failed", f"直驱渲染异常: {str(exc)[:180]}")


@app.post("/api/sessions/{session_id}/render-plan")
async def render_session_plan(session_id: str, req: RenderPlanRequest) -> dict[str, Any]:
    if not req.clips:
        raise HTTPException(status_code=400, detail="clips 方案不能为空")
    for idx, c in enumerate(req.clips, start=1):
        if c.end <= c.start + 1.0:
            raise HTTPException(status_code=400, detail=f"第 {idx} 条切片 end 必须大于 start 至少 1 秒")

    conn = get_conn()
    try:
        sess = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        sess_product_id = str(sess["product_id"] or "")
        t_path_str = str(sess["transcript_path"] or "")
    finally:
        conn.close()

    source_mp4 = _find_session_source_video(session_id)
    if not source_mp4:
        raise HTTPException(status_code=404, detail="场次母片文件不存在")

    sess_dir = _sessions_dir() / session_id
    sess_dir.mkdir(parents=True, exist_ok=True)
    transcript_path = Path(t_path_str) if t_path_str else (sess_dir / "transcript.json")
    if not transcript_path.exists():
        transcript_path = sess_dir / "transcript.json"
        transcript_path.write_text(
            json.dumps({"text": "", "language": "zh", "segments": []}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    plan_items: list[dict[str, Any]] = []
    jobs: list[tuple[str, dict[str, Any]]] = []
    created_clips: list[dict[str, Any]] = []
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    batch_tag = uuid.uuid4().hex[:4]

    conn = get_conn()
    try:
        for idx, item in enumerate(req.clips, start=1):
            title_val = apply_dynamic_typos(item.title.strip()) or f"精选切片 #{idx}"
            hook_val = apply_dynamic_typos(item.hook_text.strip()) or title_val
            badge_val = apply_dynamic_typos(item.badge_text.strip()) or "源头品质实拍"
            cta_val = apply_dynamic_typos(item.cta_text.strip()) or "现货直发 · 7天无理由 · 运费险"
            angle_val = item.selling_angle.strip() or "核心卖点提炼"
            ad_titles = [apply_dynamic_typos(str(t).strip()) for t in (item.ad_titles or []) if str(t).strip()]
            plan_entry: dict[str, Any] = {
                "id": idx,
                "title": title_val,
                "start": round(float(item.start), 2),
                "end": round(float(item.end), 2),
                "hook_text": hook_val,
                "badge_text": badge_val,
                "cta_text": cta_val,
                "selling_angle": angle_val,
                "score": item.score,
                "score_dims": item.score_dims,
                "bottleneck": item.bottleneck.strip(),
                "ad_titles": ad_titles,
                "captions": item.captions,
            }
            plan_items.append(plan_entry)

            clip_uid = f"{session_id}_p{idx:02d}_{batch_tag}"
            est_dur = round(float(item.end) - float(item.start), 1)
            risk_words = scan_risk_words(f"{title_val} {hook_val} {badge_val} {cta_val}")
            init_sd = evaluate_qianchuan_clip(
                est_dur,
                title_val,
                hook_val,
                angle_val,
                risk_words=risk_words,
                llm_score=item.score,
                cta_text=cta_val,
                vision_mode="single_face_ready",
                llm_dims=item.score_dims,
                llm_bottleneck=item.bottleneck.strip(),
            )
            init_titles = ad_titles or [f"{hook_val} #直播间实拍"]
            conn.execute(
                """
                INSERT INTO clips (
                    id, session_id, title, video_url, poster_url, props_path,
                    duration_sec, start_sec, end_sec, score, selling_angle,
                    hook_text, badge_text, cta_text, vision_mode,
                    risk_words_json, captions_json, status, parent_clip_id,
                    review_status, product_id, ad_titles_json, variant_style, score_detail_json, updated_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clip_uid,
                    session_id,
                    title_val,
                    f"/media/clips/{clip_uid}.mp4",
                    f"/media/clips/{clip_uid}.jpg",
                    "",
                    est_dur,
                    float(item.start),
                    float(item.end),
                    init_sd["score"],
                    angle_val,
                    hook_val,
                    badge_val,
                    cta_val,
                    "single_face_ready",
                    json.dumps(risk_words, ensure_ascii=False),
                    json.dumps(normalize_captions(item.captions, fps=30) if item.captions else [], ensure_ascii=False),
                    "rendering",
                    None,
                    "pending",
                    sess_product_id,
                    json.dumps(init_titles, ensure_ascii=False),
                    "gold",
                    json.dumps(init_sd, ensure_ascii=False),
                    0,
                    now,
                ),
            )
            c_row = conn.execute("SELECT * FROM clips WHERE id = ?", (clip_uid,)).fetchone()
            created_clips.append(row_to_clip(c_row))
            jobs.append((clip_uid, plan_entry))
        conn.commit()
    finally:
        conn.close()

    plan_path = sess_dir / "clips_plan.json"
    plan_path.write_text(json.dumps(plan_items, ensure_ascii=False, indent=2), encoding="utf-8")
    _update_session_state(session_id, "rendering", f"已接收 {len(jobs)} 条直驱切片方案，开始渲染...")

    _spawn_bg(
        _bg_render_plan_pipeline(
            session_id,
            source_mp4,
            transcript_path,
            plan_path,
            jobs,
            req.silence_cut,
        )
    )
    return {"session_id": session_id, "status": "rendering", "clips": created_clips}


@app.post("/api/sessions/upload")
async def upload_session(
    file: UploadFile = File(...),
    title: str = Form(default=""),
) -> dict[str, Any]:
    session_id = f"s_{uuid.uuid4().hex[:6]}"
    sess_dir = _sessions_dir() / session_id
    sess_dir.mkdir(parents=True, exist_ok=True)
    raw_ext = Path(file.filename or "source.mp4").suffix.lower()
    ext = raw_ext if raw_ext in _ALLOWED_VIDEO_EXTS else ".mp4"
    dest = sess_dir / f"source{ext}"
    with open(dest, "wb") as f:
        while chunk := await file.read(1024 * 256):
            f.write(chunk)

    sess_title = title.strip() or Path(file.filename or "直播录屏").stem
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    source_url = f"/media/sessions/{session_id}/source{ext}"
    progress_msg = "视频已上传，正在排队进入智能切片流水线..."
    conn = get_conn()
    try:
        conn.execute(
            """
            INSERT INTO sessions (id, title, source_url, duration_sec, status, progress_msg, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (session_id, sess_title, source_url, 0.0, "processing", progress_msg, now),
        )
        conn.commit()
    finally:
        conn.close()

    _spawn_bg(_run_upload_pipeline(session_id, dest))
    return {
        "id": session_id,
        "title": sess_title,
        "source_url": source_url,
        "status": "processing",
        "progress_msg": progress_msg,
    }


@app.get("/api/clips/basket")
async def list_global_basket_clips() -> dict[str, Any]:
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM clips WHERE review_status = 'basket' AND status = 'completed' ORDER BY created_at DESC, id ASC"
        ).fetchall()
        return {"clips": [row_to_clip(r) for r in rows]}
    finally:
        conn.close()


@app.get("/api/sessions/{session_id}/clips")
async def list_session_clips(session_id: str) -> dict[str, Any]:
    conn = get_conn()
    try:
        trashed_count = conn.execute("SELECT COUNT(*) FROM clips WHERE review_status = 'trashed'").fetchone()[0]
        if session_id == "__trash__":
            rows = conn.execute(
                "SELECT * FROM clips WHERE review_status = 'trashed' ORDER BY updated_at DESC, created_at DESC"
            ).fetchall()
        elif session_id == "__all__":
            rows = conn.execute(
                "SELECT * FROM clips WHERE review_status != 'trashed' ORDER BY created_at DESC, id ASC"
            ).fetchall()
        elif session_id == "__live__":
            rows = conn.execute(
                "SELECT * FROM clips WHERE session_id LIKE 's_live_%' AND review_status != 'trashed' ORDER BY created_at DESC, id ASC"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM clips WHERE session_id = ? AND review_status != 'trashed' ORDER BY created_at ASC, id ASC",
                (session_id,),
            ).fetchall()
        return {"session_id": session_id, "trashed_count": trashed_count, "clips": [row_to_clip(r) for r in rows]}
    finally:
        conn.close()


class RerenderRequest(BaseModel):
    hook_text: str | None = None
    badge_text: str | None = None
    cta_text: str | None = None
    captions: list[dict[str, Any]] | None = None
    mirror_horizontal: bool | None = None


def _invoke_remotion_render(props_path: Path, out_mp4: Path, out_jpg: Path | None = None) -> None:
    if not REMOTION_RENDER_ONE.exists():
        raise RuntimeError(f"remotion/render_one.py not found at {REMOTION_RENDER_ONE}")
    cmd = [
        sys.executable,
        str(REMOTION_RENDER_ONE),
        "--props",
        str(props_path),
        "--out",
        str(out_mp4),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"remotion render failed: {proc.stderr[-400:]}")


async def _bg_rerender_clip(clip_id: str, props_path: Path, out_mp4: Path, out_jpg: Path) -> None:
    try:
        async with _RENDER_SEM:
            await asyncio.to_thread(_invoke_remotion_render, props_path, out_mp4, out_jpg)
        ts = int(time.time())
        conn = get_conn()
        try:
            conn.execute(
                "UPDATE clips SET status = 'completed', updated_at = ? WHERE id = ?",
                (ts, clip_id),
            )
            conn.commit()
        finally:
            conn.close()
        add_ledger_record("rerender", clip_id, -10, f"Remotion 精修重出成片 ({clip_id})")
    except Exception:
        logger.exception("Background rerender failed for %s", clip_id)
        conn = get_conn()
        try:
            conn.execute("UPDATE clips SET status = 'failed' WHERE id = ?", (clip_id,))
            conn.commit()
        finally:
            conn.close()


@app.post("/api/clips/{clip_id}/rerender")
async def rerender_clip(clip_id: str, req: RerenderRequest) -> dict[str, Any]:
    clips_dir = _clips_dir()
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM clips WHERE id = ?", (clip_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Clip not found")
        clip = row_to_clip(row)
        props_path = Path(row["props_path"]) if row["props_path"] else (clips_dir / f"{clip_id}.props.json")
    finally:
        conn.close()

    props: dict[str, Any] = {}
    if props_path.exists():
        props = json.loads(props_path.read_text(encoding="utf-8"))
    fps = int(props.get("fps") or 30)

    hook_text = apply_dynamic_typos(req.hook_text if req.hook_text is not None else clip["hook_text"])
    badge_text = apply_dynamic_typos(req.badge_text if req.badge_text is not None else clip["badge_text"])
    cta_text = apply_dynamic_typos(req.cta_text if req.cta_text is not None else clip["cta_text"])
    raw_captions = req.captions if req.captions is not None else clip["captions"]
    captions = normalize_captions(raw_captions, fps=fps)
    mirror_horizontal = (
        req.mirror_horizontal
        if req.mirror_horizontal is not None
        else bool(clip.get("mirror_horizontal", False))
    )

    props["hookText"] = hook_text
    props["badgeText"] = badge_text
    props["ctaText"] = cta_text
    props["captions"] = captions
    props["mirrorHorizontal"] = mirror_horizontal
    props_path.parent.mkdir(parents=True, exist_ok=True)
    props_path.write_text(json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8")

    all_text = " ".join([clip["title"], hook_text, badge_text, cta_text] + [c.get("text", "") for c in captions])
    risk_words = scan_risk_words(all_text)
    cap_txt = " ".join(c.get("text", "") for c in captions)
    score_detail = evaluate_qianchuan_clip(
        float(clip.get("duration_sec") or 0.0),
        clip["title"],
        hook_text,
        clip.get("selling_angle") or "",
        cap_txt,
        risk_words,
        cta_text=cta_text,
        vision_mode=clip.get("vision_mode") or "single_face_ready",
        captions=captions,
    )

    prev_snapshot = json.dumps(
        {
            "hook_text": clip["hook_text"],
            "badge_text": clip["badge_text"],
            "cta_text": clip["cta_text"],
            "captions": clip["captions"],
            "mirror_horizontal": bool(clip.get("mirror_horizontal", False)),
        },
        ensure_ascii=False,
    )

    conn = get_conn()
    try:
        conn.execute(
            """
            UPDATE clips
            SET props_path = ?, hook_text = ?, badge_text = ?, cta_text = ?,
                captions_json = ?, risk_words_json = ?, mirror_horizontal = ?, prev_snapshot_json = ?,
                score = ?, score_detail_json = ?, status = 'rendering'
            WHERE id = ?
            """,
            (
                str(props_path),
                hook_text,
                badge_text,
                cta_text,
                json.dumps(captions, ensure_ascii=False),
                json.dumps(risk_words, ensure_ascii=False),
                1 if mirror_horizontal else 0,
                prev_snapshot,
                score_detail["score"],
                json.dumps(score_detail, ensure_ascii=False),
                clip_id,
            ),
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM clips WHERE id = ?", (clip_id,)).fetchone()
    finally:
        conn.close()

    out_mp4 = clips_dir / f"{clip_id}.mp4"
    out_jpg = clips_dir / f"{clip_id}.jpg"
    _spawn_bg(_bg_rerender_clip(clip_id, props_path, out_mp4, out_jpg))
    return row_to_clip(updated)


@app.post("/api/clips/{clip_id}/undo-rerender")
async def undo_rerender_clip(clip_id: str) -> dict[str, Any]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM clips WHERE id = ?", (clip_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Clip not found")
        snap_raw = row["prev_snapshot_json"] or ""
    finally:
        conn.close()
    if not snap_raw:
        raise HTTPException(status_code=400, detail="暂无可恢复的上一版成片")
    snap = json.loads(snap_raw)
    req = RerenderRequest(
        hook_text=snap.get("hook_text"),
        badge_text=snap.get("badge_text"),
        cta_text=snap.get("cta_text"),
        captions=snap.get("captions"),
        mirror_horizontal=snap.get("mirror_horizontal"),
    )
    return await rerender_clip(clip_id, req)


class FissionRequest(BaseModel):
    count: int = 3
    variants: list[dict[str, str]] | None = None


async def _bg_fission_render(parent_id: str, jobs: list[tuple[str, Path, Path, Path]]) -> None:
    for child_id, c_props_path, c_mp4, c_jpg in jobs:
        try:
            async with _RENDER_SEM:
                await asyncio.to_thread(_invoke_remotion_render, c_props_path, c_mp4, c_jpg)
            ts = int(time.time())
            poster_url = f"/media/clips/{child_id}.jpg" if c_jpg.exists() else f"/media/clips/{parent_id}.jpg"
            conn = get_conn()
            try:
                conn.execute(
                    "UPDATE clips SET poster_url = ?, status = 'completed', updated_at = ? WHERE id = ?",
                    (poster_url, ts, child_id),
                )
                conn.commit()
            finally:
                conn.close()
            add_ledger_record("fission", child_id, -10, f"赛马 Hook 裂变成片 ({child_id})")
        except Exception:
            logger.exception("Fission child render failed for %s", child_id)
            conn = get_conn()
            try:
                conn.execute("UPDATE clips SET status = 'failed' WHERE id = ?", (child_id,))
                conn.commit()
            finally:
                conn.close()


@app.post("/api/clips/{clip_id}/fission")
async def fission_clip(clip_id: str, req: FissionRequest | None = None) -> dict[str, Any]:
    count = max(1, min(5, req.count if req else 3))
    clips_dir = _clips_dir()
    clips_dir.mkdir(parents=True, exist_ok=True)

    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM clips WHERE id = ?", (clip_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Clip not found")
        parent = row_to_clip(row)
        raw_parent_poster = str(row["poster_url"]).split("?")[0]
        parent_props_path = Path(row["props_path"]) if row["props_path"] else (clips_dir / f"{clip_id}.props.json")
        parent_prod = None
        if parent.get("product_id"):
            p_row = conn.execute("SELECT * FROM products WHERE id = ?", (parent["product_id"],)).fetchone()
            if p_row:
                parent_prod = dict(p_row)
    finally:
        conn.close()

    if req and req.variants is not None:
        variants = [
            {
                "hook_text": apply_dynamic_typos(str(v.get("hook_text") or parent["hook_text"])).strip()[:24],
                "badge_text": apply_dynamic_typos(str(v.get("badge_text") or parent["badge_text"])).strip()[:18],
                "cta_text": apply_dynamic_typos(str(v.get("cta_text") or parent["cta_text"])).strip()[:20],
            }
            for v in req.variants[:5]
            if isinstance(v, dict)
        ]
        if not variants:
            raise HTTPException(status_code=400, detail="variants 不能为空")
    else:
        variants = await generate_fission_hooks(
            parent["title"], parent["selling_angle"], parent["hook_text"], count=count, product=parent_prod
        )
    base_props: dict[str, Any] = {}
    if parent_props_path.exists():
        base_props = json.loads(parent_props_path.read_text(encoding="utf-8"))

    children: list[dict[str, Any]] = []
    jobs: list[tuple[str, Path, Path, Path]] = []
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    variant_styles = [("gold", 0.0), ("platinum", 2.6), ("amber", 5.2)]
    for idx, var in enumerate(variants, start=1):
        child_id = f"{clip_id}_v{idx}_{uuid.uuid4().hex[:4]}"
        c_props_path = clips_dir / f"{child_id}.props.json"
        c_mp4 = clips_dir / f"{child_id}.mp4"
        c_jpg = clips_dir / f"{child_id}.jpg"
        v_style, phase_off = variant_styles[(idx - 1) % len(variant_styles)]

        c_props = dict(base_props)
        c_props["hookText"] = var.get("hook_text", parent["hook_text"])
        c_props["badgeText"] = var.get("badge_text", parent["badge_text"])
        c_props["ctaText"] = var.get("cta_text", parent["cta_text"])
        c_props["variantStyle"] = v_style
        c_props["camPhaseOffset"] = phase_off
        c_props_path.write_text(json.dumps(c_props, ensure_ascii=False, indent=2), encoding="utf-8")

        all_text = " ".join(
            [parent["title"], c_props["hookText"], c_props["badgeText"], c_props["ctaText"]]
            + [c.get("text", "") for c in parent["captions"]]
        )
        risk_words = scan_risk_words(all_text)
        cap_txt = " ".join(c.get("text", "") for c in parent["captions"])
        child_sd = evaluate_qianchuan_clip(
            float(parent["duration_sec"] or 0.0),
            f"{parent['title']} · 赛马#{idx}",
            c_props["hookText"],
            parent["selling_angle"],
            cap_txt,
            risk_words,
            cta_text=c_props["ctaText"],
            vision_mode=parent["vision_mode"],
            captions=parent["captions"],
        )

        conn = get_conn()
        try:
            conn.execute(
                """
                INSERT INTO clips (
                    id, session_id, title, video_url, poster_url, props_path,
                    duration_sec, start_sec, end_sec, score, selling_angle,
                    hook_text, badge_text, cta_text, vision_mode,
                    risk_words_json, captions_json, status, parent_clip_id,
                    review_status, product_id, ad_titles_json, variant_style, score_detail_json, updated_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    child_id,
                    parent["session_id"],
                    f"{parent['title']} · 赛马#{idx}",
                    f"/media/clips/{child_id}.mp4",
                    raw_parent_poster,
                    str(c_props_path),
                    parent["duration_sec"],
                    parent["start_sec"],
                    parent["end_sec"],
                    child_sd["score"],
                    parent["selling_angle"],
                    c_props["hookText"],
                    c_props["badgeText"],
                    c_props["ctaText"],
                    parent["vision_mode"],
                    json.dumps(risk_words, ensure_ascii=False),
                    json.dumps(parent["captions"], ensure_ascii=False),
                    "rendering",
                    clip_id,
                    "pending",
                    parent.get("product_id") or "",
                    json.dumps(parent.get("ad_titles") or [], ensure_ascii=False),
                    v_style,
                    json.dumps(child_sd, ensure_ascii=False),
                    0,
                    now,
                ),
            )
            conn.commit()
            c_row = conn.execute("SELECT * FROM clips WHERE id = ?", (child_id,)).fetchone()
            children.append(row_to_clip(c_row))
        finally:
            conn.close()

        jobs.append((child_id, c_props_path, c_mp4, c_jpg))

    _spawn_bg(_bg_fission_render(clip_id, jobs))
    return {"parent_clip_id": clip_id, "children": children}


@app.get("/api/anchors")
async def list_anchors() -> dict[str, Any]:
    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM anchors").fetchall()
        return {"anchors": [dict(r) for r in rows]}
    finally:
        conn.close()


@app.get("/api/ledger")
async def get_ledger() -> dict[str, Any]:
    return get_ledger_summary()


# ---------------------------------------------------------------------------
# Products, Sessions Transcript/Cut, Clips Review/RiskFix, Rooms, Export, Lexicon
# ---------------------------------------------------------------------------


class ProductCreate(BaseModel):
    spu_code: str = ""
    name: str
    price_rmb: float = 699.0
    category: str = ""
    selling_points: str = ""


@app.get("/api/products")
async def list_products() -> dict[str, Any]:
    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM products ORDER BY created_at DESC").fetchall()
        return {"products": [dict(r) for r in rows]}
    finally:
        conn.close()


@app.post("/api/products")
async def create_product(req: ProductCreate) -> dict[str, Any]:
    pid = f"prod_{uuid.uuid4().hex[:6]}"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn = get_conn()
    try:
        cnt = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] + 1
        spu = req.spu_code.strip() or f"款{cnt:02d}"
        cat = req.category.strip() or "通用电商"
        conn.execute(
            """
            INSERT INTO products (id, spu_code, name, price_rmb, category, selling_points, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (pid, spu, req.name.strip(), req.price_rmb, cat, req.selling_points.strip(), now),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
        return dict(row)
    finally:
        conn.close()


@app.delete("/api/products/{product_id}")
async def delete_product(product_id: str) -> dict[str, str]:
    conn = get_conn()
    try:
        conn.execute("DELETE FROM products WHERE id = ?", (product_id,))
        conn.commit()
        return {"status": "deleted"}
    finally:
        conn.close()


class SessionPatch(BaseModel):
    product_id: str | None = None
    title: str | None = None


@app.patch("/api/sessions/{session_id}")
async def patch_session(session_id: str, req: SessionPatch) -> dict[str, Any]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Session not found")
        if req.product_id is not None:
            conn.execute("UPDATE sessions SET product_id = ? WHERE id = ?", (req.product_id, session_id))
        if req.title is not None:
            conn.execute("UPDATE sessions SET title = ? WHERE id = ?", (req.title, session_id))
        conn.commit()
        updated = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return dict(updated)
    finally:
        conn.close()


@app.get("/api/sessions/{session_id}/transcript")
async def get_session_transcript(session_id: str) -> dict[str, Any]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT transcript_path FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Session not found")
        t_path_str = row["transcript_path"] or ""
    finally:
        conn.close()

    t_path = Path(t_path_str) if t_path_str else (_sessions_dir() / session_id / "transcript.json")
    if not t_path.exists():
        return {"session_id": session_id, "segments": []}

    raw = json.loads(t_path.read_text(encoding="utf-8"))
    segments = []
    for idx, seg in enumerate(raw.get("segments") or []):
        txt = apply_dynamic_typos(str(seg.get("text") or "").strip())
        if not txt:
            continue
        segments.append(
            {
                "id": idx,
                "start": round(float(seg.get("start") or 0.0), 2),
                "end": round(float(seg.get("end") or 0.0), 2),
                "text": txt,
            }
        )
    return {"session_id": session_id, "segments": segments}


class ManualCutRequest(BaseModel):
    start_sec: float
    end_sec: float
    title: str = ""
    hook_text: str = ""
    badge_text: str = "源头品质实拍"
    product_id: str = ""


async def _bg_manual_cut_render(
    clip_id: str,
    source_mp4: Path,
    start_sec: float,
    end_sec: float,
    title: str,
    hook_text: str,
    badge_text: str,
    transcript_segments: list[dict[str, Any]],
) -> None:
    try:
        if str(REMOTION_DIR) not in sys.path:
            sys.path.insert(0, str(REMOTION_DIR))
        from render_one import REMOTION_PUBLIC, probe_duration, render_with_remotion  # type: ignore
        from text_polish import semantic_split, tokenize_highlights  # type: ignore

        clips_dir = _clips_dir()
        clips_dir.mkdir(parents=True, exist_ok=True)
        REMOTION_PUBLIC.mkdir(parents=True, exist_ok=True)
        base_mp4 = REMOTION_PUBLIC / f"{clip_id}_base.mp4"
        out_mp4 = clips_dir / f"{clip_id}.mp4"
        props_path = clips_dir / f"{clip_id}.props.json"

        await asyncio.to_thread(
            run_ffmpeg_encode,
            lambda enc: [
                "ffmpeg", "-y", "-ss", str(start_sec), "-to", str(end_sec), "-i", str(source_mp4),
                "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
                "-r", "30", *build_h264_codec_args(enc, bitrate="4500k"), "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "128k", str(base_mp4), "-loglevel", "error",
            ],
        )
        dur = await asyncio.to_thread(probe_duration, base_mp4)
        fps = 30
        captions = []
        for seg in transcript_segments:
            s, e = float(seg.get("start") or 0), float(seg.get("end") or 0)
            if e <= start_sec or s >= end_sec:
                continue
            rel_s, rel_e = max(0.0, s - start_sec), min(end_sec - start_sec, e - start_sec)
            for ps, pe, phrase in semantic_split(seg.get("text", ""), rel_s, rel_e, max_chars=12):
                toks = []
                raw_t = tokenize_highlights(phrase) or [(phrase, False)]
                tot = max(1, sum(len(x) for x, _ in raw_t))
                ct = ps
                for tt, hl in raw_t:
                    td = (pe - ps) * (len(tt) / tot)
                    toks.append({"text": tt, "highlight": hl, "startFrame": int(round(ct * fps)), "endFrame": max(int(round(ct * fps)) + 1, int(round((ct + td) * fps)))})
                    ct += td
                captions.append({"text": phrase, "startFrame": int(round(ps * fps)), "endFrame": max(int(round(ps * fps)) + 2, int(round(pe * fps))), "tokens": toks})

        props = {
            "videoFile": base_mp4.name,
            "sourceVideoPath": str(source_mp4),
            "startSec": start_sec,
            "endSec": end_sec,
            "fps": fps,
            "durationInFrames": max(1, int(round(dur * fps))),
            "hookText": hook_text or title,
            "badgeText": badge_text,
            "ctaText": "现货直发 · 7天无理由 · 运费险",
            "captions": normalize_captions(captions, fps=fps),
        }
        props_path.write_text(json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8")

        async with _RENDER_SEM:
            await asyncio.to_thread(render_with_remotion, props_path, out_mp4)
        base_mp4.unlink(missing_ok=True)

        vision_mode = await asyncio.to_thread(analyze_clip_vision, out_mp4)
        conn = get_conn()
        try:
            conn.execute(
                """
                UPDATE clips SET duration_sec = ?, props_path = ?, captions_json = ?,
                    vision_mode = ?, status = 'completed', updated_at = ?
                WHERE id = ?
                """,
                (round(dur, 1), str(props_path), json.dumps(props["captions"], ensure_ascii=False), vision_mode, int(time.time()), clip_id),
            )
            conn.commit()
        finally:
            conn.close()
        add_ledger_record("manual_cut", clip_id, -10, f"母片区间精切 ({title})")
    except Exception:
        logger.exception("Manual cut failed for %s", clip_id)
        conn = get_conn()
        try:
            conn.execute("UPDATE clips SET status = 'failed' WHERE id = ?", (clip_id,))
            conn.commit()
        finally:
            conn.close()


@app.post("/api/sessions/{session_id}/cut")
async def manual_cut_clip(session_id: str, req: ManualCutRequest) -> dict[str, Any]:
    if req.end_sec <= req.start_sec + 2:
        raise HTTPException(status_code=400, detail="结束时间必须大于开始时间至少 2 秒")

    conn = get_conn()
    try:
        sess = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        t_path_str = sess["transcript_path"] or ""
    finally:
        conn.close()

    source_mp4 = _sessions_dir() / session_id / "source_clean.mp4"
    if not source_mp4.exists():
        source_mp4 = _sessions_dir() / session_id / "source.mp4"
    if not source_mp4.exists():
        raise HTTPException(status_code=404, detail="场次母片文件不存在")

    t_path = Path(t_path_str) if t_path_str else (_sessions_dir() / session_id / "transcript.json")
    segs = json.loads(t_path.read_text(encoding="utf-8")).get("segments", []) if t_path.exists() else []

    final_title = req.title.strip()
    final_hook = req.hook_text.strip()
    final_badge = req.badge_text.strip()
    final_prod = req.product_id.strip()
    if not final_title or not final_hook or not final_prod:
        conn = get_conn()
        try:
            prods = [dict(r) for r in conn.execute("SELECT * FROM products").fetchall()]
        finally:
            conn.close()
        seg_slice = [s for s in segs if float(s.get("end") or 0) >= req.start_sec and float(s.get("start") or 0) <= req.end_sec]
        draft = await draft_cut_copy(seg_slice, prods)
        final_title = final_title or draft["title"]
        final_hook = final_hook or draft["hook_text"]
        final_badge = final_badge if final_badge != "源头品质实拍" else draft["badge_text"]
        final_prod = final_prod or draft["product_id"]

    clip_id = f"{session_id}_m_{uuid.uuid4().hex[:4]}"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    hook = final_hook or final_title
    cta_default = "现货直发 · 7天无理由 · 运费险"
    risk_words = scan_risk_words(f"{final_title} {hook} {final_badge}")
    cut_dur = round(req.end_sec - req.start_sec, 1)
    cut_sd = evaluate_qianchuan_clip(
        cut_dur,
        final_title,
        hook,
        "人工精选区间补切",
        risk_words=risk_words,
        cta_text=cta_default,
        vision_mode="single_face_ready",
    )

    conn = get_conn()
    try:
        conn.execute(
            """
            INSERT INTO clips (
                id, session_id, title, video_url, poster_url, props_path,
                duration_sec, start_sec, end_sec, score, selling_angle,
                hook_text, badge_text, cta_text, vision_mode,
                risk_words_json, captions_json, status, parent_clip_id,
                review_status, product_id, ad_titles_json, variant_style, score_detail_json, updated_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clip_id, session_id, final_title, f"/media/clips/{clip_id}.mp4", f"/media/clips/{clip_id}.jpg", "",
                cut_dur, req.start_sec, req.end_sec, cut_sd["score"], "人工精选区间补切",
                hook, final_badge, cta_default, "single_face_ready",
                json.dumps(risk_words, ensure_ascii=False), "[]", "rendering", None,
                "pending", final_prod, json.dumps([f"{hook} #直播间实拍"], ensure_ascii=False), "gold",
                json.dumps(cut_sd, ensure_ascii=False), 0, now,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM clips WHERE id = ?", (clip_id,)).fetchone()
    finally:
        conn.close()

    _spawn_bg(_bg_manual_cut_render(clip_id, source_mp4, req.start_sec, req.end_sec, final_title, hook, final_badge, segs))
    return row_to_clip(row)


class ClipPatch(BaseModel):
    review_status: str | None = None
    product_id: str | None = None
    ad_titles: list[str] | None = None


@app.patch("/api/clips/{clip_id}")
async def patch_clip(clip_id: str, req: ClipPatch) -> dict[str, Any]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM clips WHERE id = ?", (clip_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Clip not found")
        if req.review_status is not None:
            if req.review_status not in _VALID_REVIEW_STATUSES:
                raise HTTPException(status_code=400, detail="Invalid review_status")
            conn.execute("UPDATE clips SET review_status = ? WHERE id = ?", (req.review_status, clip_id))
        if req.product_id is not None:
            conn.execute("UPDATE clips SET product_id = ? WHERE id = ?", (req.product_id, clip_id))
        if req.ad_titles is not None:
            conn.execute("UPDATE clips SET ad_titles_json = ? WHERE id = ?", (json.dumps(req.ad_titles, ensure_ascii=False), clip_id))
        conn.commit()
        updated = conn.execute("SELECT * FROM clips WHERE id = ?", (clip_id,)).fetchone()
        return row_to_clip(updated)
    finally:
        conn.close()


class BatchBasketRequest(BaseModel):
    session_id: str


@app.post("/api/clips/batch-basket")
async def batch_add_to_basket(req: BatchBasketRequest) -> dict[str, Any]:
    conn = get_conn()
    try:
        where = "risk_words_json = '[]' AND status = 'completed' AND score >= 82 AND duration_sec >= 18.0 AND review_status NOT IN ('basket', 'trashed')"
        params: tuple[Any, ...] = ()
        if req.session_id == "__live__":
            where += " AND session_id LIKE 's_live_%'"
        elif req.session_id != "__all__":
            where += " AND session_id = ?"
            params = (req.session_id,)

        rows = conn.execute(f"SELECT id, review_status FROM clips WHERE {where}", params).fetchall()
        prev_statuses = {r["id"]: (r["review_status"] or "pending") for r in rows}
        clip_ids = list(prev_statuses.keys())
        if clip_ids:
            placeholders = ",".join("?" for _ in clip_ids)
            conn.execute(f"UPDATE clips SET review_status = 'basket' WHERE id IN ({placeholders})", clip_ids)
            conn.commit()
        return {"updated": len(clip_ids), "clip_ids": clip_ids, "previous_statuses": prev_statuses}
    finally:
        conn.close()


@app.post("/api/clips/{clip_id}/fix-risk")
async def fix_clip_risk_words(clip_id: str) -> dict[str, Any]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM clips WHERE id = ?", (clip_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Clip not found")
        clip = row_to_clip(row)
    finally:
        conn.close()

    new_captions = [{**c, "text": sanitize_risk_words(str(c.get("text") or ""))} for c in clip["captions"]]
    req = RerenderRequest(
        hook_text=sanitize_risk_words(clip["hook_text"]),
        badge_text=sanitize_risk_words(clip["badge_text"]),
        cta_text=sanitize_risk_words(clip["cta_text"]),
        captions=new_captions,
    )
    return await rerender_clip(clip_id, req)


@app.post("/api/clips/{clip_id}/generate-titles")
async def regen_clip_titles(clip_id: str) -> dict[str, Any]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM clips WHERE id = ?", (clip_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Clip not found")
        clip = row_to_clip(row)
        clip_prod = None
        if clip.get("product_id"):
            p_row = conn.execute("SELECT * FROM products WHERE id = ?", (clip["product_id"],)).fetchone()
            if p_row:
                clip_prod = dict(p_row)
    finally:
        conn.close()

    titles, titles_mode = await generate_ad_titles_with_mode(
        clip["title"], clip["selling_angle"], clip["hook_text"], count=5, product=clip_prod
    )
    conn = get_conn()
    try:
        conn.execute("UPDATE clips SET ad_titles_json = ? WHERE id = ?", (json.dumps(titles, ensure_ascii=False), clip_id))
        conn.commit()
        updated = conn.execute("SELECT * FROM clips WHERE id = ?", (clip_id,)).fetchone()
        return {**row_to_clip(updated), "titles_mode": titles_mode}
    finally:
        conn.close()


class RoomCreate(BaseModel):
    name: str = ""
    room_url: str
    spu_id: str = ""
    segment_sec: int = 600
    clip_dur_mode: str = "cart_30_50"
    auto_start: bool = False


@app.get("/api/rooms")
async def list_rooms() -> dict[str, Any]:
    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM live_rooms ORDER BY created_at DESC").fetchall()
        return {"rooms": [dict(r) for r in rows]}
    finally:
        conn.close()


@app.post("/api/rooms")
async def create_room(req: RoomCreate) -> dict[str, Any]:
    rid = f"room_{uuid.uuid4().hex[:6]}"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    clean_url = await resolve_douyin_url(req.room_url)
    room_name = req.name.strip()
    spu_id = req.spu_id.strip()
    init_msg = "已添加直播间，点击「开启自动跟播」即可自动抓流切片"

    if not room_name or req.auto_start:
        probe = await probe_douyin_room(clean_url)
        clean_url = probe.get("normalized_url") or clean_url
        if not room_name:
            room_name = str(probe.get("anchor_name") or "").strip() or clean_url.rstrip("/").split("/")[-1] or "抖音直播间"
        if not spu_id:
            conn = get_conn()
            try:
                prods = [dict(r) for r in conn.execute("SELECT * FROM products").fetchall()]
            finally:
                conn.close()
            spu_id = auto_match_product_id(f"{room_name} {probe.get('title', '')}", prods)
        if probe.get("message"):
            init_msg = probe["message"]

    conn = get_conn()
    try:
        conn.execute(
            """
            INSERT INTO live_rooms (id, name, room_url, spu_id, status, segment_sec, clip_dur_mode, last_check_msg, created_at)
            VALUES (?, ?, ?, ?, 'idle', ?, ?, ?, ?)
            """,
            (rid, room_name, clean_url, spu_id, max(60, req.segment_sec), req.clip_dur_mode, init_msg, now),
        )
        conn.commit()
    finally:
        conn.close()

    if req.auto_start:
        await start_room(rid)

    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM live_rooms WHERE id = ?", (rid,)).fetchone()
        return dict(row)
    finally:
        conn.close()


@app.delete("/api/rooms/{room_id}")
async def delete_room(room_id: str) -> dict[str, str]:
    stop_room_monitor(room_id)
    conn = get_conn()
    try:
        conn.execute("DELETE FROM live_rooms WHERE id = ?", (room_id,))
        conn.commit()
        return {"status": "deleted"}
    finally:
        conn.close()


@app.post("/api/rooms/{room_id}/probe")
async def probe_room(room_id: str) -> dict[str, Any]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM live_rooms WHERE id = ?", (room_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Room not found")
        room_url = row["room_url"]
    finally:
        conn.close()

    res = await probe_douyin_room(room_url)
    clean_url = res.get("normalized_url") or room_url
    conn = get_conn()
    try:
        conn.execute(
            "UPDATE live_rooms SET room_url = ?, last_check_msg = ? WHERE id = ?",
            (clean_url, res["message"], room_id),
        )
        conn.commit()
    finally:
        conn.close()
    return res


@app.post("/api/rooms/{room_id}/start")
async def start_room(room_id: str) -> dict[str, Any]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM live_rooms WHERE id = ?", (room_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Room not found")
        room = dict(row)
    finally:
        conn.close()

    def _update_room_status(st: str, msg: str) -> None:
        c = get_conn()
        try:
            c.execute("UPDATE live_rooms SET status = ?, last_check_msg = ? WHERE id = ?", (st, msg, room_id))
            c.commit()
        finally:
            c.close()

    async def _on_seg(seg_path: Path) -> None:
        sid = f"s_live_{uuid.uuid4().hex[:5]}"
        sess_dir = _sessions_dir() / sid
        sess_dir.mkdir(parents=True, exist_ok=True)
        target = sess_dir / "source.mp4"
        seg_path.replace(target)
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        bj_hhmm = datetime.now(timezone(timedelta(hours=8))).strftime("%H:%M")
        c = get_conn()
        try:
            cnt = c.execute("SELECT COUNT(*) FROM sessions WHERE id LIKE 's_live_%'").fetchone()[0] + 1
            c.execute(
                """
                INSERT INTO sessions (id, title, source_url, duration_sec, status, progress_msg, product_id, created_at)
                VALUES (?, ?, ?, 0.0, 'processing', '跟播分片已落盘，正在自动转写切片...', ?, ?)
                """,
                (sid, f"{room['name']} · {bj_hhmm} 分段#{cnt}", f"/media/sessions/{sid}/source.mp4", room.get("spu_id") or "", now),
            )
            c.commit()
        finally:
            c.close()
        _spawn_bg(_run_upload_pipeline(sid, target, dur_mode=str(room.get("clip_dur_mode") or "cart_30_50")))

    await start_room_monitor(
        room_id,
        room["room_url"],
        _sessions_dir() / f"_live_{room_id}",
        int(room.get("segment_sec") or 600),
        _on_seg,
        _update_room_status,
    )
    _update_room_status("monitoring", "已启动自动跟播监播，等待开播推流...")
    return {"status": "monitoring"}


@app.post("/api/rooms/{room_id}/flush")
async def flush_room(room_id: str) -> dict[str, Any]:
    ok = flush_room_segment(room_id)
    if not ok:
        raise HTTPException(status_code=400, detail="当前没有正在录制的直播流分片")
    return {"status": "flushing"}


@app.post("/api/rooms/{room_id}/stop")
async def stop_room(room_id: str) -> dict[str, Any]:
    stop_room_monitor(room_id)
    conn = get_conn()
    try:
        conn.execute("UPDATE live_rooms SET status = 'idle', last_check_msg = '已停止跟播监播' WHERE id = ?", (room_id,))
        conn.commit()
    finally:
        conn.close()
    return {"status": "idle"}


@app.get("/api/publish/batches")
async def list_publish_batches() -> dict[str, Any]:
    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM publish_batches ORDER BY created_at DESC").fetchall()
        return {"batches": [dict(r) for r in rows]}
    finally:
        conn.close()


class QianchuanPackRequest(BaseModel):
    batch_name: str = ""
    clip_ids: list[str] = []


@app.post("/api/publish/qianchuan-pack")
async def pack_qianchuan_bundle(req: QianchuanPackRequest) -> dict[str, Any]:
    conn = get_conn()
    try:
        if req.clip_ids:
            placeholders = ",".join("?" for _ in req.clip_ids)
            rows = conn.execute(f"SELECT * FROM clips WHERE id IN ({placeholders})", req.clip_ids).fetchall()
        else:
            rows = conn.execute("SELECT * FROM clips WHERE review_status = 'basket' AND status = 'completed'").fetchall()
        clips = [row_to_clip(r) for r in rows]
        prods = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM products").fetchall()}
    finally:
        conn.close()

    if not clips:
        raise HTTPException(status_code=400, detail="投流篮为空，请先将合规成片加入投流篮")

    batch_id = f"qc_{datetime.now().strftime('%m%d_%H%M')}_{uuid.uuid4().hex[:4]}"
    batch_name = req.batch_name.strip() or f"千川直投包_{datetime.now().strftime('%m%d_%H%M')}"
    batch_dir, zip_path = await asyncio.to_thread(
        build_qianchuan_bundle, batch_id, batch_name, clips, prods, _clips_dir(), _exports_dir()
    )
    zip_url = f"/media/exports/{zip_path.name}"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    conn = get_conn()
    try:
        conn.execute(
            """
            INSERT INTO publish_batches (id, name, channel, clip_ids_json, zip_url, export_dir, clip_count, created_at)
            VALUES (?, ?, 'qianchuan_hide_hp', ?, ?, ?, ?, ?)
            """,
            (batch_id, batch_name, json.dumps([c["id"] for c in clips]), zip_url, str(batch_dir), len(clips), now),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM publish_batches WHERE id = ?", (batch_id,)).fetchone()
        return dict(row)
    finally:
        conn.close()


@app.post("/api/clips/{clip_id}/jianying-draft")
async def export_jianying_draft(clip_id: str) -> dict[str, Any]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM clips WHERE id = ?", (clip_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Clip not found")
        clip = row_to_clip(row)
        props_path_val = row["props_path"] or None
    finally:
        conn.close()

    return await asyncio.to_thread(
        export_clip_to_jianying,
        clip,
        _clips_dir(),
        _exports_dir(),
        props_path=props_path_val,
        auto_import_local=True,
    )


def _delete_clip_files(clip_id: str) -> None:
    clips_dir = _clips_dir()
    for ext in (".mp4", ".jpg", ".props.json"):
        (clips_dir / f"{clip_id}{ext}").unlink(missing_ok=True)
    (REMOTION_DIR / "public" / f"{clip_id}_base.mp4").unlink(missing_ok=True)


@app.delete("/api/clips/{clip_id}")
async def delete_clip(clip_id: str) -> dict[str, Any]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT id, review_status FROM clips WHERE id = ?", (clip_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Clip not found")
        prev_status = row["review_status"] or "pending"
        conn.execute("UPDATE clips SET review_status = 'trashed', updated_at = ? WHERE id = ?", (int(time.time()), clip_id))
        conn.commit()
        return {"status": "trashed", "id": clip_id, "previous_statuses": {clip_id: prev_status}}
    finally:
        conn.close()


class BatchClipIdsRequest(BaseModel):
    clip_ids: list[str]


class BatchClipStatusRequest(BaseModel):
    clip_ids: list[str]
    review_status: str


class RestoreClipsRequest(BaseModel):
    previous_statuses: dict[str, str]


@app.post("/api/clips/batch-delete")
async def batch_delete_clips(req: BatchClipIdsRequest) -> dict[str, Any]:
    ids = [str(cid).strip() for cid in req.clip_ids if str(cid).strip()]
    if not ids:
        return {"deleted": 0, "previous_statuses": {}}
    placeholders = ",".join("?" for _ in ids)
    conn = get_conn()
    try:
        rows = conn.execute(f"SELECT id, review_status FROM clips WHERE id IN ({placeholders})", ids).fetchall()
        prev_statuses = {r["id"]: (r["review_status"] or "pending") for r in rows}
        cur = conn.execute(
            f"UPDATE clips SET review_status = 'trashed', updated_at = ? WHERE id IN ({placeholders})",
            [int(time.time()), *ids],
        )
        conn.commit()
        return {"deleted": cur.rowcount, "previous_statuses": prev_statuses}
    finally:
        conn.close()


@app.post("/api/clips/restore")
async def restore_clips(req: RestoreClipsRequest) -> dict[str, int]:
    if not req.previous_statuses:
        return {"restored": 0}
    conn = get_conn()
    try:
        restored = 0
        for cid, prev in req.previous_statuses.items():
            safe_prev = prev if prev in ("pending", "basket", "archived") else "pending"
            cur = conn.execute("UPDATE clips SET review_status = ? WHERE id = ?", (safe_prev, cid))
            restored += cur.rowcount
        conn.commit()
        return {"restored": restored}
    finally:
        conn.close()


@app.delete("/api/clips/{clip_id}/purge")
async def purge_clip(clip_id: str) -> dict[str, str]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT id FROM clips WHERE id = ?", (clip_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Clip not found")
        conn.execute("DELETE FROM clips WHERE id = ?", (clip_id,))
        conn.commit()
    finally:
        conn.close()
    _delete_clip_files(clip_id)
    return {"status": "purged", "id": clip_id}


@app.post("/api/clips/empty-trash")
async def empty_trash() -> dict[str, int]:
    conn = get_conn()
    try:
        ids = [r[0] for r in conn.execute("SELECT id FROM clips WHERE review_status = 'trashed'").fetchall()]
        if ids:
            conn.execute("DELETE FROM clips WHERE review_status = 'trashed'")
            conn.commit()
    finally:
        conn.close()
    for cid in ids:
        _delete_clip_files(cid)
    return {"purged": len(ids)}


class PolishClipRequest(BaseModel):
    clip_id: str
    angle: str = "auto"
    current_hook: str = ""
    current_badge: str = ""
    current_cta: str = ""


@app.post("/api/advisor/polish-clip")
async def advisor_polish_clip(req: PolishClipRequest) -> dict[str, Any]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM clips WHERE id = ?", (req.clip_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Clip not found")
        clip = row_to_clip(row)
        prod = None
        if clip.get("product_id"):
            p_row = conn.execute("SELECT * FROM products WHERE id = ?", (clip["product_id"],)).fetchone()
            if p_row:
                prod = dict(p_row)
    finally:
        conn.close()
    return await polish_clip_copy(
        clip,
        prod,
        angle=req.angle,
        current_hook=req.current_hook,
        current_badge=req.current_badge,
        current_cta=req.current_cta,
    )


class DraftCutRequest(BaseModel):
    session_id: str
    start_sec: float
    end_sec: float


@app.post("/api/advisor/draft-cut")
async def advisor_draft_cut(req: DraftCutRequest) -> dict[str, Any]:
    conn = get_conn()
    try:
        sess = conn.execute("SELECT transcript_path FROM sessions WHERE id = ?", (req.session_id,)).fetchone()
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        t_path_str = sess["transcript_path"] or ""
        prods = [dict(r) for r in conn.execute("SELECT * FROM products").fetchall()]
    finally:
        conn.close()
    t_path = Path(t_path_str) if t_path_str else (_sessions_dir() / req.session_id / "transcript.json")
    segs = json.loads(t_path.read_text(encoding="utf-8")).get("segments", []) if t_path.exists() else []
    seg_slice = [s for s in segs if float(s.get("end") or 0) >= req.start_sec and float(s.get("start") or 0) <= req.end_sec]
    return await draft_cut_copy(seg_slice, prods)


@app.post("/api/clips/batch-status")
async def batch_update_clip_status(req: BatchClipStatusRequest) -> dict[str, int]:
    if req.review_status not in _VALID_REVIEW_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid review_status")
    ids = [str(cid).strip() for cid in req.clip_ids if str(cid).strip()]
    if not ids:
        return {"updated": 0}
    placeholders = ",".join("?" for _ in ids)
    conn = get_conn()
    try:
        cur = conn.execute(
            f"UPDATE clips SET review_status = ? WHERE id IN ({placeholders})",
            [req.review_status, *ids],
        )
        conn.commit()
        return {"updated": cur.rowcount}
    finally:
        conn.close()


@app.delete("/api/sessions/{session_id}")
async def delete_session(session_id: str) -> dict[str, str]:
    import shutil

    conn = get_conn()
    try:
        row = conn.execute("SELECT id FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Session not found")
        clip_ids = [r[0] for r in conn.execute("SELECT id FROM clips WHERE session_id = ?", (session_id,)).fetchall()]
        conn.execute("DELETE FROM clips WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        conn.commit()
    finally:
        conn.close()

    for cid in clip_ids:
        _delete_clip_files(cid)
    sess_dir = _sessions_dir() / session_id
    if sess_dir.exists() and sess_dir.is_dir():
        shutil.rmtree(sess_dir, ignore_errors=True)
    return {"status": "deleted", "id": session_id}


@app.delete("/api/publish/batches/{batch_id}")
async def delete_publish_batch(batch_id: str) -> dict[str, str]:
    import shutil

    conn = get_conn()
    try:
        conn.execute("DELETE FROM publish_batches WHERE id = ?", (batch_id,))
        conn.commit()
    finally:
        conn.close()
    exports_dir = _exports_dir()
    (exports_dir / f"{batch_id}.zip").unlink(missing_ok=True)
    bdir = exports_dir / batch_id
    if bdir.exists() and bdir.is_dir():
        shutil.rmtree(bdir, ignore_errors=True)
    return {"status": "deleted", "id": batch_id}


class LexiconCreate(BaseModel):
    kind: str
    source_term: str
    target_term: str = ""


@app.get("/api/lexicon")
async def list_lexicon() -> dict[str, Any]:
    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM lexicon ORDER BY kind ASC, created_at DESC").fetchall()
        return {"items": [dict(r) for r in rows]}
    finally:
        conn.close()


@app.post("/api/lexicon")
async def create_lexicon(req: LexiconCreate) -> dict[str, Any]:
    lid = f"lex_{uuid.uuid4().hex[:6]}"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn = get_conn()
    try:
        conn.execute(
            "INSERT INTO lexicon (id, kind, source_term, target_term, created_at) VALUES (?, ?, ?, ?, ?)",
            (lid, req.kind.strip(), req.source_term.strip(), req.target_term.strip(), now),
        )
        conn.commit()
        invalidate_lexicon_cache()
        row = conn.execute("SELECT * FROM lexicon WHERE id = ?", (lid,)).fetchone()
        return dict(row)
    finally:
        conn.close()


@app.delete("/api/lexicon/{lex_id}")
async def delete_lexicon(lex_id: str) -> dict[str, str]:
    conn = get_conn()
    try:
        conn.execute("DELETE FROM lexicon WHERE id = ?", (lex_id,))
        conn.commit()
        invalidate_lexicon_cache()
        return {"status": "deleted"}
    finally:
        conn.close()


def _serve_spa_path(full_path: str) -> Response:
    if full_path in ("api", "media") or full_path.startswith(("api/", "media/")):
        raise HTTPException(status_code=404, detail="Not Found")

    dist_root = FRONTEND_DIST.resolve()
    if full_path:
        candidate = (dist_root / full_path).resolve()
        if candidate.is_relative_to(dist_root) and candidate.is_file():
            return FileResponse(candidate)

    index_html = dist_root / "index.html"
    if index_html.is_file():
        return FileResponse(index_html, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})

    raise HTTPException(status_code=503, detail="Frontend dist not built yet. Run `npm run build` in frontend/.")


@app.get("/", include_in_schema=False)
async def serve_spa_root() -> Response:
    return _serve_spa_path("")


@app.get("/{full_path:path}", include_in_schema=False)
async def serve_spa_fallback(full_path: str) -> Response:
    return _serve_spa_path(full_path)


async def _serve_dual_ports() -> None:
    import uvicorn

    run_seed()
    _migrate_existing_live_data()
    host = os.environ.get("BLACKLIVE_HOST") or os.environ.get("LIVECLIP_HOST", "127.0.0.1")
    port_api = int(os.environ.get("BLACKLIVE_PORT") or os.environ.get("LIVECLIP_PORT", "8080"))

    cfg_api = uvicorn.Config(app, host=host, port=port_api, log_level="info", lifespan="off")
    srv_api = uvicorn.Server(cfg_api)
    srv_api.install_signal_handlers = lambda: None

    servers = [srv_api]
    disable_5180 = os.environ.get("BLACKLIVE_DISABLE_PORT_5180") or os.environ.get("LIVECLIP_DISABLE_PORT_5180")
    if disable_5180 != "1":
        port_ui = int(os.environ.get("BLACKLIVE_UI_PORT") or os.environ.get("LIVECLIP_UI_PORT", "5180"))
        cfg_ui = uvicorn.Config(app, host=host, port=port_ui, log_level="info", lifespan="off")
        srv_ui = uvicorn.Server(cfg_ui)
        srv_ui.install_signal_handlers = lambda: None
        servers.append(srv_ui)

    loop = asyncio.get_running_loop()

    def _shutdown() -> None:
        for s in servers:
            s.should_exit = True

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _shutdown)
        except NotImplementedError:
            pass

    await asyncio.gather(*(s.serve() for s in servers))


if __name__ == "__main__":
    asyncio.run(_serve_dual_ports())
