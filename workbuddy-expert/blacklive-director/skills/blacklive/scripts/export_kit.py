#!/usr/bin/env python3
"""Zero-dependency Qianchuan export kit (UTF-8-BOM CSV + Jianying SRTs + render_plan.json).

Reads clips_plan.json (and optional transcript.json) and outputs:
1. `千川批量投放计划与标题表.csv` (UTF-8-BOM for lossless Excel opening)
2. Per-clip standard `.srt` subtitle files (zero-based timeline, drag straight into Jianying)
3. `render_plan.json` compatible with BlackLive `POST /api/sessions/{id}/render-plan`
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path
from typing import Any

# Allow sibling stdlib import of qianchuan_audit.py regardless of cwd.
_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import qianchuan_audit as qa  # noqa: E402


def _safe_filename(name: str, max_len: int = 40) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", (name or "clip").strip())
    cleaned = cleaned.strip("_.")
    return cleaned[:max_len] or "clip"


def _format_srt_ts(seconds: float) -> str:
    total_ms = max(0, int(round(float(seconds) * 1000)))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def _format_clock(seconds: float) -> str:
    total_sec = max(0, int(round(float(seconds))))
    mins, secs = divmod(total_sec, 60)
    return f"{mins:02d}:{secs:02d}"


def _build_srt(captions: list[dict[str, Any]], sanitize: bool = False) -> str:
    blocks: list[str] = []
    idx = 0
    for cap in captions:
        if not isinstance(cap, dict):
            continue
        text = str(cap.get("text") or "").strip()
        if not text:
            continue
        if sanitize:
            text = qa.sanitize_risk_words(text)
        s_sec = max(0.0, float(cap.get("start_sec", cap.get("start", 0.0))))
        e_sec = max(s_sec + 0.1, float(cap.get("end_sec", cap.get("end", s_sec + 2.0))))
        idx += 1
        blocks.append(f"{idx}\n{_format_srt_ts(s_sec)} --> {_format_srt_ts(e_sec)}\n{text}")
    return ("\n\n".join(blocks) + "\n") if blocks else ""


def _ensure_five_ad_titles(clip: dict[str, Any]) -> list[str]:
    existing = [qa.sanitize_risk_words(str(t).strip()) for t in (clip.get("ad_titles") or []) if str(t).strip()]
    title = qa.sanitize_risk_words(str(clip.get("title") or "直播间精选"))
    hook = qa.sanitize_risk_words(str(clip.get("hook_text") or title))
    badge = qa.sanitize_risk_words(str(clip.get("badge_text") or "源头工厂实拍"))
    angle = qa.sanitize_risk_words(str(clip.get("selling_angle") or "高转化卖点实测"))

    fallbacks = [
        f"{hook} #直播间实拍",
        f"{title}｜{badge}，看完再决定买不买",
        f"别乱花冤枉钱！{hook}",
        f"实测对比：{angle}，小黄车现货直发",
        f"{badge}｜{title}，带运费险7天无理由",
    ]
    out: list[str] = []
    for cand in existing + fallbacks:
        if cand and cand not in out:
            out.append(cand)
        if len(out) == 5:
            break
    while len(out) < 5:
        out.append("")
    return out[:5]


def export_bundle(
    plan_path: Path,
    out_dir: Path,
    transcript_path: Path | None = None,
    silence_cut: bool = True,
    sanitize_srt: bool = False,
) -> dict[str, Any]:
    """Generate UTF-8-BOM Qianchuan CSV, per-clip SRTs, and BlackLive render_plan.json."""
    raw_plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))
    segments = qa._load_segments_from_transcript(transcript_path) if transcript_path else None
    scored = qa.score_plan(raw_plan, transcript_segments=segments)
    clips: list[dict[str, Any]] = scored.get("clips") or []
    if not clips:
        raise ValueError("clips_plan.json 中没有可导出的切片")

    out_dir.mkdir(parents=True, exist_ok=True)
    srt_dir = out_dir / "srt"
    srt_dir.mkdir(parents=True, exist_ok=True)

    csv_path = out_dir / "千川批量投放计划与标题表.csv"
    render_plan_path = out_dir / "render_plan.json"

    csv_rows: list[list[str]] = []
    render_clips: list[dict[str, Any]] = []
    srt_files: list[str] = []
    total_risk_clips = 0

    for idx, clip in enumerate(clips, start=1):
        title = str(clip.get("title") or f"精选切片 #{idx}").strip()
        start = round(float(clip.get("start", 0.0)), 2)
        end = round(float(clip.get("end", start + 1.0)), 2)
        if end <= start + 1.0:
            end = round(start + 1.5, 2)
        duration_sec = round(float(clip.get("duration_sec") or (end - start)), 1)
        hook_text = str(clip.get("hook_text") or title).strip()
        badge_text = str(clip.get("badge_text") or "源头品质实拍").strip()
        cta_text = str(clip.get("cta_text") or "现货直发 · 7天无理由 · 运费险").strip()
        selling_angle = str(clip.get("selling_angle") or "核心卖点提炼").strip()
        dims = clip.get("score_dims") or {}
        risk_words = clip.get("risk_words") or []
        if risk_words:
            total_risk_clips += 1
            compliance = f"需整改({','.join(risk_words)})"
        else:
            compliance = "通过(0违禁词)"

        ad_titles = _ensure_five_ad_titles(clip)

        captions = clip.get("captions") or []
        if not captions:
            captions = [{"start_sec": 0.0, "end_sec": max(2.0, duration_sec), "text": hook_text}]
        norm_caps = [
            {
                "start_sec": round(max(0.0, float(c.get("start_sec", c.get("start", 0.0)))), 2),
                "end_sec": round(
                    max(
                        float(c.get("start_sec", c.get("start", 0.0))) + 0.1,
                        float(c.get("end_sec", c.get("end", 2.0))),
                    ),
                    2,
                ),
                "text": str(c.get("text") or "").strip(),
            }
            for c in captions
            if isinstance(c, dict) and str(c.get("text") or "").strip()
        ]

        safe_title = _safe_filename(title)
        srt_path = srt_dir / f"{idx:02d}_{safe_title}.srt"
        srt_path.write_text(_build_srt(norm_caps, sanitize=sanitize_srt), encoding="utf-8")
        srt_files.append(str(srt_path))

        csv_rows.append(
            [
                str(idx),
                title,
                f"{_format_clock(start)}-{_format_clock(end)} ({start:.1f}s-{end:.1f}s)",
                f"{duration_sec:.1f}",
                str(clip.get("score", 80)),
                str(dims.get("hook_3s", clip.get("hook_3s", ""))),
                str(dims.get("proof", clip.get("proof", ""))),
                str(dims.get("human_feel", clip.get("human_feel", ""))),
                str(dims.get("cta_clarity", clip.get("cta_clarity", ""))),
                str(clip.get("stage_hint") or ""),
                str(clip.get("bottleneck") or ""),
                compliance,
                hook_text,
                badge_text,
                cta_text,
                *ad_titles,
            ]
        )

        render_clips.append(
            {
                "title": title,
                "start": start,
                "end": end,
                "hook_text": hook_text,
                "badge_text": badge_text,
                "cta_text": cta_text,
                "selling_angle": selling_angle,
                "score": int(clip.get("score", 80)),
                "score_dims": {
                    "hook_3s": int(dims.get("hook_3s", clip.get("hook_3s", 7))),
                    "proof": int(dims.get("proof", clip.get("proof", 7))),
                    "human_feel": int(dims.get("human_feel", clip.get("human_feel", 8))),
                    "cta_clarity": int(dims.get("cta_clarity", clip.get("cta_clarity", 7))),
                },
                "bottleneck": str(clip.get("bottleneck") or ""),
                "ad_titles": ad_titles,
                "captions": norm_caps,
            }
        )

    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "序号",
                "标题",
                "区间",
                "时长(s)",
                "综合评分",
                "前3秒钩子(hook_3s)",
                "卖点实证(proof)",
                "真人讲解感(human_feel)",
                "转化引导(cta_clarity)",
                "投放阶段建议",
                "核心瓶颈",
                "违禁词检查",
                "Hook大字",
                "角标",
                "底部CTA",
                "千川标题1",
                "千川标题2",
                "千川标题3",
                "千川标题4",
                "千川标题5",
            ]
        )
        writer.writerows(csv_rows)

    render_payload = {
        "silence_cut": bool(silence_cut),
        "clips": render_clips,
    }
    render_plan_path.write_text(json.dumps(render_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "out_dir": str(out_dir),
        "csv_path": str(csv_path),
        "render_plan_path": str(render_plan_path),
        "srt_files": srt_files,
        "clip_count": len(render_clips),
        "clips_with_risk_words": total_risk_clips,
    }


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    # Allow optional leading `export` subcommand for convenience.
    if raw_argv and raw_argv[0] == "export":
        raw_argv = raw_argv[1:]

    parser = argparse.ArgumentParser(
        description="Export Qianchuan UTF-8-BOM CSV, Jianying per-clip .srt subtitles, and BlackLive render_plan.json."
    )
    parser.add_argument("--plan", type=Path, required=True, help="Input clips_plan.json")
    parser.add_argument("--transcript", type=Path, default=None, help="Optional transcript.json for auto-sliced SRT captions")
    parser.add_argument("--out-dir", type=Path, default=Path("blacklive_export"), help="Output directory (default: ./blacklive_export)")
    parser.add_argument("--no-silence-cut", action="store_true", help="Set silence_cut=false in render_plan.json")
    parser.add_argument("--sanitize-srt", action="store_true", help="Replace prohibited words inside exported .srt subtitles")

    args = parser.parse_args(raw_argv)
    if not args.plan.is_file():
        print(f"错误: 切片方案文件不存在: {args.plan}", file=sys.stderr)
        return 2
    if args.transcript is not None and not args.transcript.is_file():
        print(f"错误: 转写文件不存在: {args.transcript}", file=sys.stderr)
        return 2

    res = export_bundle(
        plan_path=args.plan,
        out_dir=args.out_dir,
        transcript_path=args.transcript,
        silence_cut=not args.no_silence_cut,
        sanitize_srt=args.sanitize_srt,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
