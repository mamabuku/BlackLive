"""Douyin live stream URL resolver, probe, and TS-to-MP4 rolling recorder powered by streamget + ffmpeg."""

from __future__ import annotations

import asyncio
import logging
import re
import subprocess
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import parse_qs, urlparse

import httpx
from streamget import DouyinLiveStream

logger = logging.getLogger("liveclip.recorder")

_ACTIVE_MONITORS: dict[str, asyncio.Task[Any]] = {}
_ACTIVE_PROCS: dict[str, subprocess.Popen[bytes]] = {}
_FLUSH_FLAGS: set[str] = set()


async def resolve_douyin_url(raw_text: str) -> str:
    """Normalize Douyin search URLs, share copy-paste text, short links, or room IDs into https://live.douyin.com/<rid>."""
    text = (raw_text or "").strip()
    if not text:
        return ""

    if re.fullmatch(r"\d{5,20}", text):
        return f"https://live.douyin.com/{text}"

    url_match = re.search(r"https?://[^\s\u4e00-\u9fff]+", text)
    url = url_match.group(0) if url_match else text

    def _extract_rid(candidate: str) -> str | None:
        parsed = urlparse(candidate)
        qs = parse_qs(parsed.query)
        for key in ("live_web_rid", "web_rid", "room_id"):
            vals = qs.get(key)
            if vals and vals[0].strip():
                return vals[0].strip()
        if "live.douyin.com" in parsed.netloc:
            seg = parsed.path.strip("/").split("/")[0]
            if seg and seg not in ("root", "follow"):
                return seg
        m = re.search(r"/(?:root|follow)/live/([A-Za-z0-9_.-]+)", parsed.path)
        if m:
            return m.group(1)
        return None

    rid = _extract_rid(url)
    if rid:
        return f"https://live.douyin.com/{rid}"

    if "v.douyin.com" in url or "douyin.com" in url:
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=10.0) as client:
                resp = await client.get(url, headers={"User-Agent": "Mozilla/5.0"})
                final_url = str(resp.url)
                rid2 = _extract_rid(final_url)
                if rid2:
                    return f"https://live.douyin.com/{rid2}"
        except Exception as exc:
            logger.warning("Short URL redirect failed for %s: %s", url, exc)

    return url


async def probe_douyin_room(room_url: str) -> dict[str, Any]:
    """Probe a Douyin live room URL using streamget two-step API without throwing."""
    clean_url = await resolve_douyin_url(room_url)
    if not clean_url or clean_url.rstrip("/") == "https://live.douyin.com":
        return {
            "ok": False,
            "is_live": False,
            "anchor_name": "",
            "title": "",
            "stream_url": "",
            "normalized_url": clean_url,
            "message": "请先填入抖音直播间链接或分享口令（例如 https://live.douyin.com/房间号）",
        }

    try:
        client = DouyinLiveStream()
        raw_data = await asyncio.wait_for(client.fetch_web_stream_data(clean_url), timeout=15.0)
        stream_data = await asyncio.wait_for(client.fetch_stream_url(raw_data, "OD"), timeout=15.0)

        is_live = bool(getattr(stream_data, "is_live", False))
        anchor = str(getattr(stream_data, "anchor_name", "") or raw_data.get("anchor_name") or "")
        title = str(getattr(stream_data, "title", "") or raw_data.get("title") or "")
        stream_url = str(
            getattr(stream_data, "flv_url", "")
            or getattr(stream_data, "record_url", "")
            or getattr(stream_data, "m3u8_url", "")
            or ""
        )
        viewers = str(raw_data.get("user_count_str") or "")
        viewer_tag = f"（{viewers}在线）" if viewers else ""

        if is_live and stream_url:
            return {
                "ok": True,
                "is_live": True,
                "anchor_name": anchor,
                "title": title,
                "stream_url": stream_url,
                "normalized_url": clean_url,
                "message": f"正在直播{viewer_tag}：{anchor or '主播'} — {title or '无标题'}",
            }
        return {
            "ok": True,
            "is_live": False,
            "anchor_name": anchor,
            "title": title,
            "stream_url": "",
            "normalized_url": clean_url,
            "message": f"当前未开播（主播：{anchor or '未知'}）",
        }
    except Exception as exc:
        logger.warning("Douyin probe failed for %s: %s", clean_url, exc)
        return {
            "ok": False,
            "is_live": False,
            "anchor_name": "",
            "title": "",
            "stream_url": "",
            "normalized_url": clean_url,
            "message": f"检测异常：{str(exc)[:120]}",
        }


def _remux_ts_to_mp4(ts_path: Path) -> Path | None:
    if not ts_path.exists() or ts_path.stat().st_size < 1024 * 64:
        return None
    mp4_path = ts_path.with_suffix(".mp4")
    proc = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(ts_path),
            "-c",
            "copy",
            "-bsf:a",
            "aac_adtstoasc",
            str(mp4_path),
            "-loglevel",
            "error",
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode == 0 and mp4_path.exists() and mp4_path.stat().st_size > 1024 * 32:
        ts_path.unlink(missing_ok=True)
        return mp4_path
    return None


def _concat_with_overlap(prev_mp4: Path | None, cur_mp4: Path, overlap_sec: int = 25) -> Path:
    """Prepend last `overlap_sec` seconds of `prev_mp4` to `cur_mp4` so highlights on segment boundaries never split."""
    if prev_mp4 is None or not prev_mp4.exists() or not cur_mp4.exists():
        return cur_mp4
    tail_ts = cur_mp4.with_name(f"_tail_{cur_mp4.stem}.ts")
    cur_ts = cur_mp4.with_name(f"_cur_{cur_mp4.stem}.ts")
    list_txt = cur_mp4.with_name(f"_list_{cur_mp4.stem}.txt")
    merged_mp4 = cur_mp4.with_name(f"ov_{cur_mp4.name}")
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-sseof", f"-{overlap_sec}", "-i", str(prev_mp4), "-c", "copy", "-bsf:v", "h264_mp4toannexb", str(tail_ts), "-loglevel", "error"],
            check=True,
        )
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(cur_mp4), "-c", "copy", "-bsf:v", "h264_mp4toannexb", str(cur_ts), "-loglevel", "error"],
            check=True,
        )
        list_txt.write_text(f"file '{tail_ts}'\nfile '{cur_ts}'\n", encoding="utf-8")
        subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(list_txt), "-c", "copy", "-bsf:a", "aac_adtstoasc", str(merged_mp4), "-loglevel", "error"],
            check=True,
        )
        if merged_mp4.exists() and merged_mp4.stat().st_size > cur_mp4.stat().st_size:
            return merged_mp4
    except Exception as exc:
        logger.warning("25s overlap concat skipped: %s", exc)
    finally:
        for tmp in (tail_ts, cur_ts, list_txt):
            tmp.unlink(missing_ok=True)
    return cur_mp4


async def start_room_monitor(
    room_id: str,
    room_url: str,
    out_dir: Path,
    segment_sec: int,
    on_segment_ready: Callable[[Path], Awaitable[None]],
    on_status: Callable[[str, str], None],
) -> None:
    """Poll room until live, then record rolling MPEG-TS segments and remux to MP4."""
    if room_id in _ACTIVE_MONITORS and not _ACTIVE_MONITORS[room_id].done():
        return

    async def _loop() -> None:
        out_dir.mkdir(parents=True, exist_ok=True)
        seen_ts: set[str] = set()
        epoch = 0
        prev_mp4: Path | None = None
        try:
            while True:
                info = await probe_douyin_room(room_url)
                if not info["is_live"] or not info["stream_url"]:
                    on_status("monitoring", info["message"])
                    await asyncio.sleep(20)
                    continue

                epoch += 1
                on_status("recording", f"已捕获蓝光原画流，正在录制第 {epoch} 段 · {info['anchor_name']}")
                pattern = str(out_dir / f"e{epoch:02d}_seg_%03d.ts")
                cmd = [
                    "ffmpeg",
                    "-user_agent",
                    "Mozilla/5.0",
                    "-rw_timeout",
                    "15000000",
                    "-y",
                    "-i",
                    info["stream_url"],
                    "-c",
                    "copy",
                    "-f",
                    "segment",
                    "-segment_time",
                    str(max(60, segment_sec)),
                    "-reset_timestamps",
                    "1",
                    pattern,
                    "-loglevel",
                    "error",
                ]
                proc = subprocess.Popen(cmd)
                _ACTIVE_PROCS[room_id] = proc
                while proc.poll() is None:
                    await asyncio.sleep(3)
                    ts_files = sorted(out_dir.glob(f"e{epoch:02d}_seg_*.ts"))
                    if ts_files:
                        cur_mb = ts_files[-1].stat().st_size / (1024 * 1024)
                        on_status(
                            "recording",
                            f"正在无水印抓流（当前分片已录 {cur_mb:.1f} MB）· {info['anchor_name']} — {info['title']}",
                        )
                    for f in ts_files[:-1]:
                        if str(f) not in seen_ts:
                            seen_ts.add(str(f))
                            mp4 = await asyncio.to_thread(_remux_ts_to_mp4, f)
                            if mp4:
                                ready = await asyncio.to_thread(_concat_with_overlap, prev_mp4, mp4, 25)
                                prev_mp4 = mp4
                                await on_segment_ready(ready)

                _ACTIVE_PROCS.pop(room_id, None)
                flushed = room_id in _FLUSH_FLAGS
                _FLUSH_FLAGS.discard(room_id)
                for f in sorted(out_dir.glob(f"e{epoch:02d}_seg_*.ts")):
                    if str(f) not in seen_ts:
                        seen_ts.add(str(f))
                        mp4 = await asyncio.to_thread(_remux_ts_to_mp4, f)
                        if mp4:
                            ready = await asyncio.to_thread(_concat_with_overlap, prev_mp4, mp4, 25)
                            prev_mp4 = mp4
                            await on_segment_ready(ready)

                if flushed:
                    on_status("recording", "已截出当前片段送去自动切片，继续录制下一段...")
                    await asyncio.sleep(1)
                else:
                    on_status("monitoring", "本轮直播流结束，继续待命监听下次开播...")
                    await asyncio.sleep(15)
        except asyncio.CancelledError:
            proc = _ACTIVE_PROCS.pop(room_id, None)
            if proc and proc.poll() is None:
                proc.terminate()
            on_status("idle", "已手动停止跟播监播")
            raise
        except Exception as exc:
            logger.exception("Monitor loop failed for %s", room_id)
            on_status("idle", f"监播异常停止：{str(exc)[:100]}")

    _ACTIVE_MONITORS[room_id] = asyncio.create_task(_loop())


def flush_room_segment(room_id: str) -> bool:
    """Terminate current ffmpeg process cleanly so the recorded TS segment is flushed into the pipeline immediately."""
    proc = _ACTIVE_PROCS.get(room_id)
    if proc and proc.poll() is None:
        _FLUSH_FLAGS.add(room_id)
        proc.terminate()
        return True
    return False


def stop_room_monitor(room_id: str) -> None:
    _FLUSH_FLAGS.discard(room_id)
    proc = _ACTIVE_PROCS.pop(room_id, None)
    if proc and proc.poll() is None:
        proc.terminate()
    task = _ACTIVE_MONITORS.pop(room_id, None)
    if task and not task.done():
        task.cancel()
