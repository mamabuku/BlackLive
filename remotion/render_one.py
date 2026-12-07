"""Reusable CLI to prep silence-cut clip, build props, render via Remotion, and extract poster."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from text_polish import semantic_split, tokenize_highlights

REMOTION_DIR = Path(__file__).resolve().parent
STUDIO_DIR = REMOTION_DIR.parent
BACKEND_DIR = STUDIO_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

try:
    from media_adapters import build_h264_codec_args, run_ffmpeg_encode
except Exception:
    def build_h264_codec_args(encoder: str | None = None, bitrate: str = "4500k") -> list[str]:
        return ["-c:v", encoder or "libx264", "-preset", "veryfast", "-crf", "20", "-maxrate", bitrate, "-bufsize", "9000k"]

    def run_ffmpeg_encode(build_cmd, encoder: str | None = None) -> str:
        chosen = encoder or "libx264"
        subprocess.run(build_cmd(chosen), check=True)
        return chosen

REMOTION_PUBLIC = REMOTION_DIR / "public"
NPX_BIN = shutil.which("npx") or ("npx.cmd" if os.name == "nt" else "npx")
SAMPLE_DIR = Path(os.environ.get("BLACKLIVE_SAMPLE_DIR") or (STUDIO_DIR / "media" / "samples"))
DEFAULT_SOURCE = Path(
    os.environ.get("BLACKLIVE_DEFAULT_SOURCE")
    or (STUDIO_DIR / "media" / "sessions" / "s_1122" / "source_clean.mp4")
)
DEFAULT_TRANSCRIPT = Path(os.environ.get("BLACKLIVE_DEFAULT_TRANSCRIPT") or (SAMPLE_DIR / "transcript.json"))
DEFAULT_CLIPS_PLAN = Path(os.environ.get("BLACKLIVE_DEFAULT_CLIPS_PLAN") or (SAMPLE_DIR / "clips_plan.json"))
DEFAULT_OUT_DIR = STUDIO_DIR / "media" / "clips"


def detect_silences(video_path: Path, noise_db: str = "-32dB", min_dur: float = 0.45) -> list[tuple[float, float]]:
    cmd = [
        "ffmpeg",
        "-i",
        str(video_path),
        "-af",
        f"silencedetect=noise={noise_db}:d={min_dur}",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    silences: list[tuple[float, float]] = []
    cur_start: float | None = None
    for line in proc.stderr.splitlines():
        m_s = re.search(r"silence_start:\s*([0-9.]+)", line)
        if m_s:
            cur_start = float(m_s.group(1))
        m_e = re.search(r"silence_end:\s*([0-9.]+)", line)
        if m_e and cur_start is not None:
            silences.append((cur_start, float(m_e.group(1))))
            cur_start = None
    return silences


def build_kept_intervals(
    total_dur: float, silences: list[tuple[float, float]], pad: float = 0.12
) -> list[tuple[float, float]]:
    if not silences:
        return [(0.0, total_dur)]
    kept: list[tuple[float, float]] = []
    cur = 0.0
    for s_start, s_end in silences:
        k_end = min(total_dur, s_start + pad)
        if k_end - cur > 0.2:
            kept.append((cur, k_end))
        cur = max(cur, s_end - pad)
    if total_dur - cur > 0.2:
        kept.append((cur, total_dur))
    return kept or [(0.0, total_dur)]


def remap_time(t: float, kept: list[tuple[float, float]]) -> float:
    acc = 0.0
    for ks, ke in kept:
        if t <= ks:
            return acc
        if t <= ke:
            return acc + (t - ks)
        acc += ke - ks
    return acc


def probe_duration(video_path: Path) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(video_path),
    ]
    out = subprocess.check_output(cmd, text=True).strip()
    return float(out)


def _concat_kept_intervals(raw_crop: Path, kept: list[tuple[float, float]], base_mp4: Path) -> None:
    """Concatenate silence-trimmed intervals into base_mp4; copy directly if only 1 interval."""
    if len(kept) > 1:
        fc_parts = []
        concat_inputs = []
        for idx, (ks, ke) in enumerate(kept):
            fc_parts.append(f"[0:v]trim=start={ks:.3f}:end={ke:.3f},setpts=PTS-STARTPTS[v{idx}]")
            fc_parts.append(f"[0:a]atrim=start={ks:.3f}:end={ke:.3f},asetpts=PTS-STARTPTS[a{idx}]")
            concat_inputs.append(f"[v{idx}][a{idx}]")
        fc_parts.append(f"{''.join(concat_inputs)}concat=n={len(kept)}:v=1:a=1[vout][aout]")
        run_ffmpeg_encode(
            lambda enc: [
                "ffmpeg",
                "-y",
                "-i",
                str(raw_crop),
                "-filter_complex",
                ";".join(fc_parts),
                "-map",
                "[vout]",
                "-map",
                "[aout]",
                "-r",
                "30",
                *build_h264_codec_args(enc, bitrate="4500k"),
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                str(base_mp4),
                "-loglevel",
                "error",
            ]
        )
    else:
        shutil.copy2(raw_crop, base_mp4)


def prep_clip(
    clip_id: int,
    source_video: Path,
    transcript_path: Path,
    clips_plan_path: Path,
    out_props_path: Path,
    uid_prefix: str | None = None,
    silence_cut: bool = True,
) -> Path:
    REMOTION_PUBLIC.mkdir(parents=True, exist_ok=True)
    clips = json.loads(clips_plan_path.read_text(encoding="utf-8"))
    clip = next((c for c in clips if int(c["id"]) == clip_id), None)
    if clip is None:
        raise ValueError(f"Clip id {clip_id} not found in {clips_plan_path}")
    transcript = json.loads(transcript_path.read_text(encoding="utf-8"))
    segments = transcript.get("segments", [])

    start = float(clip["start"])
    end = float(clip["end"])
    raw_dur = end - start

    base_mp4 = REMOTION_PUBLIC / (f"{uid_prefix}_base.mp4" if uid_prefix else f"clip_{clip_id:02d}_base.mp4")
    with tempfile.TemporaryDirectory() as tmpdir:
        raw_crop = Path(tmpdir) / f"raw_{clip_id:02d}.mp4"
        run_ffmpeg_encode(
            lambda enc: [
                "ffmpeg",
                "-y",
                "-ss",
                str(start),
                "-to",
                str(end),
                "-i",
                str(source_video),
                "-vf",
                "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
                "-r",
                "30",
                *build_h264_codec_args(enc, bitrate="4500k"),
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                str(raw_crop),
                "-loglevel",
                "error",
            ]
        )

        if silence_cut:
            silences = detect_silences(raw_crop)
            kept = build_kept_intervals(raw_dur, silences, pad=0.12)
            print(f"[prep clip {clip_id:02d}] {len(silences)} silences -> {len(kept)} kept intervals")
        else:
            kept = [(0.0, raw_dur)]
            print(f"[prep clip {clip_id:02d}] silence_cut disabled -> 1 full interval")

        _concat_kept_intervals(raw_crop, kept, base_mp4)

    final_dur = probe_duration(base_mp4)
    fps = 30
    duration_in_frames = max(1, int(round(final_dur * fps)))

    captions = []
    for seg in segments:
        s = float(seg.get("start", 0.0))
        e = float(seg.get("end", 0.0))
        if e <= start or s >= end:
            continue
        rel_s = max(0.0, s - start)
        rel_e = min(raw_dur, e - start)
        if rel_e - rel_s < 0.25:
            continue
        for ps, pe, phrase in semantic_split(seg.get("text", ""), rel_s, rel_e, max_chars=12):
            ns = remap_time(ps, kept)
            ne = remap_time(pe, kept)
            if ne - ns < 0.15:
                continue
            tokens_raw = tokenize_highlights(phrase)
            total_chars = max(1, sum(len(t) for t, _ in tokens_raw))
            cur_t = ns
            tokens = []
            for tok_text, is_hl in tokens_raw:
                tok_dur = (ne - ns) * (len(tok_text) / total_chars)
                tokens.append(
                    {
                        "text": tok_text,
                        "highlight": is_hl,
                        "startFrame": int(round(cur_t * fps)),
                        "endFrame": max(int(round(cur_t * fps)) + 1, int(round((cur_t + tok_dur) * fps))),
                    }
                )
                cur_t += tok_dur
            captions.append(
                {
                    "text": phrase,
                    "startFrame": int(round(ns * fps)),
                    "endFrame": max(int(round(ns * fps)) + 2, int(round(ne * fps))),
                    "tokens": tokens,
                }
            )

    props = {
        "videoFile": base_mp4.name,
        "sourceVideoPath": str(source_video),
        "startSec": start,
        "endSec": end,
        "keptIntervals": [[round(ks, 3), round(ke, 3)] for ks, ke in kept],
        "fps": fps,
        "durationInFrames": duration_in_frames,
        "hookText": clip.get("hook_text", ""),
        "badgeText": clip.get("badge_text", ""),
        "ctaText": clip.get("cta_text") or "现货直发 · 7天无理由 · 运费险",
        "captions": captions,
    }
    out_props_path.parent.mkdir(parents=True, exist_ok=True)
    out_props_path.write_text(json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8")
    if uid_prefix is None:
        (REMOTION_PUBLIC / f"clip_{clip_id:02d}_props.json").write_text(
            json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return out_props_path


def _parse_kept_intervals(raw: object) -> list[tuple[float, float]]:
    if not isinstance(raw, list):
        return []
    parsed: list[tuple[float, float]] = []
    for item in raw:
        if isinstance(item, (list, tuple)) and len(item) == 2:
            try:
                ks, ke = float(item[0]), float(item[1])
                if ke > ks:
                    parsed.append((ks, ke))
            except (TypeError, ValueError):
                continue
    return parsed


def ensure_base_video(props_path: Path, out_mp4: Path) -> None:
    """Reconstruct remotion/public/<videoFile> (replaying keptIntervals silence-cuts) if missing."""
    if not props_path.exists():
        return
    props = json.loads(props_path.read_text(encoding="utf-8"))
    video_file = str(props.get("videoFile") or "").strip()
    if not video_file:
        return
    base_mp4 = REMOTION_PUBLIC / video_file
    if base_mp4.exists() and base_mp4.stat().st_size > 1024:
        return
    REMOTION_PUBLIC.mkdir(parents=True, exist_ok=True)
    src_str = str(props.get("sourceVideoPath") or "").strip()
    src_path = Path(src_str) if src_str else None
    start_sec = float(props.get("startSec") or 0.0)
    end_sec = float(props.get("endSec") or 0.0)
    kept = _parse_kept_intervals(props.get("keptIntervals"))
    if src_path and src_path.exists() and end_sec > start_sec + 1.0:
        if len(kept) > 1:
            with tempfile.TemporaryDirectory() as tmpdir:
                raw_crop = Path(tmpdir) / "rebuild_raw.mp4"
                run_ffmpeg_encode(
                    lambda enc: [
                        "ffmpeg", "-y", "-ss", str(start_sec), "-to", str(end_sec), "-i", str(src_path),
                        "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
                        "-r", "30", *build_h264_codec_args(enc, bitrate="4500k"), "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "128k", str(raw_crop), "-loglevel", "error",
                    ]
                )
                _concat_kept_intervals(raw_crop, kept, base_mp4)
        else:
            run_ffmpeg_encode(
                lambda enc: [
                    "ffmpeg", "-y", "-ss", str(start_sec), "-to", str(end_sec), "-i", str(src_path),
                    "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
                    "-r", "30", *build_h264_codec_args(enc, bitrate="4500k"), "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "128k", str(base_mp4), "-loglevel", "error",
                ]
            )
    elif out_mp4.exists() and out_mp4.stat().st_size > 1024:
        shutil.copy2(out_mp4, base_mp4)


def _get_or_build_remotion_bundle() -> str:
    """Reuse cached Remotion Webpack bundle when remotion/src is unchanged to skip cold bundling."""
    bundle_dir = REMOTION_DIR / ".bundle_cache"
    bundle_index = bundle_dir / "index.html"
    src_dir = REMOTION_DIR / "src"
    latest_src_mtime = max(
        (p.stat().st_mtime for p in src_dir.rglob("*") if p.is_file()),
        default=0.0,
    )
    if bundle_index.is_file() and bundle_index.stat().st_mtime >= latest_src_mtime:
        return str(bundle_dir)
    proc = subprocess.run(
        [NPX_BIN, "remotion", "bundle", "src/index.ts", "--out-dir", str(bundle_dir)],
        cwd=str(REMOTION_DIR),
        capture_output=True,
        text=True,
    )
    if proc.returncode == 0 and bundle_index.is_file():
        return str(bundle_dir)
    return "src/index.ts"


def render_with_remotion(props_path: Path, out_mp4: Path) -> None:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    ensure_base_video(props_path, out_mp4)
    serve_target = _get_or_build_remotion_bundle()
    subprocess.run(
        [
            NPX_BIN,
            "remotion",
            "render",
            serve_target,
            "DouyinClip",
            str(out_mp4),
            f"--props={props_path}",
            "--codec=h264",
            "--crf=18",
        ],
        cwd=str(REMOTION_DIR),
        check=True,
    )
    poster_jpg = out_mp4.with_suffix(".jpg")
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-ss",
            "1.2",
            "-i",
            str(out_mp4),
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(poster_jpg),
            "-loglevel",
            "error",
        ],
        check=True,
    )
    print(f"[render] Done: {out_mp4} + {poster_jpg}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Render BlackLive clip via Remotion")
    parser.add_argument("--clip-id", type=int, default=1)
    parser.add_argument("--all", action="store_true", help="Render all 5 preset clips")
    parser.add_argument("--props", type=Path, default=None, help="Existing props JSON (skip prep)")
    parser.add_argument("--out", type=Path, default=None, help="Output MP4 path")
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--transcript", type=Path, default=DEFAULT_TRANSCRIPT)
    parser.add_argument("--plan", type=Path, default=DEFAULT_CLIPS_PLAN)
    args = parser.parse_args()

    if args.all:
        for cid in range(1, 6):
            out_mp4 = DEFAULT_OUT_DIR / f"clip_{cid:02d}.mp4"
            props_path = DEFAULT_OUT_DIR / f"clip_{cid:02d}.props.json"
            prep_clip(cid, args.source, args.transcript, args.plan, props_path)
            render_with_remotion(props_path, out_mp4)
        return

    out_mp4 = args.out or (DEFAULT_OUT_DIR / f"clip_{args.clip_id:02d}.mp4")
    if args.props:
        render_with_remotion(args.props, out_mp4)
    else:
        props_path = DEFAULT_OUT_DIR / f"clip_{args.clip_id:02d}.props.json"
        prep_clip(args.clip_id, args.source, args.transcript, args.plan, props_path)
        render_with_remotion(props_path, out_mp4)


if __name__ == "__main__":
    main()
