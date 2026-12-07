"""Unit tests for Jianying Pro one-click draft export, clean source extraction, and SRT generation."""

from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import exporter  # noqa: E402
from exporter import (  # noqa: E402
    JIANYING_DRAFT_PATH_PLACEHOLDER,
    build_jianying_draft_zip,
    build_srt_content,
    detect_jianying_draft_root,
    export_clip_to_jianying,
)


def _sample_clip(cid: str = "clip_01", title: str = "250克羊绒实测") -> dict[str, Any]:
    return {
        "id": cid,
        "title": title,
        "duration_sec": 12.5,
        "start_sec": 10.0,
        "end_sec": 22.5,
        "hook_text": "实测不扎皮肤",
        "captions": [
            {"text": "第一句字幕", "startFrame": 0, "endFrame": 45, "start_sec": 0.0, "end_sec": 1.5},
            {"text": "第二句250克山羊绒", "startFrame": 45, "endFrame": 120, "start_sec": 1.5, "end_sec": 4.0},
        ],
    }


def test_detect_jianying_draft_root_priority_and_cross_platform(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Explicit JIANYING_DRAFT_DIR wins when it exists
    custom_dir = tmp_path / "custom_jy"
    custom_dir.mkdir()
    monkeypatch.setenv("JIANYING_DRAFT_DIR", str(custom_dir))
    assert detect_jianying_draft_root() == custom_dir

    # 2. Explicit JIANYING_DRAFT_DIR pointing to missing path returns None (does not fall through)
    monkeypatch.setenv("JIANYING_DRAFT_DIR", str(tmp_path / "does_not_exist"))
    assert detect_jianying_draft_root() is None

    # 3. macOS default detection
    monkeypatch.delenv("JIANYING_DRAFT_DIR", raising=False)
    fake_home = tmp_path / "mac_home"
    mac_draft = fake_home / "Movies" / "JianyingPro" / "User Data" / "Projects" / "com.lveditor.draft"
    mac_draft.mkdir(parents=True)
    monkeypatch.setattr(exporter.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    assert detect_jianying_draft_root() == mac_draft

    # 4. Windows default detection via LOCALAPPDATA
    win_local = tmp_path / "win_local"
    win_draft = win_local / "JianyingPro" / "User Data" / "Projects" / "com.lveditor.draft"
    win_draft.mkdir(parents=True)
    monkeypatch.setattr(exporter.platform, "system", lambda: "Windows")
    monkeypatch.setenv("LOCALAPPDATA", str(win_local))
    assert detect_jianying_draft_root() == win_draft


def test_build_srt_content_formatting() -> None:
    captions = [
        {"text": "开场第一句", "start_sec": 0.0, "end_sec": 1.25},
        {"text": "   ", "start_sec": 1.25, "end_sec": 2.0},  # skipped
        {"text": "帧时间戳字幕", "startFrame": 90, "endFrame": 165},
        {"text": "超一小时测试", "start_sec": 3661.5, "end_sec": 3661.5},  # enforces >= 0.1s
    ]
    srt = build_srt_content(captions, fps=30)
    expected = (
        "1\n"
        "00:00:00,000 --> 00:00:01,250\n"
        "开场第一句\n\n"
        "2\n"
        "00:00:03,000 --> 00:00:05,500\n"
        "帧时间戳字幕\n\n"
        "3\n"
        "01:01:01,500 --> 01:01:01,600\n"
        "超一小时测试\n"
    )
    assert srt == expected


def test_local_one_click_import_with_clean_source_and_kept_intervals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clips_dir = tmp_path / "clips"
    exports_dir = tmp_path / "exports"
    fake_jy_root = tmp_path / "jy_drafts"
    clips_dir.mkdir()
    exports_dir.mkdir()
    fake_jy_root.mkdir()
    monkeypatch.setenv("JIANYING_DRAFT_DIR", str(fake_jy_root))

    source_video = tmp_path / "source_clean.mp4"
    source_video.write_bytes(b"RAW_SOURCE_VIDEO_BYTES")
    (clips_dir / "clip_01.mp4").write_bytes(b"RENDERED_WITH_OVERLAYS")
    (clips_dir / "clip_01.jpg").write_bytes(b"FAKE_JPEG_POSTER")

    props_path = clips_dir / "clip_01.props.json"
    props_path.write_text(
        json.dumps(
            {
                "sourceVideoPath": str(source_video),
                "startSec": 10.0,
                "endSec": 22.5,
                "keptIntervals": [[0.0, 5.0], [6.0, 12.0]],
                "fps": 30,
                "durationInFrames": 330,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    recorded_cmds: list[list[str]] = []

    def fake_run_ffmpeg_encode(build_cmd, encoder=None):
        cmd = build_cmd(encoder or "libx264")
        recorded_cmds.append(cmd)
        # Output file path is right before "-loglevel"
        out_path = Path(cmd[-3])
        out_path.write_bytes(b"CLEAN_VERTICAL_MP4_DATA")
        return "libx264"

    monkeypatch.setattr(exporter, "run_ffmpeg_encode", fake_run_ffmpeg_encode)

    res = export_clip_to_jianying(
        _sample_clip("clip_01", "250克羊绒实测"),
        clips_dir,
        exports_dir,
        props_path=props_path,
        auto_import_local=True,
    )

    assert res["clip_id"] == "clip_01"
    assert res["mode"] == "local_imported"
    assert res["used_clean_source"] is True
    assert res["draft_name"] == "BlackLive_250克羊绒实测_clip_01"
    assert res["zip_url"] == "/media/exports/jianying_clip_01.zip"
    assert res["srt_url"] == "/media/exports/jianying_clip_01.srt"
    assert "已一键导入本地剪映草稿箱" in res["message"]

    # Verify ffmpeg ran with silence-cut filter_complex and 9:16 scale/crop
    assert len(recorded_cmds) == 1
    cmd_joined = " ".join(recorded_cmds[0])
    assert "-filter_complex" in recorded_cmds[0]
    assert "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920" in cmd_joined
    assert "concat=n=2:v=1:a=1" in cmd_joined

    # Verify local imported draft directory contents and dynamic paths
    dest_dir = Path(res["local_draft_dir"])
    assert dest_dir.is_dir()
    assert dest_dir.parent == fake_jy_root
    assert (dest_dir / "clean_clip_01.mp4").read_bytes() == b"CLEAN_VERTICAL_MP4_DATA"
    assert (dest_dir / "draft_cover.jpg").is_file()
    assert (dest_dir / "template.tmp").is_file()
    assert (dest_dir / "导入剪映说明.txt").is_file()
    assert "00:00:00,000 --> 00:00:01,500" in (dest_dir / "captions.srt").read_text(encoding="utf-8")

    content = json.loads((dest_dir / "draft_content.json").read_text(encoding="utf-8"))
    info = json.loads((dest_dir / "draft_info.json").read_text(encoding="utf-8"))
    meta = json.loads((dest_dir / "draft_meta_info.json").read_text(encoding="utf-8"))
    assert content == info
    assert content["canvas_config"] == {"width": 1080, "height": 1920, "ratio": "9:16"}
    assert content["fps"] == 30
    assert content["materials"]["videos"][0]["path"] == str(dest_dir / "clean_clip_01.mp4")
    assert "audios" in content["materials"]
    assert len(content["materials"]["texts"]) == 2
    track_types = [t["type"] for t in content["tracks"]]
    assert track_types == ["video", "text"]
    assert len(content["tracks"][1]["segments"]) == 2
    assert content["tracks"][1]["segments"][0]["clip"]["transform"]["y"] < 0  # lower-third safe zone

    # Dynamic path written to local draft_meta_info.json (NOT server exports_dir!)
    assert meta["draft_fold_path"] == str(dest_dir)
    assert meta["draft_root_path"] == str(fake_jy_root)
    assert meta["draft_name"] == res["draft_name"]
    assert meta["draft_cover"] == "draft_cover.jpg"

    # Verify ZIP and standalone SRT also generated cleanly without hardcoded server paths
    zip_path = exports_dir / "jianying_clip_01.zip"
    srt_path = exports_dir / "jianying_clip_01.srt"
    assert zip_path.is_file()
    assert srt_path.is_file()
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        prefix = f"{res['draft_name']}/"
        assert f"{prefix}draft_content.json" in names
        assert f"{prefix}draft_info.json" in names
        assert f"{prefix}draft_meta_info.json" in names
        assert f"{prefix}captions.srt" in names
        assert f"{prefix}clean_clip_01.mp4" in names
        assert f"{prefix}导入剪映说明.txt" in names

        zip_meta = json.loads(zf.read(f"{prefix}draft_meta_info.json").decode("utf-8"))
        assert zip_meta["draft_fold_path"] == ""
        assert str(exports_dir) not in json.dumps(zip_meta)

        zip_content = json.loads(zf.read(f"{prefix}draft_content.json").decode("utf-8"))
        assert zip_content["materials"]["videos"][0]["path"] == f"{JIANYING_DRAFT_PATH_PLACEHOLDER}/clean_clip_01.mp4"


def test_local_import_never_overwrites_existing_draft(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clips_dir = tmp_path / "clips"
    exports_dir = tmp_path / "exports"
    fake_jy_root = tmp_path / "jy_drafts"
    clips_dir.mkdir()
    exports_dir.mkdir()
    fake_jy_root.mkdir()
    monkeypatch.setenv("JIANYING_DRAFT_DIR", str(fake_jy_root))

    (clips_dir / "c_dup.mp4").write_bytes(b"CLIP_BYTES")
    existing_dir = fake_jy_root / "BlackLive_同名测试_c_dup"
    existing_dir.mkdir()
    sentinel = existing_dir / "user_manual_edit.txt"
    sentinel.write_text("DO_NOT_OVERWRITE", encoding="utf-8")

    res = export_clip_to_jianying(
        _sample_clip("c_dup", "同名测试"),
        clips_dir,
        exports_dir,
        auto_import_local=True,
    )

    assert res["mode"] == "local_imported"
    assert sentinel.read_text(encoding="utf-8") == "DO_NOT_OVERWRITE"
    new_dir = Path(res["local_draft_dir"])
    assert new_dir != existing_dir
    assert new_dir.name.startswith("BlackLive_同名测试_c_dup_")
    assert new_dir.is_dir()

    meta = json.loads((new_dir / "draft_meta_info.json").read_text(encoding="utf-8"))
    assert meta["draft_name"] == new_dir.name
    assert meta["draft_fold_path"] == str(new_dir)


def test_fallback_when_source_missing_avoids_subtitle_ghosting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clips_dir = tmp_path / "clips"
    exports_dir = tmp_path / "exports"
    fake_jy_root = tmp_path / "jy_drafts"
    clips_dir.mkdir()
    exports_dir.mkdir()
    fake_jy_root.mkdir()
    monkeypatch.setenv("JIANYING_DRAFT_DIR", str(fake_jy_root))

    (clips_dir / "c_fb.mp4").write_bytes(b"RENDERED_CLIP_FALLBACK")
    props_path = clips_dir / "c_fb.props.json"
    props_path.write_text(
        json.dumps({"sourceVideoPath": str(tmp_path / "deleted_source.mp4"), "startSec": 0.0, "endSec": 10.0}),
        encoding="utf-8",
    )

    res = export_clip_to_jianying(
        _sample_clip("c_fb", "原片缺失回退"),
        clips_dir,
        exports_dir,
        props_path=props_path,
        auto_import_local=True,
    )

    assert res["used_clean_source"] is False
    dest_dir = Path(res["local_draft_dir"])
    assert (dest_dir / "c_fb.mp4").read_bytes() == b"RENDERED_CLIP_FALLBACK"
    assert not (dest_dir / "clean_c_fb.mp4").exists()

    # No text track to avoid ghosting over burned-in Remotion subtitles
    content = json.loads((dest_dir / "draft_content.json").read_text(encoding="utf-8"))
    assert content["materials"]["texts"] == []
    assert [t["type"] for t in content["tracks"]] == ["video"]

    # Clean UTF-8 SRT is still exported in both draft dir and exports_dir
    srt_in_draft = (dest_dir / "captions.srt").read_text(encoding="utf-8")
    srt_standalone = (exports_dir / "jianying_c_fb.srt").read_text(encoding="utf-8")
    assert "第一句字幕" in srt_in_draft
    assert srt_in_draft == srt_standalone


def test_no_local_jianying_falls_back_to_zip_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clips_dir = tmp_path / "clips"
    exports_dir = tmp_path / "exports"
    clips_dir.mkdir()
    exports_dir.mkdir()
    monkeypatch.setenv("JIANYING_DRAFT_DIR", str(tmp_path / "not_installed"))

    (clips_dir / "c_zip.mp4").write_bytes(b"ZIP_ONLY_CLIP")

    res = export_clip_to_jianying(
        _sample_clip("c_zip", "无剪映环境"),
        clips_dir,
        exports_dir,
        auto_import_local=True,
    )

    assert res["clip_id"] == "c_zip"
    assert res["mode"] == "zip_download"
    assert res["local_draft_dir"] == ""
    assert res["used_clean_source"] is False
    assert "未检测到本机剪映草稿目录" in res["message"]
    assert (exports_dir / "jianying_c_zip.zip").is_file()
    assert (exports_dir / "jianying_c_zip.srt").is_file()


def test_clean_source_ffmpeg_failure_gracefully_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clips_dir = tmp_path / "clips"
    exports_dir = tmp_path / "exports"
    clips_dir.mkdir()
    exports_dir.mkdir()
    monkeypatch.setenv("JIANYING_DRAFT_DIR", str(tmp_path / "not_installed"))

    src_video = tmp_path / "corrupt_source.mp4"
    src_video.write_bytes(b"CORRUPT")
    (clips_dir / "c_err.mp4").write_bytes(b"FALLBACK_OK")
    props_path = clips_dir / "c_err.props.json"
    props_path.write_text(
        json.dumps({"sourceVideoPath": str(src_video), "startSec": 1.0, "endSec": 10.0}),
        encoding="utf-8",
    )

    def failing_ffmpeg(build_cmd, encoder=None):
        raise subprocess.CalledProcessError(1, "ffmpeg")

    monkeypatch.setattr(exporter, "run_ffmpeg_encode", failing_ffmpeg)

    res = export_clip_to_jianying(
        _sample_clip("c_err", "编码失败回退"),
        clips_dir,
        exports_dir,
        props_path=props_path,
        auto_import_local=True,
    )

    assert res["used_clean_source"] is False
    assert res["mode"] == "zip_download"
    assert (exports_dir / "jianying_c_err.zip").is_file()
    assert (exports_dir / "jianying_c_err.srt").is_file()


def test_backward_compatible_build_jianying_draft_zip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clips_dir = tmp_path / "clips"
    exports_dir = tmp_path / "exports"
    fake_jy_root = tmp_path / "jy_should_not_be_touched"
    clips_dir.mkdir()
    exports_dir.mkdir()
    fake_jy_root.mkdir()
    monkeypatch.setenv("JIANYING_DRAFT_DIR", str(fake_jy_root))

    (clips_dir / "c_legacy.mp4").write_bytes(b"LEGACY_MP4")
    zip_path = build_jianying_draft_zip(_sample_clip("c_legacy", "兼容测试"), clips_dir, exports_dir)

    assert zip_path == exports_dir / "jianying_c_legacy.zip"
    assert zip_path.is_file()
    # Legacy helper must not mutate local Jianying draft directory unexpectedly
    assert list(fake_jy_root.iterdir()) == []
