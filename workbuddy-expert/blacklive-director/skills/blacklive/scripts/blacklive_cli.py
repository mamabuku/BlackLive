#!/usr/bin/env python3
"""Zero-dependency lightweight CLI wrapper for BlackLive REST API."""

from __future__ import annotations

import argparse
import http.client
import json
import mimetypes
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

_LARGE_UPLOAD_HINT_BYTES = 200 * 1024 * 1024  # 200 MB
_STREAM_CHUNK_BYTES = 256 * 1024


def _request_json(
    base_url: str,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    timeout: float = 30.0,
) -> Any:
    url = base_url.rstrip("/") + path
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} {method} {path}: {detail}") from exc


def _upload_multipart(base_url: str, file_path: Path, title: str = "") -> Any:
    """Stream multipart/form-data upload in 256KB chunks without loading large videos into RAM."""
    if not file_path.is_file():
        raise FileNotFoundError(f"视频文件不存在: {file_path}")

    file_size = file_path.stat().st_size
    parsed = urllib.parse.urlparse(base_url.rstrip("/"))
    host = parsed.hostname or "127.0.0.1"
    is_https = parsed.scheme.lower() == "https"
    port = parsed.port or (443 if is_https else 80)
    base_path = parsed.path.rstrip("/")

    if file_size >= _LARGE_UPLOAD_HINT_BYTES and host in {"127.0.0.1", "localhost", "::1"}:
        size_mb = file_size / (1024 * 1024)
        print(
            f"提示: 检测到本地大文件 ({size_mb:.0f}MB)，建议改用 `blacklive_cli.py ingest` 免 HTTP 上传秒级导入。",
            file=sys.stderr,
        )

    boundary = f"----BlackLiveBoundary{uuid.uuid4().hex}"
    mime = mimetypes.guess_type(str(file_path))[0] or "video/mp4"

    prefix_parts: list[bytes] = []
    if title.strip():
        prefix_parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="title"\r\n\r\n'
                f"{title.strip()}\r\n"
            ).encode("utf-8")
        )
    prefix_parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{file_path.name}"\r\n'
            f"Content-Type: {mime}\r\n\r\n"
        ).encode("utf-8")
    )
    prefix_bytes = b"".join(prefix_parts)
    suffix_bytes = f"\r\n--{boundary}--\r\n".encode("utf-8")
    total_length = len(prefix_bytes) + file_size + len(suffix_bytes)

    conn_cls = http.client.HTTPSConnection if is_https else http.client.HTTPConnection
    conn = conn_cls(host, port, timeout=300.0)
    try:
        conn.putrequest("POST", f"{base_path}/api/sessions/upload")
        conn.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
        conn.putheader("Content-Length", str(total_length))
        conn.putheader("Accept", "application/json")
        conn.endheaders()

        conn.send(prefix_bytes)
        with open(file_path, "rb") as f:
            while chunk := f.read(_STREAM_CHUNK_BYTES):
                conn.send(chunk)
        conn.send(suffix_bytes)

        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        if resp.status >= 400:
            raise RuntimeError(f"HTTP {resp.status} POST /api/sessions/upload: {raw}")
        return json.loads(raw) if raw else {}
    finally:
        conn.close()


def _poll_session(base: str, sid: str, terminal_statuses: set[str], poll_sec: float) -> dict[str, Any]:
    while True:
        sessions = _request_json(base, "GET", "/api/sessions").get("sessions", [])
        cur = next((s for s in sessions if s["id"] == sid), None)
        if cur and cur.get("status") in terminal_statuses:
            return cur
        time.sleep(max(1.0, poll_sec))


def _print_out(data: Any, as_json: bool) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2 if as_json else 2))


def main() -> int:
    parser = argparse.ArgumentParser(description="BlackLive lightweight CLI")
    parser.add_argument(
        "--base-url",
        default=os.environ.get("BLACKLIVE_API_URL", "http://127.0.0.1:8080"),
        help="BlackLive backend URL (default: http://127.0.0.1:8080)",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("health", help="Check backend runtime health")
    sub.add_parser("sessions", help="List sessions")

    up = sub.add_parser("upload", help="Upload a local video for automatic slicing (streamed)")
    up.add_argument("video_path", type=Path)
    up.add_argument("--title", default="")
    up.add_argument("--wait", action="store_true", help="Poll until session completes or fails")
    up.add_argument("--poll-sec", type=float, default=5.0)

    ing = sub.add_parser("ingest", help="Zero-upload local path ingest (loopback only, supports 0-Key workflow)")
    ing.add_argument("video_path", type=Path)
    ing.add_argument("--title", default="")
    ing.add_argument("--product-id", default="")
    ing.add_argument("--subtitle", type=Path, default=None, help="Optional .srt/.vtt/.json subtitle file to skip ASR")
    ing.add_argument("--mode", default="transcribe_only", choices=["transcribe_only", "full"])
    ing.add_argument("--wait", action="store_true", help="Poll until session is ready_for_plan / completed / failed")
    ing.add_argument("--poll-sec", type=float, default=3.0)

    tr = sub.add_parser("transcript", help="Fetch transcript segments for a session")
    tr.add_argument("session_id")

    rp = sub.add_parser("render-plan", help="Render external clip plan JSON with zero LLM calls")
    rp.add_argument("session_id")
    rp.add_argument("plan_file", type=Path, help="JSON file containing {clips: [...]} or a clips array [...]")
    rp.add_argument("--no-silence-cut", action="store_true", help="Disable automatic silence trimming")
    rp.add_argument("--wait", action="store_true", help="Poll until session rendering completes or fails")
    rp.add_argument("--poll-sec", type=float, default=3.0)

    cl = sub.add_parser("clips", help="List clips for a session (default: __all__)")
    cl.add_argument("session_id", nargs="?", default="__all__")

    rr = sub.add_parser("rerender", help="Edit hook/badge/cta/captions and rerender a clip")
    rr.add_argument("clip_id")
    rr.add_argument("--hook", default=None)
    rr.add_argument("--badge", default=None)
    rr.add_argument("--cta", default=None)
    rr.add_argument("--captions-file", type=Path, default=None, help="Optional JSON file containing captions array")
    rr.add_argument("--mirror", dest="mirror", action="store_true", default=None)
    rr.add_argument("--no-mirror", dest="mirror", action="store_false")

    jy = sub.add_parser("jianying", help="One-click import clip to local Jianying Pro draft (or export ZIP+SRT)")
    jy.add_argument("clip_id")

    rm = sub.add_parser("room", help="Manage Douyin live rooms")
    rm_sub = rm.add_subparsers(dest="room_cmd", required=True)
    rm_sub.add_parser("list", help="List configured live rooms")
    rm_add = rm_sub.add_parser("add", help="Add a Douyin room")
    rm_add.add_argument("url_or_id")
    rm_add.add_argument("--name", default="")
    rm_add.add_argument("--start", action="store_true")
    for act in ("probe", "start", "flush", "stop"):
        p_act = rm_sub.add_parser(act, help=f"{act.capitalize()} a live room")
        p_act.add_argument("room_id")

    fis = sub.add_parser("fission", help="Generate racing hook variants for a clip")
    fis.add_argument("clip_id")
    fis.add_argument("--count", type=int, default=3)
    fis.add_argument(
        "--variants-file",
        type=Path,
        default=None,
        help="Optional JSON file with custom hook variants (skips LLM)",
    )

    pk = sub.add_parser("pack", help="Export Qianchuan ZIP bundle")
    pk.add_argument("--batch-name", default="")
    pk.add_argument("--clip-ids", default="", help="Comma-separated clip IDs (optional; defaults to basket)")

    args = parser.parse_args()
    base = args.base_url

    if args.cmd == "health":
        _print_out(_request_json(base, "GET", "/api/health"), args.json)
    elif args.cmd == "sessions":
        _print_out(_request_json(base, "GET", "/api/sessions"), args.json)
    elif args.cmd == "upload":
        res = _upload_multipart(base, args.video_path, args.title)
        if args.wait:
            res = _poll_session(base, res["id"], {"completed", "failed"}, args.poll_sec)
        _print_out(res, args.json)
    elif args.cmd == "ingest":
        body: dict[str, Any] = {
            "video_path": str(args.video_path.expanduser().resolve()),
            "title": args.title,
            "product_id": args.product_id,
            "mode": args.mode,
        }
        if args.subtitle is not None:
            body["subtitle_path"] = str(args.subtitle.expanduser().resolve())
        res = _request_json(base, "POST", "/api/sessions/ingest", body, timeout=120.0)
        if args.wait and res.get("status") not in {"ready_for_plan", "completed", "failed"}:
            res = _poll_session(base, res["id"], {"ready_for_plan", "completed", "failed"}, args.poll_sec)
        _print_out(res, args.json)
    elif args.cmd == "transcript":
        sid = urllib.parse.quote(args.session_id, safe="")
        _print_out(_request_json(base, "GET", f"/api/sessions/{sid}/transcript"), args.json)
    elif args.cmd == "render-plan":
        raw_plan = json.loads(args.plan_file.read_text(encoding="utf-8"))
        if isinstance(raw_plan, list):
            payload: dict[str, Any] = {"clips": raw_plan, "silence_cut": not args.no_silence_cut}
        elif isinstance(raw_plan, dict):
            payload = {
                "clips": raw_plan.get("clips") or [],
                "silence_cut": False if args.no_silence_cut else bool(raw_plan.get("silence_cut", True)),
            }
        else:
            raise ValueError("plan_file must be a JSON object or clips array")
        sid = urllib.parse.quote(args.session_id, safe="")
        res = _request_json(base, "POST", f"/api/sessions/{sid}/render-plan", payload, timeout=120.0)
        if args.wait:
            _poll_session(base, args.session_id, {"completed", "failed"}, args.poll_sec)
            res = _request_json(base, "GET", f"/api/sessions/{sid}/clips")
        _print_out(res, args.json)
    elif args.cmd == "clips":
        sid = urllib.parse.quote(args.session_id, safe="")
        _print_out(_request_json(base, "GET", f"/api/sessions/{sid}/clips"), args.json)
    elif args.cmd == "rerender":
        cid = urllib.parse.quote(args.clip_id, safe="")
        payload = {}
        if args.hook is not None:
            payload["hook_text"] = args.hook
        if args.badge is not None:
            payload["badge_text"] = args.badge
        if args.cta is not None:
            payload["cta_text"] = args.cta
        if args.mirror is not None:
            payload["mirror_horizontal"] = args.mirror
        if args.captions_file is not None:
            payload["captions"] = json.loads(args.captions_file.read_text(encoding="utf-8"))
        _print_out(_request_json(base, "POST", f"/api/clips/{cid}/rerender", payload), args.json)
    elif args.cmd == "jianying":
        cid = urllib.parse.quote(args.clip_id, safe="")
        _print_out(_request_json(base, "POST", f"/api/clips/{cid}/jianying-draft", {}, timeout=120.0), args.json)
    elif args.cmd == "room":
        if args.room_cmd == "list":
            _print_out(_request_json(base, "GET", "/api/rooms"), args.json)
        elif args.room_cmd == "add":
            _print_out(
                _request_json(
                    base,
                    "POST",
                    "/api/rooms",
                    {"room_url": args.url_or_id, "name": args.name, "auto_start": args.start},
                ),
                args.json,
            )
        else:
            rid = urllib.parse.quote(args.room_id, safe="")
            _print_out(_request_json(base, "POST", f"/api/rooms/{rid}/{args.room_cmd}", {}), args.json)
    elif args.cmd == "fission":
        cid = urllib.parse.quote(args.clip_id, safe="")
        payload = {"count": args.count}
        if args.variants_file is not None:
            raw_v = json.loads(args.variants_file.read_text(encoding="utf-8"))
            payload["variants"] = raw_v.get("variants") if isinstance(raw_v, dict) else raw_v
        _print_out(_request_json(base, "POST", f"/api/clips/{cid}/fission", payload), args.json)
    elif args.cmd == "pack":
        cids = [x.strip() for x in args.clip_ids.split(",") if x.strip()] if args.clip_ids else []
        _print_out(
            _request_json(
                base,
                "POST",
                "/api/publish/qianchuan-pack",
                {"batch_name": args.batch_name, "clip_ids": cids},
            ),
            args.json,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
