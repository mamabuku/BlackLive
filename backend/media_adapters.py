"""Cross-platform .env loader, H.264 encoder selector, and 3-in-1 ASR adapter for BlackLive."""

from __future__ import annotations

import importlib.util
import json
import logging
import os
import platform
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import httpx

logger = logging.getLogger("blacklive.adapters")

STUDIO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ASR_PROMPT = (
    "以下是简体中文电商直播带货实况，包含商品名称、规格参数、材质工艺、价格、优惠券、下单链接、现货直发等词汇。"
)


def load_env_file(env_path: Path | None = None) -> None:
    """Load key=value pairs from .env without overriding existing environment variables."""
    target = env_path or (STUDIO_ROOT / ".env")
    if not target.is_file():
        return
    try:
        for raw_line in target.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            if not key:
                continue
            value = value.strip()
            if len(value) >= 2 and (
                (value.startswith('"') and value.endswith('"'))
                or (value.startswith("'") and value.endswith("'"))
            ):
                value = value[1:-1]
            os.environ.setdefault(key, value)
    except Exception as exc:
        logger.warning("Failed to load .env file %s: %s", target, exc)


@lru_cache(maxsize=8)
def _ffmpeg_supports_encoder(encoder_name: str) -> bool:
    try:
        proc = subprocess.run(
            ["ffmpeg", "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return proc.returncode == 0 and encoder_name in (proc.stdout or "")
    except Exception:
        return False


def clear_encoder_cache() -> None:
    """Clear cached ffmpeg encoder capability probes (useful in tests)."""
    _ffmpeg_supports_encoder.cache_clear()


def select_video_encoder() -> str:
    """Select H.264 encoder based on BLACKLIVE_VIDEO_ENCODER or host OS capability."""
    override = os.environ.get("BLACKLIVE_VIDEO_ENCODER", "auto").strip()
    if override and override.lower() != "auto":
        return override
    if platform.system() == "Darwin" and _ffmpeg_supports_encoder("h264_videotoolbox"):
        return "h264_videotoolbox"
    return "libx264"


def build_h264_codec_args(encoder: str | None = None, bitrate: str = "4500k") -> list[str]:
    """Return ffmpeg H.264 video codec flags for the selected encoder."""
    chosen = encoder or select_video_encoder()
    if chosen == "h264_videotoolbox":
        return ["-c:v", "h264_videotoolbox", "-b:v", bitrate]
    return ["-c:v", chosen, "-preset", "veryfast", "-crf", "20", "-maxrate", bitrate, "-bufsize", "9000k"]


def run_ffmpeg_encode(build_cmd: Callable[[str], list[str]], encoder: str | None = None) -> str:
    """Run an ffmpeg encode command, falling back from h264_videotoolbox to libx264 on failure."""
    chosen = encoder or select_video_encoder()
    try:
        subprocess.run(build_cmd(chosen), check=True)
        return chosen
    except subprocess.CalledProcessError:
        if chosen != "h264_videotoolbox":
            raise
        logger.warning("h264_videotoolbox encode failed; falling back to libx264")
        subprocess.run(build_cmd("libx264"), check=True)
        return "libx264"


def find_mlx_whisper_bin() -> str | None:
    """Locate mlx_whisper executable from env override, local .venv, or PATH."""
    env_bin = os.environ.get("MLX_WHISPER_BIN", "").strip()
    if env_bin:
        p = Path(env_bin)
        if p.is_file():
            return str(p)
        which_env = shutil.which(env_bin)
        if which_env:
            return which_env

    venv_bin = STUDIO_ROOT / "backend" / ".venv" / "bin" / "mlx_whisper"
    if venv_bin.is_file():
        return str(venv_bin)

    return shutil.which("mlx_whisper")


def is_faster_whisper_available() -> bool:
    """Return True if faster_whisper Python package is importable."""
    return importlib.util.find_spec("faster_whisper") is not None


def _is_apple_silicon() -> bool:
    """Return True only on macOS Apple Silicon (arm64), never on Intel Macs."""
    return platform.system() == "Darwin" and platform.machine().lower() == "arm64"


def _is_openai_official_base_url(raw_url: str) -> bool:
    """Return True when OPENAI_BASE_URL is empty or explicitly targets api.openai.com."""
    cleaned = (raw_url or "").strip()
    if not cleaned:
        return True
    host = (urlparse(cleaned).hostname or "").lower()
    return host == "api.openai.com"


def _ensure_hf_mirror() -> None:
    """Default HuggingFace downloads to domestic mirror unless the user already configured HF_ENDPOINT."""
    os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")


def resolve_asr_provider() -> str:
    """Resolve ASR backend: openai | faster_whisper | mlx_whisper."""
    raw = os.environ.get("ASR_PROVIDER", "auto").strip().lower().replace("-", "_")
    if raw in {"openai", "faster_whisper", "mlx_whisper"}:
        return raw

    has_explicit_asr_cloud = bool(
        os.environ.get("ASR_API_KEY", "").strip() or os.environ.get("ASR_BASE_URL", "").strip()
    )
    has_openai_official_key = bool(os.environ.get("OPENAI_API_KEY", "").strip()) and _is_openai_official_base_url(
        os.environ.get("OPENAI_BASE_URL", "")
    )
    if has_explicit_asr_cloud or has_openai_official_key:
        return "openai"
    if _is_apple_silicon() and find_mlx_whisper_bin():
        return "mlx_whisper"
    if is_faster_whisper_available():
        return "faster_whisper"
    if _is_apple_silicon():
        return "mlx_whisper"
    return "faster_whisper"


def _parse_subtitle_timestamp(raw: str) -> float:
    """Parse SRT/VTT timestamp (HH:MM:SS,mmm | HH:MM:SS.mmm | MM:SS.mmm) into seconds."""
    cleaned = raw.strip().replace(",", ".")
    parts = cleaned.split(":")
    if len(parts) == 3:
        h, m, s = parts
        return int(h) * 3600.0 + int(m) * 60.0 + float(s)
    if len(parts) == 2:
        m, s = parts
        return int(m) * 60.0 + float(s)
    raise ValueError(f"Invalid subtitle timestamp: {raw}")


_SUBTITLE_TIME_RE = re.compile(
    r"^\s*((?:\d{1,2}:)?\d{1,2}:\d{2}[.,]\d{1,3})\s*-->\s*((?:\d{1,2}:)?\d{1,2}:\d{2}[.,]\d{1,3})"
)
_SUBTITLE_TAG_RE = re.compile(r"<[^>]+>|\{\\[^}]+\}")


def parse_subtitle_file(path: Path) -> dict[str, Any]:
    """Parse .srt, .vtt, or .json subtitle/transcript file into unified {text, language, segments}."""
    target = Path(path)
    if not target.is_file():
        raise FileNotFoundError(f"Subtitle file not found: {target}")

    ext = target.suffix.lower()
    raw_content = target.read_text(encoding="utf-8-sig")

    if ext == ".json":
        parsed = json.loads(raw_content)
        if isinstance(parsed, list):
            return _normalize_transcript({"segments": parsed, "language": "zh"}, language="zh")
        if isinstance(parsed, dict):
            lang = str(parsed.get("language") or "zh")
            return _normalize_transcript(parsed, language=lang)
        raise ValueError("JSON subtitle file must be an object or array of segments")

    if ext not in {".srt", ".vtt"}:
        raise ValueError(f"Unsupported subtitle format: {ext}")

    lines = raw_content.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    segments: list[dict[str, Any]] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i].strip()
        if not line or line.upper().startswith(("WEBVTT", "NOTE", "STYLE", "REGION", "KIND:", "LANGUAGE:")):
            i += 1
            continue
        m = _SUBTITLE_TIME_RE.match(line)
        if not m:
            i += 1
            continue
        start_sec = _parse_subtitle_timestamp(m.group(1))
        end_sec = _parse_subtitle_timestamp(m.group(2))
        i += 1
        text_lines: list[str] = []
        while i < n and lines[i].strip():
            cleaned_line = _SUBTITLE_TAG_RE.sub("", lines[i]).strip()
            if cleaned_line:
                text_lines.append(cleaned_line)
            i += 1
        cue_text = " ".join(text_lines).strip()
        if cue_text:
            segments.append({"start": start_sec, "end": max(start_sec + 0.1, end_sec), "text": cue_text})

    return _normalize_transcript({"segments": segments, "language": "zh"}, language="zh")


def get_runtime_health() -> dict[str, Any]:
    """Inspect real local runtime capabilities (LLM, ASR, FFmpeg, Remotion) for /api/health."""
    load_env_file()

    # Resolve LLM config via magpie module to stay 100% consistent
    llm_configured = False
    llm_provider = "none"
    try:
        import magpie as llm_mod

        llm_configured = llm_mod.is_llm_configured()
        if llm_configured:
            cfg = llm_mod.resolve_llm_config()
            raw_provider = str(cfg.get("provider") or "openai")
            if raw_provider == "magpie":
                llm_provider = "magpie"
            else:
                host = (urlparse(str(cfg.get("url") or "")).hostname or "").lower()
                if "deepseek" in host:
                    llm_provider = "deepseek"
                elif "siliconflow" in host:
                    llm_provider = "siliconflow"
                elif "openrouter" in host:
                    llm_provider = "openrouter"
                elif host in {"127.0.0.1", "localhost", "::1"}:
                    llm_provider = "local"
                else:
                    llm_provider = "openai"
    except Exception:
        llm_configured = False
        llm_provider = "none"

    asr_provider = resolve_asr_provider()
    if asr_provider == "openai":
        asr_ready = bool((os.environ.get("ASR_API_KEY") or os.environ.get("OPENAI_API_KEY") or "").strip())
        asr_hint = (
            "已就绪（云端 Whisper API）"
            if asr_ready
            else "未配置 ASR_API_KEY / OPENAI_API_KEY，请在 .env 配置或改用本地 Whisper / 导入字幕"
        )
    elif asr_provider == "mlx_whisper":
        asr_ready = find_mlx_whisper_bin() is not None
        asr_hint = (
            "已就绪（Apple Silicon 本地 MLX Whisper，免费离线）"
            if asr_ready
            else "未安装 mlx-whisper，可运行 python scripts/setup.py --install-asr --china-mirror，或直接导入 .srt/.vtt 字幕"
        )
    else:
        asr_ready = is_faster_whisper_available()
        asr_hint = (
            "已就绪（本地 Faster-Whisper，免费离线）"
            if asr_ready
            else "未安装 faster-whisper，可运行 python scripts/setup.py --install-asr --china-mirror，或直接导入 .srt/.vtt 字幕"
        )

    ffmpeg_ok = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
    has_npx = shutil.which("npx") is not None or (os.name == "nt" and shutil.which("npx.cmd") is not None)
    remotion_ready = (STUDIO_ROOT / "remotion" / "node_modules").is_dir() and has_npx

    return {
        "llm_configured": llm_configured,
        "llm_provider": llm_provider,
        "asr_provider": asr_provider,
        "asr_ready": asr_ready,
        "asr_hint": asr_hint,
        "ffmpeg_ok": ffmpeg_ok,
        "remotion_ready": remotion_ready,
    }


def _normalize_asr_url(raw: str) -> str:
    base = (raw or "https://api.openai.com/v1").strip().rstrip("/")
    if base.endswith("/audio/transcriptions"):
        return base
    if base.endswith("/chat/completions"):
        base = base[: -len("/chat/completions")]
    return f"{base}/audio/transcriptions"


def _probe_audio_duration(path: Path) -> float:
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
                str(path),
            ],
            text=True,
            timeout=10,
        ).strip()
        return max(1.0, float(out))
    except Exception:
        return 30.0


def _normalize_transcript(raw: dict[str, Any], language: str, fallback_dur: float = 30.0) -> dict[str, Any]:
    text = str(raw.get("text") or "").strip()
    raw_segs = raw.get("segments") or []
    segments: list[dict[str, Any]] = []
    for idx, seg in enumerate(raw_segs):
        if isinstance(seg, dict):
            s_txt = str(seg.get("text") or "").strip()
            st = float(seg.get("start") or 0.0)
            ed = float(seg.get("end") or st)
        else:
            s_txt = str(getattr(seg, "text", "") or "").strip()
            st = float(getattr(seg, "start", 0.0) or 0.0)
            ed = float(getattr(seg, "end", st) or st)
        if not s_txt:
            continue
        segments.append(
            {
                "id": len(segments),
                "start": round(max(0.0, st), 2),
                "end": round(max(st + 0.1, ed), 2),
                "text": s_txt,
            }
        )

    if not segments and text:
        segments.append({"id": 0, "start": 0.0, "end": round(fallback_dur, 2), "text": text})
    if not text and segments:
        text = " ".join(s["text"] for s in segments)

    return {
        "text": text,
        "language": str(raw.get("language") or language),
        "segments": segments,
    }


def _extract_audio(video_path: Path, work_dir: Path, prefer_mp3: bool = False) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    if prefer_mp3:
        mp3_path = work_dir / "audio_16k.mp3"
        proc = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(video_path),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "32k",
                str(mp3_path),
                "-loglevel",
                "error",
            ],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0 and mp3_path.exists() and mp3_path.stat().st_size > 0:
            return mp3_path

    wav_path = work_dir / "audio_16k.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            str(wav_path),
            "-loglevel",
            "error",
        ],
        check=True,
    )
    return wav_path


OPENAI_MAX_AUDIO_BYTES = 23 * 1024 * 1024
OPENAI_CHUNK_SEC = 1200


def _split_audio_chunks(audio_path: Path, work_dir: Path, segment_sec: int = OPENAI_CHUNK_SEC) -> list[Path]:
    """Split oversized audio files into sequential chunks under OpenAI's 25MB upload cap."""
    if audio_path.stat().st_size <= OPENAI_MAX_AUDIO_BYTES:
        return [audio_path]
    pattern = str(work_dir / f"_asr_chunk_%03d{audio_path.suffix}")
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(audio_path),
            "-f",
            "segment",
            "-segment_time",
            str(max(60, segment_sec)),
            "-c",
            "copy",
            pattern,
            "-loglevel",
            "error",
        ],
        check=True,
    )
    chunks = sorted(work_dir.glob(f"_asr_chunk_*{audio_path.suffix}"))
    return chunks or [audio_path]


def _merge_chunk_transcripts(
    chunk_results: list[tuple[dict[str, Any], float]], language: str
) -> dict[str, Any]:
    """Merge normalized chunk transcripts while offsetting segment timestamps by cumulative duration."""
    merged_segments: list[dict[str, Any]] = []
    texts: list[str] = []
    offset = 0.0
    detected_lang = language
    for raw_chunk, chunk_dur in chunk_results:
        norm = _normalize_transcript(raw_chunk, language=language, fallback_dur=chunk_dur)
        if norm.get("language"):
            detected_lang = str(norm["language"])
        if norm.get("text"):
            texts.append(str(norm["text"]))
        for seg in norm.get("segments") or []:
            merged_segments.append(
                {
                    "id": len(merged_segments),
                    "start": round(float(seg["start"]) + offset, 2),
                    "end": round(float(seg["end"]) + offset, 2),
                    "text": seg["text"],
                }
            )
        offset += max(0.0, float(chunk_dur))
    return {
        "text": " ".join(texts).strip(),
        "language": detected_lang,
        "segments": merged_segments,
    }


def _transcribe_openai(video_path: Path, work_dir: Path, language: str, prompt: str) -> dict[str, Any]:
    api_key = (os.environ.get("ASR_API_KEY") or os.environ.get("OPENAI_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError("ASR_PROVIDER=openai requires ASR_API_KEY or OPENAI_API_KEY")
    if os.environ.get("ASR_BASE_URL", "").strip():
        base_url = os.environ["ASR_BASE_URL"].strip()
    elif os.environ.get("ASR_API_KEY", "").strip():
        base_url = "https://api.openai.com/v1"
    else:
        base_url = os.environ.get("OPENAI_BASE_URL", "").strip() or "https://api.openai.com/v1"
    url = _normalize_asr_url(base_url)
    model = os.environ.get("ASR_MODEL", "").strip() or "whisper-1"

    audio_path = _extract_audio(video_path, work_dir, prefer_mp3=True)
    mime = "audio/mpeg" if audio_path.suffix == ".mp3" else "audio/wav"
    chunks = _split_audio_chunks(audio_path, work_dir)
    try:
        chunk_results: list[tuple[dict[str, Any], float]] = []
        with httpx.Client(timeout=300.0) as client:
            for chunk in chunks:
                chunk_dur = _probe_audio_duration(chunk)
                with open(chunk, "rb") as af:
                    resp = client.post(
                        url,
                        headers={"Authorization": f"Bearer {api_key}"},
                        data=[
                            ("model", model),
                            ("language", language),
                            ("prompt", prompt),
                            ("response_format", "verbose_json"),
                            ("timestamp_granularities[]", "segment"),
                        ],
                        files={"file": (chunk.name, af, mime)},
                    )
                    resp.raise_for_status()
                    chunk_results.append((resp.json(), chunk_dur))
        if len(chunk_results) == 1:
            return _normalize_transcript(chunk_results[0][0], language=language, fallback_dur=chunk_results[0][1])
        return _merge_chunk_transcripts(chunk_results, language=language)
    finally:
        for chunk in chunks:
            if chunk != audio_path:
                chunk.unlink(missing_ok=True)
        audio_path.unlink(missing_ok=True)


def _transcribe_faster_whisper(video_path: Path, work_dir: Path, language: str, prompt: str) -> dict[str, Any]:
    _ensure_hf_mirror()
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "faster-whisper is not installed. Run `python scripts/setup.py --install-asr --china-mirror` or set ASR_PROVIDER=openai with ASR_API_KEY."
        ) from exc

    model_name = os.environ.get("ASR_MODEL", "").strip() or "small"
    device = os.environ.get("FASTER_WHISPER_DEVICE", "").strip() or "auto"
    compute_type = os.environ.get("FASTER_WHISPER_COMPUTE_TYPE", "").strip() or "int8"

    wav_path = _extract_audio(video_path, work_dir, prefer_mp3=False)
    try:
        model = WhisperModel(model_name, device=device, compute_type=compute_type)
        segs_iter, info = model.transcribe(
            str(wav_path),
            language=language,
            initial_prompt=prompt,
            vad_filter=True,
        )
        raw_segs = list(segs_iter)
        detected_lang = str(getattr(info, "language", "") or language)
        return _normalize_transcript({"segments": raw_segs, "language": detected_lang}, language=language)
    finally:
        wav_path.unlink(missing_ok=True)


def _transcribe_mlx_whisper(video_path: Path, work_dir: Path, language: str, prompt: str) -> dict[str, Any]:
    _ensure_hf_mirror()
    whisper_bin = find_mlx_whisper_bin()
    if not whisper_bin:
        raise RuntimeError(
            "mlx_whisper is not installed. Run `python scripts/setup.py --install-asr --china-mirror` (macOS Apple Silicon) or set ASR_PROVIDER=openai."
        )

    model_name = os.environ.get("ASR_MODEL", "").strip() or "mlx-community/whisper-large-v3-turbo"
    wav_path = _extract_audio(video_path, work_dir, prefer_mp3=False)
    json_path = work_dir / f"{wav_path.stem}.json"
    try:
        subprocess.run(
            [
                whisper_bin,
                str(wav_path),
                "--model",
                model_name,
                "--language",
                language,
                "--initial-prompt",
                prompt,
                "--output-dir",
                str(work_dir),
                "--output-format",
                "json",
            ],
            check=True,
        )
        raw = json.loads(json_path.read_text(encoding="utf-8"))
        return _normalize_transcript(raw, language=language)
    finally:
        wav_path.unlink(missing_ok=True)
        json_path.unlink(missing_ok=True)


def transcribe_audio(video_path: Path, work_dir: Path) -> dict[str, Any]:
    """Transcribe video/audio via the configured cross-platform ASR provider and persist transcript.json."""
    load_env_file()
    provider = resolve_asr_provider()
    language = os.environ.get("ASR_LANGUAGE", "").strip() or "zh"
    prompt = os.environ.get("ASR_INITIAL_PROMPT", "").strip() or DEFAULT_ASR_PROMPT
    logger.info("Running ASR transcription with provider=%s", provider)

    if provider == "openai":
        transcript = _transcribe_openai(video_path, work_dir, language=language, prompt=prompt)
    elif provider == "faster_whisper":
        transcript = _transcribe_faster_whisper(video_path, work_dir, language=language, prompt=prompt)
    elif provider == "mlx_whisper":
        transcript = _transcribe_mlx_whisper(video_path, work_dir, language=language, prompt=prompt)
    else:
        raise ValueError(f"Unsupported ASR provider: {provider}")

    work_dir.mkdir(parents=True, exist_ok=True)
    (work_dir / "transcript.json").write_text(
        json.dumps(transcript, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return transcript
