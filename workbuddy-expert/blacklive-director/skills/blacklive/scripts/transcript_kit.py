#!/usr/bin/env python3
"""Zero-dependency transcript parser, e-commerce typo fixer & compact window compressor.

Supports .srt / .vtt / .txt / .json -> standard transcript.json and compact
`[0.0-8.0s] ...` lines ready for LLM highlight selection. 100% Python stdlib.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

# Common ASR homophone typos in Chinese e-commerce livestreams (ordered longest-first).
DEFAULT_ECOM_TYPOS: list[tuple[str, str]] = [
    ("七天无里由", "七天无理由"),
    ("7天无里由", "7天无理由"),
    ("不锈钢内丹", "不锈钢内胆"),
    ("无刷电击", "无刷电机"),
    ("负离纸", "负离子"),
    ("小黄测", "小黄车"),
    ("小黄扯", "小黄车"),
    ("小黄撤", "小黄车"),
    ("运飞险", "运费险"),
    ("油费险", "运费险"),
    ("优汇券", "优惠券"),
    ("优会券", "优惠券"),
    ("有惠券", "优惠券"),
    ("下方连接", "下方链接"),
    ("一号连接", "1号链接"),
    ("二号连接", "2号链接"),
    ("1号连接", "1号链接"),
    ("2号连接", "2号链接"),
    ("列节", "链接"),
    ("原头工厂", "源头工厂"),
    ("原头直发", "源头直发"),
    ("专贵", "专柜"),
    ("质宝", "质保"),
    ("锁文", "锁温"),
]

_TS_RE = re.compile(r"(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?:[.,](\d{1,3}))?")
_TXT_RANGE_RE = re.compile(
    r"^\s*\[(\d+(?:\.\d+)?)\s*[-–~]\s*(\d+(?:\.\d+)?)s?\]\s*(.+?)\s*$"
)
_TXT_STAMP_RE = re.compile(
    r"^\s*[\[\(]?((?:\d{1,2}:)?\d{1,2}:\d{2}(?:[.,]\d{1,3})?)[\]\)]?\s*(?:[-–—>]\s*[\[\(]?((?:\d{1,2}:)?\d{1,2}:\d{2}(?:[.,]\d{1,3})?)[\]\)]?)?\s*(.+?)\s*$"
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _parse_ts(token: str) -> float:
    m = _TS_RE.fullmatch(token.strip())
    if not m:
        return 0.0
    h = int(m.group(1) or 0)
    mi = int(m.group(2) or 0)
    sec = int(m.group(3) or 0)
    ms_raw = m.group(4) or "0"
    ms = int(ms_raw.ljust(3, "0")[:3])
    return round(h * 3600 + mi * 60 + sec + ms / 1000.0, 2)


def _load_typo_rules(extra_map_path: Path | None = None) -> list[tuple[str, str]]:
    rules = list(DEFAULT_ECOM_TYPOS)
    if extra_map_path is not None:
        raw = json.loads(extra_map_path.read_text(encoding="utf-8-sig"))
        if isinstance(raw, dict):
            for k, v in raw.items():
                if k and isinstance(v, str):
                    rules.append((str(k), v))
        elif isinstance(raw, list):
            for item in raw:
                if isinstance(item, (list, tuple)) and len(item) >= 2 and item[0]:
                    rules.append((str(item[0]), str(item[1])))
    # Deduplicate keeping later overrides, then sort longest-first.
    dedup: dict[str, str] = {}
    for src, tgt in rules:
        dedup[src] = tgt
    return sorted(dedup.items(), key=lambda kv: len(kv[0]), reverse=True)


def fix_ecom_typos(text: str, rules: list[tuple[str, str]] | None = None) -> tuple[str, list[dict[str, Any]]]:
    """Fix common Chinese e-commerce ASR homophone typos and return (fixed_text, fixes)."""
    if not text:
        return "", []
    active_rules = rules if rules is not None else DEFAULT_ECOM_TYPOS
    out = text
    fixes: list[dict[str, Any]] = []
    for src, tgt in active_rules:
        if not src or src == tgt:
            continue
        cnt = out.count(src)
        if cnt > 0:
            out = out.replace(src, tgt)
            fixes.append({"from": src, "to": tgt, "count": cnt})
    return out, fixes


def _parse_srt_or_vtt(raw: str) -> list[dict[str, Any]]:
    content = raw.replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n{2,}", content.strip())
    segments: list[dict[str, Any]] = []
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        first_upper = lines[0].upper()
        if first_upper.startswith(("WEBVTT", "NOTE", "STYLE", "REGION")):
            continue
        ts_idx = -1
        for i, ln in enumerate(lines):
            if "-->" in ln:
                ts_idx = i
                break
        if ts_idx < 0:
            continue
        left, right = lines[ts_idx].split("-->", 1)
        start_tok = left.strip().split()[0] if left.strip() else "00:00:00,000"
        end_tok = right.strip().split()[0] if right.strip() else start_tok
        start = _parse_ts(start_tok)
        end = max(start + 0.1, _parse_ts(end_tok))
        text_lines = lines[ts_idx + 1 :]
        text = _HTML_TAG_RE.sub("", " ".join(text_lines)).strip()
        if not text:
            continue
        segments.append({"id": len(segments) + 1, "start": start, "end": end, "text": text})
    return segments


def _parse_txt(raw: str) -> list[dict[str, Any]]:
    lines = [ln.strip() for ln in raw.replace("\r\n", "\n").splitlines() if ln.strip()]
    if not lines:
        return []
    segments: list[dict[str, Any]] = []
    parsed_stamped: list[tuple[float, float | None, str]] = []
    stamped_count = 0

    for ln in lines:
        m_range = _TXT_RANGE_RE.match(ln)
        if m_range:
            stamped_count += 1
            s = round(float(m_range.group(1)), 2)
            e = round(max(s + 0.1, float(m_range.group(2))), 2)
            parsed_stamped.append((s, e, m_range.group(3).strip()))
            continue
        m_ts = _TXT_STAMP_RE.match(ln)
        if m_ts:
            stamped_count += 1
            s = _parse_ts(m_ts.group(1))
            e = _parse_ts(m_ts.group(2)) if m_ts.group(2) else None
            parsed_stamped.append((s, e, m_ts.group(3).strip()))
            continue
        parsed_stamped.append((-1.0, None, ln))

    if stamped_count > 0:
        valid_entries = [item for item in parsed_stamped if item[0] >= 0.0]
        for idx, (s, e, txt) in enumerate(valid_entries):
            if e is None:
                if idx + 1 < len(valid_entries) and valid_entries[idx + 1][0] > s:
                    e = round(valid_entries[idx + 1][0], 2)
                else:
                    est = max(2.0, round(len(txt) / 4.2, 2))
                    e = round(s + est, 2)
            segments.append({"id": idx + 1, "start": s, "end": max(round(s + 0.1, 2), e), "text": txt})
        return segments

    # Plain un-timestamped transcript: split by lines/sentences and estimate ~4.2 chars/sec.
    cursor = 0.0
    for ln in lines:
        chunks = [c.strip() for c in re.split(r"(?<=[。！？!?])", ln) if c.strip()]
        if not chunks:
            chunks = [ln]
        for chunk in chunks:
            dur = max(1.8, round(len(chunk) / 4.2, 2))
            start = round(cursor, 2)
            end = round(cursor + dur, 2)
            segments.append({"id": len(segments) + 1, "start": start, "end": end, "text": chunk})
            cursor = end
    return segments


def _parse_json(raw: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    data = json.loads(raw)
    meta: dict[str, Any] = {}
    if isinstance(data, dict):
        raw_segs = data.get("segments") or data.get("captions") or []
        for k in ("title", "language", "products"):
            if k in data:
                meta[k] = data[k]
    elif isinstance(data, list):
        raw_segs = data
    else:
        raise ValueError("JSON 转写格式必须为对象（含 segments）或数组")

    segments: list[dict[str, Any]] = []
    for seg in raw_segs:
        if not isinstance(seg, dict):
            continue
        txt = str(seg.get("text") or "").strip()
        if not txt:
            continue
        start = round(float(seg.get("start", seg.get("start_sec", 0.0))), 2)
        end = round(float(seg.get("end", seg.get("end_sec", start + 2.0))), 2)
        if end <= start:
            end = round(start + 0.1, 2)
        segments.append({"id": len(segments) + 1, "start": start, "end": end, "text": txt})
    return meta, segments


def load_transcript(
    input_path: Path,
    fix_typos: bool = True,
    typo_rules: list[tuple[str, str]] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Parse .srt/.vtt/.txt/.json into normalized transcript dict and return (transcript, typo_fixes)."""
    raw = input_path.read_text(encoding="utf-8-sig")
    ext = input_path.suffix.lower()
    meta: dict[str, Any] = {}

    if ext in {".srt", ".vtt"}:
        segments = _parse_srt_or_vtt(raw)
    elif ext == ".json":
        meta, segments = _parse_json(raw)
    else:
        segments = _parse_txt(raw)

    aggregated_fixes: dict[tuple[str, str], int] = {}
    if fix_typos:
        for seg in segments:
            fixed_text, seg_fixes = fix_ecom_typos(seg["text"], rules=typo_rules)
            seg["text"] = fixed_text
            for fx in seg_fixes:
                key = (fx["from"], fx["to"])
                aggregated_fixes[key] = aggregated_fixes.get(key, 0) + int(fx["count"])

    duration_sec = round(max((float(s["end"]) for s in segments), default=0.0), 2)
    transcript: dict[str, Any] = {
        "title": meta.get("title") or input_path.stem,
        "language": meta.get("language") or "zh",
        "duration_sec": duration_sec,
        "text": "".join(s["text"] for s in segments),
        "segments": segments,
    }
    if "products" in meta:
        transcript["products"] = meta["products"]

    fixes_list = [
        {"from": src, "to": tgt, "count": cnt}
        for (src, tgt), cnt in sorted(aggregated_fixes.items(), key=lambda item: (-item[1], item[0][0]))
    ]
    return transcript, fixes_list


def compress_segments(segments: list[dict[str, Any]], window_sec: float = 8.0) -> list[str]:
    """Group transcript segments into compact `[0.0-8.0s] ...` lines for LLM highlight selection."""
    if not segments:
        return []
    win = max(1.0, float(window_sec))
    lines: list[str] = []
    buf_start: float | None = None
    buf_end: float = 0.0
    buf_texts: list[str] = []

    for seg in segments:
        s = float(seg.get("start", 0.0))
        e = float(seg.get("end", s))
        txt = str(seg.get("text") or "").strip()
        if not txt:
            continue
        if buf_start is None:
            buf_start = s
            buf_end = e
            buf_texts = [txt]
            continue
        if (s - buf_start) < win and (e - buf_start) <= (win * 1.45):
            buf_end = max(buf_end, e)
            buf_texts.append(txt)
        else:
            lines.append(f"[{buf_start:.1f}-{buf_end:.1f}s] {' '.join(buf_texts)}")
            buf_start = s
            buf_end = e
            buf_texts = [txt]

    if buf_start is not None and buf_texts:
        lines.append(f"[{buf_start:.1f}-{buf_end:.1f}s] {' '.join(buf_texts)}")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Zero-dependency transcript parser (.srt/.vtt/.txt/.json), typo fixer & window compressor."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    for cmd_name, help_text in (
        ("parse", "Parse .srt/.vtt/.txt/.json into standard transcript.json with e-commerce typo fixing"),
        ("clean", "Fix e-commerce homophone typos and emit normalized transcript.json"),
    ):
        p = sub.add_parser(cmd_name, help=help_text)
        p.add_argument("--input", type=Path, required=True, help="Input .srt/.vtt/.txt/.json file")
        p.add_argument("--out", type=Path, default=None, help="Optional output transcript.json path")
        p.add_argument("--no-fix-typos", action="store_true", help="Skip built-in e-commerce homophone typo fixes")
        p.add_argument("--typo-map", type=Path, default=None, help="Optional JSON dict of extra typo replacements")

    p_comp = sub.add_parser("compress", help="Compress transcript into compact `[0.0-8.0s] ...` lines")
    p_comp.add_argument("--input", type=Path, required=True, help="Input .srt/.vtt/.txt/.json file")
    p_comp.add_argument("--window", type=float, default=8.0, help="Target window size in seconds (default: 8)")
    p_comp.add_argument("--out", type=Path, default=None, help="Optional output text file")
    p_comp.add_argument("--no-fix-typos", action="store_true", help="Skip built-in e-commerce homophone typo fixes")
    p_comp.add_argument("--typo-map", type=Path, default=None, help="Optional JSON dict of extra typo replacements")

    args = parser.parse_args(argv)
    if not args.input.is_file():
        print(f"错误: 输入文件不存在: {args.input}", file=sys.stderr)
        return 2

    rules = _load_typo_rules(args.typo_map)
    transcript, fixes = load_transcript(args.input, fix_typos=not args.no_fix_typos, typo_rules=rules)

    if args.cmd in {"parse", "clean"}:
        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(transcript, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            summary = {
                "out": str(args.out),
                "segment_count": len(transcript["segments"]),
                "duration_sec": transcript["duration_sec"],
                "typo_fix_count": sum(f["count"] for f in fixes),
                "typo_fixes": fixes,
            }
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        else:
            payload = dict(transcript)
            payload["typo_fixes"] = fixes
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "compress":
        lines = compress_segments(transcript["segments"], window_sec=args.window)
        header = (
            f"# {transcript['title']} | 时长 {transcript['duration_sec']:.1f}s | "
            f"共 {len(transcript['segments'])} 句 → {len(lines)} 行（窗口 {args.window:g}s）"
        )
        if fixes:
            fix_desc = "、".join(f"{f['from']}→{f['to']}×{f['count']}" for f in fixes)
            header += f"\n# 已自动纠错: {fix_desc}"
        output_text = header + "\n" + "\n".join(lines) + "\n"
        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(output_text, encoding="utf-8")
        print(output_text, end="")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
