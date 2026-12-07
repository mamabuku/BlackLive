"""Unit tests for BlackLive BYOK LLM config, cross-platform adapters, security regressions, and clean seed."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT_DIR / "backend"))

import db as db_mod  # noqa: E402
import magpie as llm_mod  # noqa: E402
import main as main_mod  # noqa: E402
import media_adapters as adapters  # noqa: E402
import seed as seed_mod  # noqa: E402
import vision as vision_mod  # noqa: E402
from main import app  # noqa: E402


@pytest.fixture(autouse=True)
def _isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    test_db = tmp_path / "test_oss.db"
    test_media = tmp_path / "media"
    test_clips = test_media / "clips"
    test_anchors = test_media / "anchors"
    test_clips.mkdir(parents=True, exist_ok=True)
    test_anchors.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(db_mod, "DB_PATH", test_db)
    monkeypatch.setattr(seed_mod, "MEDIA_DIR", test_media)
    monkeypatch.setattr(seed_mod, "CLIPS_DIR", test_clips)
    monkeypatch.setattr(seed_mod, "ANCHORS_DIR", test_anchors)
    monkeypatch.setattr(seed_mod, "SOURCE_ANCHOR_DIR", tmp_path / "missing_anchors")
    monkeypatch.setattr(seed_mod, "DEFAULT_CLIPS_PLAN", tmp_path / "missing_plan.json")
    monkeypatch.setattr(seed_mod, "DEFAULT_TRANSCRIPT_PATH", tmp_path / "missing_transcript.json")
    vision_mod.invalidate_lexicon_cache()

    for var in (
        "OPENAI_BASE_URL",
        "OPENAI_API_KEY",
        "OPENAI_MODEL",
        "OPENAI_FALLBACK_MODELS",
        "MAGPIE_BASE_URL",
        "MAGPIE_TOKEN",
        "MAGPIE_MODEL",
        "MAGPIE_FALLBACK_MODELS",
        "ASR_PROVIDER",
        "ASR_API_KEY",
        "ASR_BASE_URL",
        "ASR_MODEL",
        "BLACKLIVE_VIDEO_ENCODER",
    ):
        monkeypatch.delenv(var, raising=False)

    _orig_load_env = adapters.load_env_file
    monkeypatch.setattr(
        adapters,
        "load_env_file",
        lambda env_path=None: _orig_load_env(env_path) if env_path is not None else None,
    )
    monkeypatch.setattr(llm_mod, "load_env_file", lambda env_path=None: None)

    db_mod.init_db()
    seed_mod.run_seed()


def test_load_env_file_parses_quotes_and_preserves_existing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env_p = tmp_path / ".env"
    env_p.write_text(
        '# comment\nOPENAI_API_KEY="sk-test-quoted"\nOPENAI_MODEL=\'deepseek-chat\'\nEXISTING_KEY=from_file\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("EXISTING_KEY", "already_set")
    adapters.load_env_file(env_p)
    import os

    assert os.environ["OPENAI_API_KEY"] == "sk-test-quoted"
    assert os.environ["OPENAI_MODEL"] == "deepseek-chat"
    assert os.environ["EXISTING_KEY"] == "already_set"


def test_resolve_llm_config_byok_and_magpie_compat(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. Standard OpenAI BYOK
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.deepseek.com/v1/")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-123")
    monkeypatch.setenv("OPENAI_MODEL", "deepseek-chat")
    monkeypatch.setenv("OPENAI_FALLBACK_MODELS", "deepseek-reasoner, deepseek-chat")
    cfg = llm_mod.resolve_llm_config()
    assert cfg["provider"] == "openai"
    assert cfg["url"] == "https://api.deepseek.com/v1/chat/completions"
    assert cfg["api_key"] == "test-key-123"
    assert cfg["models"] == ["deepseek-chat", "deepseek-reasoner"]

    # 2. Backward compatibility with MAGPIE_* when OPENAI_* is absent
    monkeypatch.delenv("OPENAI_BASE_URL")
    monkeypatch.delenv("OPENAI_API_KEY")
    monkeypatch.delenv("OPENAI_MODEL")
    monkeypatch.delenv("OPENAI_FALLBACK_MODELS")
    monkeypatch.setenv("MAGPIE_BASE_URL", "http://127.0.0.1:3425/v1")
    monkeypatch.setenv("MAGPIE_TOKEN", "magpie-local")
    monkeypatch.setenv("MAGPIE_MODEL", "group/deep-v4.1f")
    cfg_m = llm_mod.resolve_llm_config()
    assert cfg_m["provider"] == "magpie"
    assert cfg_m["url"] == "http://127.0.0.1:3425/v1/chat/completions"
    assert cfg_m["api_key"] == "magpie-local"
    assert cfg_m["models"] == ["group/deep-v4.1f"]


def test_llm_no_key_returns_neutral_fallback() -> None:
    titles = asyncio.run(llm_mod.generate_ad_titles("保温杯实测", "316L内胆锁温", "12小时保温实测", count=5))
    assert len(titles) == 5
    joined = " ".join(titles)
    assert "女装" not in joined
    assert "羊绒" not in joined
    assert "微胖" not in joined


def test_cross_platform_video_encoder_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    adapters.clear_encoder_cache()

    with patch.object(adapters.platform, "system", return_value="Darwin"), patch.object(
        adapters, "_ffmpeg_supports_encoder", return_value=True
    ):
        assert adapters.select_video_encoder() == "h264_videotoolbox"
        args = adapters.build_h264_codec_args(bitrate="4500k")
        assert args[:2] == ["-c:v", "h264_videotoolbox"]

    for os_name in ("Linux", "Windows"):
        with patch.object(adapters.platform, "system", return_value=os_name):
            assert adapters.select_video_encoder() == "libx264"
            args = adapters.build_h264_codec_args(bitrate="4500k")
            assert "-c:v" in args and "libx264" in args

    monkeypatch.setenv("BLACKLIVE_VIDEO_ENCODER", "libx264")
    assert adapters.select_video_encoder() == "libx264"
    monkeypatch.delenv("BLACKLIVE_VIDEO_ENCODER")

    # Runtime fallback from h264_videotoolbox -> libx264
    calls: list[str] = []

    def _fake_run(cmd, check=True):
        enc = cmd[cmd.index("-c:v") + 1]
        calls.append(enc)
        if enc == "h264_videotoolbox":
            raise subprocess.CalledProcessError(1, cmd)
        return SimpleNamespace(returncode=0)

    with patch.object(adapters, "select_video_encoder", return_value="h264_videotoolbox"), patch.object(
        adapters.subprocess, "run", side_effect=_fake_run
    ):
        used = adapters.run_ffmpeg_encode(lambda enc: ["ffmpeg", "-c:v", enc, "out.mp4"])
        assert used == "libx264"
        assert calls == ["h264_videotoolbox", "libx264"]


def test_resolve_asr_provider_and_mocked_transcribe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASR_PROVIDER", "faster-whisper")
    assert adapters.resolve_asr_provider() == "faster_whisper"

    monkeypatch.setenv("ASR_PROVIDER", "auto")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-asr-test")
    assert adapters.resolve_asr_provider() == "openai"

    monkeypatch.delenv("OPENAI_API_KEY")
    with patch.object(adapters.platform, "system", return_value="Darwin"), patch.object(
        adapters.platform, "machine", return_value="arm64"
    ), patch.object(adapters, "find_mlx_whisper_bin", return_value="/usr/local/bin/mlx_whisper"):
        assert adapters.resolve_asr_provider() == "mlx_whisper"

    with patch.object(adapters.platform, "system", return_value="Linux"), patch.object(
        adapters, "is_faster_whisper_available", return_value=True
    ):
        assert adapters.resolve_asr_provider() == "faster_whisper"

    # Mocked transcribe_audio across all 3 providers
    fake_video = tmp_path / "demo.mp4"
    fake_video.write_bytes(b"FAKE_VIDEO")

    for provider in ("openai", "faster_whisper", "mlx_whisper"):
        work = tmp_path / f"work_{provider}"
        monkeypatch.setenv("ASR_PROVIDER", provider)
        if provider == "openai":
            monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
        fake_res = {"text": f"hello {provider}", "language": "zh", "segments": [{"id": 0, "start": 0.0, "end": 2.5, "text": f"hello {provider}"}]}
        with patch.object(adapters, f"_transcribe_{provider}", return_value=fake_res):
            out = adapters.transcribe_audio(fake_video, work)
            assert out["text"] == f"hello {provider}"
            assert (work / "transcript.json").is_file()
            saved = json.loads((work / "transcript.json").read_text(encoding="utf-8"))
            assert saved["segments"][0]["end"] == 2.5


def test_merge_chunk_transcripts_offsets_timestamps() -> None:
    merged = adapters._merge_chunk_transcripts(
        [
            ({"text": "第一段", "language": "zh", "segments": [{"start": 1.0, "end": 4.5, "text": "第一段"}]}, 1200.0),
            ({"text": "第二段", "language": "zh", "segments": [{"start": 0.5, "end": 3.0, "text": "第二段"}]}, 600.0),
        ],
        language="zh",
    )
    assert len(merged["segments"]) == 2
    assert merged["segments"][0]["start"] == 1.0
    assert merged["segments"][1]["start"] == 1200.5
    assert merged["segments"][1]["end"] == 1203.0


def test_clean_empty_seed_and_generic_product_matching() -> None:
    with TestClient(app) as client:
        sessions = client.get("/api/sessions").json()["sessions"]
        assert sessions == []

        prods = client.get("/api/products").json()["products"]
        assert len(prods) >= 2
        blob = json.dumps(prods, ensure_ascii=False)
        assert "羊绒" not in blob
        assert "鹅绒" not in blob
        assert "\u5c0f\u5141" not in blob

        pid = vision_mod.auto_match_product_id("今天实测这款316L内胆保温随行杯，12小时锁温", prods)
        assert pid == "prod_sample_01"

        pid2 = vision_mod.auto_match_product_id("这个高速负离子吹风机11万转很低噪", prods)
        assert pid2 == "prod_sample_02"


def test_security_and_cache_regressions(tmp_path: Path) -> None:
    # Sibling prefix path traversal attempt must raise 404 in serve_media
    sibling = seed_mod.MEDIA_DIR.parent / (seed_mod.MEDIA_DIR.name + "_secret")
    sibling.mkdir(parents=True, exist_ok=True)
    (sibling / "secret.txt").write_text("TOP_SECRET", encoding="utf-8")

    # SQLite WAL check
    conn = db_mod.get_conn()
    mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    conn.close()
    assert str(mode).lower() == "wal"

    from fastapi import HTTPException
    from main import serve_media

    fake_req = SimpleNamespace(method="GET", headers={})
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(serve_media("../media_secret/secret.txt", fake_req))
    assert exc_info.value.status_code == 404

    with TestClient(app) as client:

        # Invalid review_status rejected
        r_bad = client.post("/api/clips/batch-status", json={"clip_ids": ["x"], "review_status": "hacked"})
        assert r_bad.status_code == 400

        # Lexicon cache invalidation on POST / DELETE
        assert "测试违禁词X" not in vision_mod.scan_risk_words("这里有测试违禁词X")
        r_add = client.post("/api/lexicon", json={"kind": "risk_word", "source_term": "测试违禁词X"})
        assert r_add.status_code == 200
        assert "测试违禁词X" in vision_mod.scan_risk_words("这里有测试违禁词X")
        r_del = client.delete(f"/api/lexicon/{r_add.json()['id']}")
        assert r_del.status_code == 200
        assert "测试违禁词X" not in vision_mod.scan_risk_words("这里有测试违禁词X")


def test_cli_and_setup_help_exit_zero() -> None:
    p_cli = subprocess.run(
        [sys.executable, str(ROOT_DIR / "scripts" / "blacklive_cli.py"), "--help"],
        capture_output=True,
        text=True,
    )
    assert p_cli.returncode == 0

    p_setup = subprocess.run(
        [sys.executable, str(ROOT_DIR / "scripts" / "setup.py"), "--check", "--json"],
        capture_output=True,
        text=True,
    )
    assert p_setup.returncode == 0
    info = json.loads(p_setup.stdout)
    assert "python_ok" in info and "ffmpeg_ok" in info

    # Verify new CLI subcommands parse --help cleanly
    for subcmd in ("ingest", "transcript", "render-plan", "rerender", "jianying", "fission"):
        p_sub = subprocess.run(
            [sys.executable, str(ROOT_DIR / "scripts" / "blacklive_cli.py"), subcmd, "--help"],
            capture_output=True,
            text=True,
        )
        assert p_sub.returncode == 0, f"{subcmd} --help failed: {p_sub.stderr}"


def test_asr_provider_blocks_non_openai_keys_and_intel_mac(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASR_PROVIDER", "auto")

    # DeepSeek / OpenRouter / SiliconFlow keys must NEVER route to OpenAI Whisper API
    for non_openai_url in (
        "https://api.deepseek.com/v1",
        "https://openrouter.ai/api/v1",
        "https://api.siliconflow.cn/v1",
    ):
        monkeypatch.setenv("OPENAI_API_KEY", "sk-non-openai")
        monkeypatch.setenv("OPENAI_BASE_URL", non_openai_url)
        with patch.object(adapters.platform, "system", return_value="Linux"), patch.object(
            adapters, "is_faster_whisper_available", return_value=True
        ):
            assert adapters.resolve_asr_provider() == "faster_whisper"

    # Official OpenAI base URL (or unset) with OPENAI_API_KEY DOES select openai
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    assert adapters.resolve_asr_provider() == "openai"

    # Explicit ASR_API_KEY / ASR_BASE_URL overrides non-openai OPENAI_BASE_URL
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.deepseek.com/v1")
    monkeypatch.setenv("ASR_API_KEY", "sk-explicit-asr")
    assert adapters.resolve_asr_provider() == "openai"
    monkeypatch.delenv("ASR_API_KEY")
    monkeypatch.delenv("OPENAI_API_KEY")
    monkeypatch.delenv("OPENAI_BASE_URL")

    # Intel Mac (Darwin + x86_64) must NOT select mlx_whisper even if binary exists
    with patch.object(adapters.platform, "system", return_value="Darwin"), patch.object(
        adapters.platform, "machine", return_value="x86_64"
    ), patch.object(adapters, "find_mlx_whisper_bin", return_value="/usr/local/bin/mlx_whisper"), patch.object(
        adapters, "is_faster_whisper_available", return_value=False
    ):
        assert adapters.resolve_asr_provider() == "faster_whisper"


def test_hf_mirror_injected_for_local_whisper(monkeypatch: pytest.MonkeyPatch) -> None:
    import os

    monkeypatch.delenv("HF_ENDPOINT", raising=False)
    adapters._ensure_hf_mirror()
    assert os.environ.get("HF_ENDPOINT") == "https://hf-mirror.com"

    # Respect user-provided HF_ENDPOINT
    monkeypatch.setenv("HF_ENDPOINT", "https://custom.hf.local")
    adapters._ensure_hf_mirror()
    assert os.environ.get("HF_ENDPOINT") == "https://custom.hf.local"


def test_parse_subtitle_file_srt_vtt_and_json(tmp_path: Path) -> None:
    srt_path = tmp_path / "sample.srt"
    srt_path.write_text(
        "1\n00:00:01,200 --> 00:00:04,500\n今天实测这款保温杯\n\n"
        "2\n00:00:05,000 --> 00:00:08,250\n316L内胆12小时锁温\n下方小黄车领券\n",
        encoding="utf-8",
    )
    res_srt = adapters.parse_subtitle_file(srt_path)
    assert res_srt["language"] == "zh"
    assert len(res_srt["segments"]) == 2
    assert res_srt["segments"][0]["start"] == 1.2
    assert res_srt["segments"][0]["end"] == 4.5
    assert res_srt["segments"][0]["text"] == "今天实测这款保温杯"
    assert "316L内胆12小时锁温" in res_srt["segments"][1]["text"]

    vtt_path = tmp_path / "sample.vtt"
    vtt_path.write_text(
        "WEBVTT\n\n00:02.500 --> 00:06.000 align:start\n<c>高速负离子吹风机实测</c>\n",
        encoding="utf-8",
    )
    res_vtt = adapters.parse_subtitle_file(vtt_path)
    assert len(res_vtt["segments"]) == 1
    assert res_vtt["segments"][0]["start"] == 2.5
    assert res_vtt["segments"][0]["text"] == "高速负离子吹风机实测"

    json_path = tmp_path / "sample.json"
    json_path.write_text(
        json.dumps([{"start": 0.0, "end": 3.0, "text": "源头工厂直发"}], ensure_ascii=False),
        encoding="utf-8",
    )
    res_json = adapters.parse_subtitle_file(json_path)
    assert len(res_json["segments"]) == 1
    assert res_json["segments"][0]["text"] == "源头工厂直发"


def test_custom_risk_word_sanitization_and_honest_llm_modes() -> None:
    with TestClient(app) as client:
        # Custom risk_word with target_term and without target_term
        r1 = client.post(
            "/api/lexicon",
            json={"kind": "risk_word", "source_term": "包治百病", "target_term": "日常养护"},
        )
        r2 = client.post(
            "/api/lexicon",
            json={"kind": "risk_word", "source_term": "违规敏感词Y", "target_term": ""},
        )
        assert r1.status_code == 200 and r2.status_code == 200

        cleaned = vision_mod.sanitize_risk_words("这款产品包治百病而且违规敏感词Y全网最低")
        assert "包治百病" not in cleaned
        assert "日常养护" in cleaned
        assert "违规敏感词Y" not in cleaned
        assert "全网最低" not in cleaned

        # Honest fallback mode for polish_clip_copy & generate-titles when no key is set
        assert llm_mod.is_llm_configured() is False
        polished = asyncio.run(llm_mod.polish_clip_copy({"title": "测试", "hook_text": "全网最低实测"}))
        assert polished["mode"] == "fallback"
        assert polished["model"] == "fallback"
        assert "全网最低" not in polished["hook_text"]


def test_health_extended_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    with TestClient(app) as client:
        r = client.get("/api/health")
        assert r.status_code == 200
        data = r.json()
        assert data["status"] == "ok"
        assert data["service"] == "blacklive"
        assert data["version"] == "2.0.0"
        for key in (
            "llm_configured",
            "llm_provider",
            "asr_provider",
            "asr_ready",
            "asr_hint",
            "ffmpeg_ok",
            "remotion_ready",
        ):
            assert key in data
        assert data["llm_configured"] is False
        assert data["llm_provider"] == "none"

        monkeypatch.setenv("OPENAI_API_KEY", "sk-deepseek-test")
        monkeypatch.setenv("OPENAI_BASE_URL", "https://api.deepseek.com/v1")
        r2 = client.get("/api/health")
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["llm_configured"] is True
        assert d2["llm_provider"] == "deepseek"


def test_ingest_loopback_guard_and_srt_zero_asr(tmp_path: Path) -> None:
    from fastapi import HTTPException

    video_p = tmp_path / "live_raw.mp4"
    video_p.write_bytes(b"FAKE_VIDEO_CONTENT")
    srt_p = tmp_path / "live_raw.srt"
    srt_p.write_text(
        "1\n00:00:00,000 --> 00:00:12,000\n今天给大家实测这款316L保温杯\n\n"
        "2\n00:00:12,000 --> 00:00:28,000\n12小时锁温，下方小黄车直接领补贴\n",
        encoding="utf-8",
    )

    # Non-loopback host must be rejected with 403
    fake_remote_req = SimpleNamespace(client=SimpleNamespace(host="192.168.1.50"))
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(
            main_mod.ingest_session(
                main_mod.IngestSessionRequest(video_path=str(video_p), subtitle_path=str(srt_p)),
                fake_remote_req,
            )
        )
    assert exc_info.value.status_code == 403

    # Loopback client with SRT skips ASR and lands directly in ready_for_plan
    with patch.object(main_mod, "transcribe_audio", side_effect=AssertionError("ASR should not run")), TestClient(
        app
    ) as client:
        # Invalid extension rejected
        bad_file = tmp_path / "notes.txt"
        bad_file.write_text("not a video", encoding="utf-8")
        r_bad = client.post("/api/sessions/ingest", json={"video_path": str(bad_file)})
        assert r_bad.status_code == 400

        r_ok = client.post(
            "/api/sessions/ingest",
            json={"video_path": str(video_p), "title": "SRT直导场次", "subtitle_path": str(srt_p)},
        )
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert body["status"] == "ready_for_plan"
        assert body["segment_count"] == 2
        sid = body["id"]

        r_tr = client.get(f"/api/sessions/{sid}/transcript")
        assert r_tr.status_code == 200
        assert len(r_tr.json()["segments"]) == 2


def test_render_plan_and_fission_variants_zero_llm(tmp_path: Path) -> None:
    import time

    video_p = tmp_path / "src_demo.mp4"
    video_p.write_bytes(b"FAKE_MP4")
    srt_p = tmp_path / "src_demo.srt"
    srt_p.write_text(
        "1\n00:00:00,000 --> 00:00:35,000\n今天实测316L内胆保温杯，12小时锁温现货直发，点击下方小黄车\n",
        encoding="utf-8",
    )

    def _fake_prep(clip_id, source_video, transcript_path, clips_plan_path, out_props_path, uid_prefix=None, silence_cut=True):
        props = {
            "videoFile": f"{uid_prefix}_base.mp4",
            "sourceVideoPath": str(source_video),
            "startSec": 0.0,
            "endSec": 35.0,
            "keptIntervals": [[0.0, 15.0], [16.0, 35.0]] if silence_cut else [[0.0, 35.0]],
            "fps": 30,
            "durationInFrames": 1020,
            "hookText": "实测316L内胆保温杯",
            "badgeText": "12小时锁温",
            "ctaText": "下方小黄车领补贴",
            "captions": [{"text": "今天实测316L内胆保温杯", "startFrame": 0, "endFrame": 90}],
        }
        out_props_path.parent.mkdir(parents=True, exist_ok=True)
        out_props_path.write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")
        return out_props_path

    def _fake_render(props_path: Path, out_mp4: Path) -> None:
        out_mp4.parent.mkdir(parents=True, exist_ok=True)
        out_mp4.write_bytes(b"RENDERED_MP4")
        out_mp4.with_suffix(".jpg").write_bytes(b"POSTER_JPG")

    with (
        patch.object(main_mod, "_prep_clip_via_remotion", side_effect=_fake_prep),
        patch.object(main_mod, "_render_clip_via_remotion", side_effect=_fake_render),
        patch.object(main_mod, "_invoke_remotion_render", return_value=None),
        patch.object(main_mod, "analyze_clip_vision", return_value="single_face_ready"),
        patch.object(main_mod, "select_highlights_from_transcript", side_effect=AssertionError("LLM must not run")),
        patch.object(main_mod, "proofread_clip_captions", side_effect=AssertionError("LLM must not run")),
        patch.object(main_mod, "generate_ad_titles", side_effect=AssertionError("LLM must not run")),
        patch.object(main_mod, "generate_fission_hooks", side_effect=AssertionError("LLM must not run")),
        TestClient(app) as client,
    ):
        ing = client.post(
            "/api/sessions/ingest",
            json={"video_path": str(video_p), "title": "0-Key直驱场次", "subtitle_path": str(srt_p)},
        ).json()
        sid = ing["id"]

        rp = client.post(
            f"/api/sessions/{sid}/render-plan",
            json={
                "silence_cut": True,
                "clips": [
                    {
                        "title": "316L保温杯12小时实测",
                        "start": 0.0,
                        "end": 35.0,
                        "hook_text": "为什么这只杯子能锁温12小时？",
                        "badge_text": "316L母婴级内胆",
                        "cta_text": "下方小黄车领补贴 · 运费险",
                        "selling_angle": "参数实测+价格对比",
                        "ad_titles": ["316L内胆12小时实测", "源头工厂直发保温杯"],
                    }
                ],
            },
        )
        assert rp.status_code == 200
        created = rp.json()["clips"]
        assert len(created) == 1
        clip_id = created[0]["id"]

        for _ in range(30):
            clips = client.get(f"/api/sessions/{sid}/clips").json()["clips"]
            if clips and all(c["status"] == "completed" for c in clips):
                break
            time.sleep(0.05)

        clips = client.get(f"/api/sessions/{sid}/clips").json()["clips"]
        assert clips[0]["status"] == "completed"
        assert clips[0]["ad_titles"] == ["316L内胆12小时实测", "源头工厂直发保温杯"]

        # Fission with explicit variants skips generate_fission_hooks (which would raise AssertionError!)
        rf = client.post(
            f"/api/clips/{clip_id}/fission",
            json={
                "variants": [
                    {"hook_text": "变体钩子A", "badge_text": "角标A", "cta_text": "行动条A"},
                    {"hook_text": "变体钩子B", "badge_text": "角标B", "cta_text": "行动条B"},
                ]
            },
        )
        assert rf.status_code == 200
        children = rf.json()["children"]
        assert len(children) == 2
        assert children[0]["hook_text"] == "变体钩子A"
        assert children[1]["hook_text"] == "变体钩子B"

        # generate-titles exposes honest titles_mode='fallback' when no key is set
        rt = client.post(f"/api/clips/{clip_id}/generate-titles")
        assert rt.status_code == 200
        assert rt.json()["titles_mode"] == "fallback"
        assert len(rt.json()["ad_titles"]) == 5


def test_render_one_ensure_base_video_replays_kept_intervals(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if str(ROOT_DIR / "remotion") not in sys.path:
        sys.path.insert(0, str(ROOT_DIR / "remotion"))
    import render_one  # noqa: E402

    fake_pub = tmp_path / "public"
    monkeypatch.setattr(render_one, "REMOTION_PUBLIC", fake_pub)
    src_vid = tmp_path / "source.mp4"
    src_vid.write_bytes(b"SOURCE_VIDEO")
    props_p = tmp_path / "c1.props.json"
    props_p.write_text(
        json.dumps(
            {
                "videoFile": "c1_base.mp4",
                "sourceVideoPath": str(src_vid),
                "startSec": 10.0,
                "endSec": 40.0,
                "keptIntervals": [[0.0, 10.0], [12.0, 30.0]],
            }
        ),
        encoding="utf-8",
    )

    recorded_cmds: list[list[str]] = []

    def _fake_encode(build_cmd, encoder=None):
        cmd = build_cmd("libx264")
        recorded_cmds.append(cmd)
        Path(cmd[-3]).write_bytes(b"X" * 2048)
        return "libx264"

    monkeypatch.setattr(render_one, "run_ffmpeg_encode", _fake_encode)
    render_one.ensure_base_video(props_p, tmp_path / "out.mp4")

    # First call crops start..end; second call replays concat filter for keptIntervals
    assert len(recorded_cmds) == 2
    assert "-filter_complex" in recorded_cmds[1]
    fc = recorded_cmds[1][recorded_cmds[1].index("-filter_complex") + 1]
    assert "trim=start=0.000:end=10.000" in fc
    assert "trim=start=12.000:end=30.000" in fc
    assert "concat=n=2:v=1:a=1" in fc
    assert (fake_pub / "c1_base.mp4").is_file()
    assert render_one.NPX_BIN in ("npx", "npx.cmd") or render_one.NPX_BIN.endswith(("npx", "npx.cmd"))


def test_ingest_transcribe_only_skips_llm(tmp_path: Path) -> None:
    import time

    video_p = tmp_path / "asr_only.mp4"
    video_p.write_bytes(b"FAKE_VIDEO")

    def _fake_asr(video_path: Path, work_dir: Path):
        tr = {
            "text": "本地转写测试",
            "language": "zh",
            "segments": [{"id": 0, "start": 0.0, "end": 5.0, "text": "本地转写测试"}],
        }
        (work_dir / "transcript.json").write_text(json.dumps(tr, ensure_ascii=False), encoding="utf-8")
        return tr

    with (
        patch.object(main_mod, "_probe_video_meta", return_value=(12.0, 1080, 1920)),
        patch.object(main_mod, "_prepare_clean_vertical_mp4", side_effect=lambda src, clean, w, h: src),
        patch.object(main_mod, "transcribe_audio", side_effect=_fake_asr),
        patch.object(main_mod, "select_highlights_from_transcript", side_effect=AssertionError("LLM must not run")),
        TestClient(app) as client,
    ):
        r = client.post(
            "/api/sessions/ingest",
            json={"video_path": str(video_p), "title": "仅转写场次", "mode": "transcribe_only"},
        )
        assert r.status_code == 200
        sid = r.json()["id"]

        final_sess = None
        for _ in range(30):
            sessions = client.get("/api/sessions").json()["sessions"]
            final_sess = next((s for s in sessions if s["id"] == sid), None)
            if final_sess and final_sess["status"] in ("ready_for_plan", "failed"):
                break
            time.sleep(0.05)

        assert final_sess is not None
        assert final_sess["status"] == "ready_for_plan"
        assert final_sess["duration_sec"] == 12.0
        tr_resp = client.get(f"/api/sessions/{sid}/transcript").json()
        assert len(tr_resp["segments"]) == 1
        assert tr_resp["segments"][0]["text"] == "本地转写测试"


def test_setup_install_asr_selects_platform_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if str(ROOT_DIR / "scripts") not in sys.path:
        sys.path.insert(0, str(ROOT_DIR / "scripts"))
    import setup as setup_mod  # noqa: E402

    fake_py = tmp_path / "python"
    fake_py.write_text("", encoding="utf-8")
    monkeypatch.setattr(setup_mod, "_venv_python", lambda: fake_py)

    cmds: list[list[str]] = []
    monkeypatch.setattr(setup_mod.subprocess, "run", lambda cmd, check=True: cmds.append(cmd))

    with patch.object(setup_mod.platform, "system", return_value="Darwin"), patch.object(
        setup_mod.platform, "machine", return_value="arm64"
    ):
        pkg = setup_mod.install_asr(china_mirror=True)
        assert pkg == "mlx-whisper"
        assert "mlx-whisper" in cmds[-1]
        assert "https://pypi.tuna.tsinghua.edu.cn/simple" in cmds[-1]

    for sys_name, mach in (("Darwin", "x86_64"), ("Windows", "AMD64"), ("Linux", "x86_64")):
        with patch.object(setup_mod.platform, "system", return_value=sys_name), patch.object(
            setup_mod.platform, "machine", return_value=mach
        ):
            pkg = setup_mod.install_asr(china_mirror=False)
            assert pkg == "faster-whisper"
            assert "faster-whisper" in cmds[-1]
