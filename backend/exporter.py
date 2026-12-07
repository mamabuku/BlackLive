"""Exporters for Qianchuan direct-ad bundles (ZIP + CSV) and Jianying Pro drafts."""

from __future__ import annotations

import csv
import json
import logging
import os
import platform
import re
import shutil
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from media_adapters import build_h264_codec_args, run_ffmpeg_encode
except ImportError:  # pragma: no cover
    from backend.media_adapters import build_h264_codec_args, run_ffmpeg_encode

logger = logging.getLogger("blacklive.exporter")

JIANYING_DRAFT_PATH_PLACEHOLDER = "##_draftpath_placeholder_0E685133-18CE-45ED-8CB8-2904A212EC80_##"


def _safe_filename(name: str, max_len: int = 48) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", (name or "clip").strip())
    cleaned = cleaned.strip("_.")
    return cleaned[:max_len] or "clip"


def build_qianchuan_bundle(
    batch_id: str,
    batch_name: str,
    clips: list[dict[str, Any]],
    products_map: dict[str, dict[str, Any]],
    clips_dir: Path,
    exports_dir: Path,
) -> tuple[Path, Path]:
    """Create a Qianchuan-ready export folder + ZIP with renamed MP4s and UTF-8-BOM CSV."""
    batch_dir = exports_dir / batch_id
    batch_dir.mkdir(parents=True, exist_ok=True)

    csv_path = batch_dir / "千川批量投放计划与标题表.csv"
    rows_for_csv: list[list[str]] = []

    for idx, clip in enumerate(clips, start=1):
        cid = str(clip["id"])
        src_mp4 = clips_dir / f"{cid}.mp4"
        prod = products_map.get(str(clip.get("product_id") or ""), {})
        spu_code = prod.get("spu_code") or "通用商品"
        safe_title = _safe_filename(str(clip.get("title") or cid))
        dest_name = f"{idx:02d}_{spu_code}_{safe_title}.mp4"
        dest_mp4 = batch_dir / dest_name
        if src_mp4.exists():
            shutil.copy2(src_mp4, dest_mp4)

        titles = clip.get("ad_titles") or [clip.get("hook_text") or clip.get("title") or ""]
        titles_5 = [str(titles[i]) if i < len(titles) else "" for i in range(5)]
        risk_words = clip.get("risk_words") or []
        compliance = "通过(0违禁词)" if not risk_words else f"需注意({','.join(risk_words)})"

        rows_for_csv.append(
            [
                str(idx),
                dest_name,
                f"{spu_code} {prod.get('name', '')}".strip(),
                "短视频带货",
                "是（HIDE_VIDEO_ON_HP 主页隐藏不刷屏）",
                f"{clip.get('score', 90)}分",
                f"{clip.get('duration_sec', 30)}s",
                compliance,
                str(clip.get("selling_angle") or ""),
                *titles_5,
            ]
        )

    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "序号",
                "视频文件名",
                "绑定商品(SPU)",
                "千川营销目标",
                "隐藏抖音主页",
                "AI成片评分",
                "时长",
                "违禁词预检",
                "核心转化卖点",
                "千川标题1",
                "千川标题2",
                "千川标题3",
                "千川标题4",
                "千川标题5",
            ]
        )
        writer.writerows(rows_for_csv)

    guide_path = batch_dir / "1分钟千川批量上传指引.txt"
    guide_path.write_text(
        f"批次名称：{batch_name}\n"
        f"生成时间：{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}\n"
        f"成片数量：{len(clips)} 条（1080x1920 竖屏 H.264）\n\n"
        "操作步骤：\n"
        "1. 登录巨量千川后台（https://qianchuan.jinritemai.com）-> 资产 -> 创意素材库 -> 批量上传视频。\n"
        "2. 将本目录内所有 .mp4 文件一次性拖入上传。\n"
        "3. 新建「短视频带货」计划时，开启【隐藏视频不在抖音主页展示】（避免广告片刷屏伤自然流权重）。\n"
        "4. 打开同目录《千川批量投放计划与标题表.csv》，直接复制每条对应的 5 组赛马标题与绑定商品。\n",
        encoding="utf-8",
    )

    zip_path = exports_dir / f"{batch_id}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in sorted(batch_dir.iterdir()):
            if item.is_file():
                zf.write(item, arcname=f"{batch_id}/{item.name}")

    return batch_dir, zip_path


def detect_jianying_draft_root() -> Path | None:
    """Detect the local Jianying Pro draft directory across macOS and Windows.

    Priority:
    1. ``JIANYING_DRAFT_DIR`` environment variable (if set and non-empty).
    2. macOS default: ``~/Movies/JianyingPro/User Data/Projects/com.lveditor.draft``
    3. Windows default: ``%LOCALAPPDATA%/JianyingPro/User Data/Projects/com.lveditor.draft``
    """
    env_raw = os.environ.get("JIANYING_DRAFT_DIR")
    if env_raw is not None and env_raw.strip():
        candidate = Path(env_raw.strip()).expanduser()
        return candidate if candidate.is_dir() else None

    sys_name = platform.system()
    candidates: list[Path] = []
    if sys_name == "Darwin":
        candidates.append(
            Path.home() / "Movies" / "JianyingPro" / "User Data" / "Projects" / "com.lveditor.draft"
        )
    elif sys_name == "Windows":
        local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app_data:
            candidates.append(
                Path(local_app_data) / "JianyingPro" / "User Data" / "Projects" / "com.lveditor.draft"
            )
        candidates.append(
            Path.home() / "AppData" / "Local" / "JianyingPro" / "User Data" / "Projects" / "com.lveditor.draft"
        )

    for cand in candidates:
        if cand.is_dir():
            return cand
    return None


def _format_srt_timestamp(seconds: float) -> str:
    total_ms = max(0, int(round(float(seconds) * 1000)))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def _extract_caption_bounds(cap: dict[str, Any], fps: int = 30) -> tuple[float, float, str] | None:
    text = str(cap.get("text") or "").strip()
    if not text:
        return None
    safe_fps = max(1, int(fps or 30))

    if cap.get("start_sec") is not None:
        s_sec = float(cap["start_sec"])
    elif cap.get("start") is not None:
        s_sec = float(cap["start"])
    else:
        s_sec = float(cap.get("startFrame") or 0) / safe_fps

    if cap.get("end_sec") is not None:
        e_sec = float(cap["end_sec"])
    elif cap.get("end") is not None:
        e_sec = float(cap["end"])
    else:
        e_sec = float(cap.get("endFrame") or (s_sec * safe_fps + safe_fps)) / safe_fps

    s_sec = max(0.0, s_sec)
    e_sec = max(s_sec + 0.1, e_sec)
    return s_sec, e_sec, text


def build_srt_content(captions: list[dict[str, Any]] | None, fps: int = 30) -> str:
    """Render normalized caption items to a standard UTF-8 SRT subtitle string."""
    blocks: list[str] = []
    idx = 0
    for cap in captions or []:
        if not isinstance(cap, dict):
            continue
        parsed = _extract_caption_bounds(cap, fps=fps)
        if not parsed:
            continue
        s_sec, e_sec, text = parsed
        idx += 1
        blocks.append(f"{idx}\n{_format_srt_timestamp(s_sec)} --> {_format_srt_timestamp(e_sec)}\n{text}")
    if not blocks:
        return ""
    return "\n\n".join(blocks) + "\n"


def _resolve_props_path(
    clip: dict[str, Any],
    clips_dir: Path,
    props_path: Path | str | None = None,
) -> Path | None:
    cid = str(clip["id"])
    candidates: list[Path] = []
    if props_path is not None and str(props_path).strip():
        candidates.append(Path(props_path))
    if clip.get("props_path"):
        candidates.append(Path(str(clip["props_path"])))
    candidates.append(clips_dir / f"{cid}.props.json")

    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def _parse_kept_intervals(raw_intervals: Any) -> list[tuple[float, float]]:
    if not isinstance(raw_intervals, list):
        return []
    parsed: list[tuple[float, float]] = []
    for item in raw_intervals:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            try:
                ks = max(0.0, float(item[0]))
                ke = float(item[1])
                if ke > ks + 0.05:
                    parsed.append((ks, ke))
            except (TypeError, ValueError):
                continue
    return parsed


def _extract_clean_vertical_video(
    props: dict[str, Any],
    clip: dict[str, Any],
    out_mp4: Path,
) -> bool:
    """Cut a clean 9:16 H.264 base clip without burned-in Remotion overlays from sourceVideoPath."""
    src_raw = str(props.get("sourceVideoPath") or "").strip()
    if not src_raw:
        return False
    src_path = Path(src_raw)
    if not src_path.is_file():
        return False

    start_sec = float(props.get("startSec") if props.get("startSec") is not None else (clip.get("start_sec") or 0.0))
    end_sec = float(props.get("endSec") if props.get("endSec") is not None else (clip.get("end_sec") or 0.0))
    if end_sec <= start_sec + 0.1:
        return False

    kept = _parse_kept_intervals(props.get("keptIntervals"))
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    try:
        if len(kept) > 1:
            n = len(kept)
            fc_parts: list[str] = [
                f"[0:v]setpts=PTS-STARTPTS,scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,split={n}"
                + "".join(f"[vs{i}]" for i in range(n)),
                f"[0:a]asetpts=PTS-STARTPTS,asplit={n}" + "".join(f"[as{i}]" for i in range(n)),
            ]
            concat_inputs: list[str] = []
            for idx, (ks, ke) in enumerate(kept):
                fc_parts.append(f"[vs{idx}]trim=start={ks:.3f}:end={ke:.3f},setpts=PTS-STARTPTS[v{idx}]")
                fc_parts.append(f"[as{idx}]atrim=start={ks:.3f}:end={ke:.3f},asetpts=PTS-STARTPTS[a{idx}]")
                concat_inputs.append(f"[v{idx}][a{idx}]")
            fc_parts.append(f"{''.join(concat_inputs)}concat=n={n}:v=1:a=1[vout][aout]")
            filter_complex = ";".join(fc_parts)

            run_ffmpeg_encode(
                lambda enc: [
                    "ffmpeg",
                    "-y",
                    "-ss",
                    f"{start_sec:.3f}",
                    "-to",
                    f"{end_sec:.3f}",
                    "-i",
                    str(src_path),
                    "-filter_complex",
                    filter_complex,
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
                    str(out_mp4),
                    "-loglevel",
                    "error",
                ]
            )
        else:
            eff_start = start_sec
            eff_end = end_sec
            if len(kept) == 1:
                ks, ke = kept[0]
                eff_start = start_sec + ks
                eff_end = min(end_sec, start_sec + ke)
                if eff_end <= eff_start + 0.1:
                    eff_start, eff_end = start_sec, end_sec

            run_ffmpeg_encode(
                lambda enc: [
                    "ffmpeg",
                    "-y",
                    "-ss",
                    f"{eff_start:.3f}",
                    "-to",
                    f"{eff_end:.3f}",
                    "-i",
                    str(src_path),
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
                    str(out_mp4),
                    "-loglevel",
                    "error",
                ]
            )
    except Exception as exc:
        logger.warning("Failed to cut clean vertical source for %s: %s", clip.get("id"), exc)
        out_mp4.unlink(missing_ok=True)
        return False

    return out_mp4.is_file() and out_mp4.stat().st_size > 0


def _build_draft_content(
    *,
    draft_id: str,
    draft_name: str,
    video_path_str: str,
    video_filename: str,
    dur_us: int,
    fps: int,
    captions: list[dict[str, Any]],
    include_text_track: bool,
    now_sec: int,
) -> dict[str, Any]:
    video_mat_id = str(uuid.uuid4()).upper()
    speed_mat_id = str(uuid.uuid4()).upper()
    canvas_mat_id = str(uuid.uuid4()).upper()
    sound_map_id = str(uuid.uuid4()).upper()

    os_label = "mac" if platform.system() == "Darwin" else "windows"
    platform_meta = {
        "app_id": 3704,
        "app_source": "lv",
        "app_version": "5.9.0",
        "os": os_label,
    }

    text_materials: list[dict[str, Any]] = []
    text_segments: list[dict[str, Any]] = []

    if include_text_track:
        for cap in captions:
            if not isinstance(cap, dict):
                continue
            parsed = _extract_caption_bounds(cap, fps=fps)
            if not parsed:
                continue
            s_sec, e_sec, t_text = parsed
            s_us = max(0, int(round(s_sec * 1_000_000)))
            d_us = max(100_000, int(round((e_sec - s_sec) * 1_000_000)))
            mat_id = str(uuid.uuid4()).upper()

            rich_content = {
                "styles": [
                    {
                        "fill": {
                            "alpha": 1.0,
                            "content": {
                                "render_type": "solid",
                                "solid": {"alpha": 1.0, "color": [1.0, 0.96, 0.78]},
                            },
                        },
                        "font": {"id": "", "path": ""},
                        "range": [0, len(t_text)],
                        "size": 7.5,
                        "strokes": [
                            {
                                "content": {"solid": {"alpha": 1.0, "color": [0.0, 0.0, 0.0]}},
                                "width": 0.08,
                            }
                        ],
                        "useLetterColor": True,
                    }
                ],
                "text": t_text,
            }

            text_materials.append(
                {
                    "id": mat_id,
                    "type": "subtitle",
                    "add_type": 2,
                    "alignment": 1,
                    "background_alpha": 0.0,
                    "background_color": "",
                    "content": json.dumps(rich_content, ensure_ascii=False),
                    "font_size": 7.5,
                    "global_alpha": 1.0,
                    "letter_spacing": 0.0,
                    "line_spacing": 0.05,
                    "text_alpha": 1.0,
                    "text_color": "#FFF5C7",
                    "text_size": 30,
                    "typesetting": 0,
                }
            )
            text_segments.append(
                {
                    "id": str(uuid.uuid4()).upper(),
                    "material_id": mat_id,
                    "source_timerange": None,
                    "target_timerange": {"start": s_us, "duration": d_us},
                    "clip": {
                        "alpha": 1.0,
                        "flip": {"horizontal": False, "vertical": False},
                        "rotation": 0.0,
                        "scale": {"x": 1.0, "y": 1.0},
                        "transform": {"x": 0.0, "y": -0.58},
                    },
                    "extra_material_refs": [],
                    "render_index": 14000,
                    "track_attribute": 0,
                    "track_render_index": 1,
                    "visible": True,
                }
            )

    tracks: list[dict[str, Any]] = [
        {
            "attribute": 0,
            "flag": 0,
            "id": str(uuid.uuid4()).upper(),
            "is_default_name": True,
            "name": "",
            "type": "video",
            "segments": [
                {
                    "id": str(uuid.uuid4()).upper(),
                    "material_id": video_mat_id,
                    "source_timerange": {"start": 0, "duration": dur_us},
                    "target_timerange": {"start": 0, "duration": dur_us},
                    "clip": {
                        "alpha": 1.0,
                        "flip": {"horizontal": False, "vertical": False},
                        "rotation": 0.0,
                        "scale": {"x": 1.0, "y": 1.0},
                        "transform": {"x": 0.0, "y": 0.0},
                    },
                    "extra_material_refs": [speed_mat_id, canvas_mat_id, sound_map_id],
                    "hdr_settings": {"intensity": 1.0, "mode": 1, "nits": 1000},
                    "render_index": 0,
                    "reverse": False,
                    "speed": 1.0,
                    "track_attribute": 0,
                    "track_render_index": 0,
                    "visible": True,
                    "volume": 1.0,
                }
            ],
        }
    ]

    if include_text_track and text_segments:
        tracks.append(
            {
                "attribute": 0,
                "flag": 0,
                "id": str(uuid.uuid4()).upper(),
                "is_default_name": True,
                "name": "",
                "type": "text",
                "segments": text_segments,
            }
        )

    return {
        "canvas_config": {"width": 1080, "height": 1920, "ratio": "9:16"},
        "color_space": 0,
        "config": {
            "adjust_max_index": 1,
            "attachment_info": [],
            "combination_max_index": 1,
            "export_range": None,
            "extract_audio_last_index": 1,
            "lyrics_recognition_id": "",
            "lyrics_sync": True,
            "maintrack_adsorb": True,
            "material_save_mode": 0,
            "original_sound_last_index": 1,
            "record_audio_last_index": 1,
            "sticker_max_index": 1,
            "subtitle_recognition_id": "",
            "subtitle_sync": True,
            "system_font_list": [],
            "video_mute": False,
            "zoom_info_params": None,
        },
        "cover": None,
        "create_time": now_sec,
        "duration": dur_us,
        "extra_info": None,
        "fps": fps,
        "free_render_index_mode_on": False,
        "group_container": None,
        "id": draft_id,
        "is_drop_frame_timecode": False,
        "keyframe_graph_list": [],
        "keyframes": {
            "adjusts": [],
            "audios": [],
            "effects": [],
            "filters": [],
            "handwrites": [],
            "stickers": [],
            "texts": [],
            "videos": [],
        },
        "last_modified_platform": platform_meta,
        "materials": {
            "ai_translates": [],
            "audio_balances": [],
            "audio_effects": [],
            "audio_fades": [],
            "audio_track_indexes": [],
            "audios": [],
            "beats": [],
            "canvases": [
                {
                    "album_image": "",
                    "blur": 0.0,
                    "color": "",
                    "id": canvas_mat_id,
                    "image": "",
                    "image_id": "",
                    "image_name": "",
                    "source_platform": 0,
                    "team_id": "",
                    "type": "canvas_color",
                }
            ],
            "chromas": [],
            "color_curves": [],
            "digital_humans": [],
            "drafts": [],
            "effects": [],
            "flowers": [],
            "green_screens": [],
            "handwrites": [],
            "hsl": [],
            "images": [],
            "log_color_wheels": [],
            "loudnesses": [],
            "manual_deformations": [],
            "masks": [],
            "material_animations": [],
            "material_colors": [],
            "multi_language_refs": [],
            "placeholders": [],
            "plugin_effects": [],
            "primary_color_wheels": [],
            "realtime_denoises": [],
            "shapes": [],
            "smart_crops": [],
            "smart_relights": [],
            "sound_channel_mappings": [
                {
                    "audio_channel_mapping": 0,
                    "id": sound_map_id,
                    "is_config_open": False,
                    "type": "",
                }
            ],
            "speeds": [
                {
                    "curve_speed": None,
                    "id": speed_mat_id,
                    "mode": 0,
                    "speed": 1.0,
                    "type": "speed",
                }
            ],
            "stickers": [],
            "tail_leaders": [],
            "text_templates": [],
            "texts": text_materials,
            "time_marks": [],
            "transitions": [],
            "video_effects": [],
            "video_trackings": [],
            "videos": [
                {
                    "audio_fade": None,
                    "category_id": "",
                    "category_name": "local",
                    "check_flag": 63487,
                    "crop": {
                        "lower_left_x": 0.0,
                        "lower_left_y": 1.0,
                        "lower_right_x": 1.0,
                        "lower_right_y": 1.0,
                        "upper_left_x": 0.0,
                        "upper_left_y": 0.0,
                        "upper_right_x": 1.0,
                        "upper_right_y": 0.0,
                    },
                    "crop_ratio": "free",
                    "crop_scale": 1.0,
                    "duration": dur_us,
                    "extra_type_option": 0,
                    "has_audio": True,
                    "height": 1920,
                    "id": video_mat_id,
                    "local_material_id": "",
                    "material_id": video_mat_id,
                    "material_name": video_filename,
                    "media_path": "",
                    "path": video_path_str,
                    "source_platform": 0,
                    "type": "video",
                    "width": 1080,
                }
            ],
            "vocal_beautifys": [],
            "vocal_separations": [],
        },
        "mutable_config": None,
        "name": draft_name,
        "new_version": "110.0.0",
        "platform": platform_meta,
        "relationships": [],
        "render_index_track_mode_on": False,
        "retouch_cover": None,
        "source": "default",
        "static_cover_image_path": "",
        "tracks": tracks,
        "update_time": now_sec,
        "version": 360000,
    }


def _build_draft_meta_info(
    *,
    draft_id: str,
    draft_name: str,
    target_draft_dir: Path | None,
    video_path_str: str,
    video_filename: str,
    video_size: int,
    dur_us: int,
    has_cover: bool,
    now_us: int,
) -> dict[str, Any]:
    fold_path = str(target_draft_dir) if target_draft_dir is not None else ""
    root_path = str(target_draft_dir.parent) if target_draft_dir is not None else ""
    now_sec = now_us // 1_000_000

    return {
        "cloud_package_completed_time": "",
        "draft_cloud_capcut_purchase_info": "",
        "draft_cloud_last_action_download": False,
        "draft_cloud_materials": [],
        "draft_cloud_purchase_info": "",
        "draft_cloud_template_id": "",
        "draft_cloud_tutorial_info": "",
        "draft_cloud_videocut_purchase_info": "",
        "draft_cover": "draft_cover.jpg" if has_cover else "",
        "draft_deeplink_url": "",
        "draft_enterprise_info": {
            "draft_enterprise_extra": "",
            "draft_enterprise_id": "",
            "draft_enterprise_name": "",
            "enterprise_material": [],
        },
        "draft_fold_path": fold_path,
        "draft_id": draft_id,
        "draft_is_ai_packaging_used": False,
        "draft_is_ai_shorts": False,
        "draft_is_article_video_draft": False,
        "draft_is_from_deeplink": "false",
        "draft_is_invisible": False,
        "draft_materials": [
            {
                "type": 0,
                "value": [
                    {
                        "create_time": now_sec,
                        "duration": dur_us,
                        "extra_info": video_filename,
                        "file_Path": video_path_str,
                        "height": 1920,
                        "id": str(uuid.uuid4()).upper(),
                        "import_time": now_sec,
                        "import_time_ms": now_us,
                        "metetype": "video",
                        "roughcut_time_range": {"duration": dur_us, "start": 0},
                        "type": 0,
                        "width": 1080,
                    }
                ],
            },
            {"type": 1, "value": []},
            {"type": 2, "value": []},
            {"type": 3, "value": []},
            {"type": 6, "value": []},
            {"type": 7, "value": []},
            {"type": 8, "value": []},
        ],
        "draft_materials_copied_info": [],
        "draft_name": draft_name,
        "draft_new_version": "",
        "draft_removable_storage_device": "",
        "draft_root_path": root_path,
        "draft_segment_extra_info": [],
        "draft_timeline_materials_size_": video_size,
        "draft_type": "",
        "tm_draft_cloud_completed": "",
        "tm_draft_cloud_modified": 0,
        "tm_draft_create": now_us,
        "tm_draft_modified": now_us,
        "tm_draft_removed": 0,
        "tm_duration": dur_us,
    }


def _build_import_guide_text(
    *,
    draft_name: str,
    video_filename: str,
    used_clean_source: bool,
    mode: str,
    local_draft_dir: str,
) -> str:
    source_desc = (
        "干净无硬烧花字底片（已附带可编辑文字字幕轨 + captions.srt）"
        if used_clean_source
        else "已渲染成片底片（为避免字幕重影，时间轴未重复叠加文字轨；已附带独立 captions.srt 字幕文件）"
    )
    status_line = (
        f"当前状态：已自动导入到本机剪映草稿箱 -> {local_draft_dir}\n"
        if mode == "local_imported"
        else "当前状态：ZIP 离线草稿包（解压后放入本机剪映草稿目录即可打开）\n"
    )
    return (
        f"BlackLive 剪映 Pro 草稿包说明\n"
        f"========================================\n"
        f"草稿名称：{draft_name}\n"
        f"视频素材：{video_filename}\n"
        f"底片类型：{source_desc}\n"
        f"{status_line}\n"
        f"【手动导入剪映 Pro 步骤】\n"
        f"1. 解压 ZIP，得到整个 `{draft_name}` 文件夹。\n"
        f"2. 将该文件夹复制到你的剪映 Pro 草稿根目录：\n"
        f"   - macOS：~/Movies/JianyingPro/User Data/Projects/com.lveditor.draft/\n"
        f"   - Windows：%LOCALAPPDATA%\\JianyingPro\\User Data\\Projects\\com.lveditor.draft\\\n"
        f"   （也可在剪映 Pro 设置 -> 全局设置 -> 草稿位置 查看或自定义目录）\n"
        f"3. 重新打开剪映 Pro，在首页草稿箱即可看到 `{draft_name}` 并继续精修。\n"
        f"4. 如遇新版本剪映提示素材路径重链接，点击「链接素材」选择本目录内的 `{video_filename}` 即可。\n\n"
        f"【独立字幕文件说明】\n"
        f"- 同目录的 `captions.srt` 为标准 UTF-8 字幕文件，可直接拖入剪映、Premiere、Final Cut Pro 或达芬奇使用。\n"
    )


def _allocate_unique_draft_dir(local_root: Path, base_name: str) -> tuple[str, Path]:
    """Allocate a non-existing draft directory inside local_root without overwriting user drafts."""
    candidate_name = base_name
    dest = local_root / candidate_name
    while dest.exists():
        candidate_name = f"{base_name}_{uuid.uuid4().hex[:4]}"
        dest = local_root / candidate_name
    return candidate_name, dest


def export_clip_to_jianying(
    clip: dict[str, Any],
    clips_dir: Path,
    exports_dir: Path,
    props_path: Path | str | None = None,
    auto_import_local: bool = True,
) -> dict[str, Any]:
    """Export a clip to a Jianying Pro draft (with optional one-click local import) plus ZIP & SRT.

    - Prefers cutting a clean 9:16 source video (no burned-in Remotion captions/hooks) from
      ``sourceVideoPath`` in the clip's ``props.json`` via ``run_ffmpeg_encode``.
    - Falls back to copying ``clips_dir/{clip_id}.mp4`` when the clean source is unavailable,
      omitting the editable text track to prevent double-subtitle ghosting while still exporting
      a clean UTF-8 ``.srt`` file.
    - When ``auto_import_local=True`` and a local Jianying Pro draft directory is detected,
      writes a non-overwriting draft folder directly into Jianying Pro's draft root with
      dynamically resolved target paths.
    """
    clips_dir = Path(clips_dir)
    exports_dir = Path(exports_dir)
    exports_dir.mkdir(parents=True, exist_ok=True)

    cid = str(clip["id"])
    safe_title = _safe_filename(str(clip.get("title") or cid), max_len=28)
    base_draft_name = f"BlackLive_{safe_title}_{cid}"

    resolved_props_path = _resolve_props_path(clip, clips_dir, props_path=props_path)
    props: dict[str, Any] = {}
    if resolved_props_path is not None:
        try:
            props = json.loads(resolved_props_path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Failed to parse props file %s: %s", resolved_props_path, exc)
            props = {}

    fps = max(1, int(props.get("fps") or 30))
    captions = clip.get("captions") or props.get("captions") or []
    dur_sec = float(clip.get("duration_sec") or 0.0)
    if dur_sec <= 0.0 and props.get("durationInFrames"):
        dur_sec = float(props["durationInFrames"]) / fps
    dur_us = max(1_000_000, int(round((dur_sec or 30.0) * 1_000_000)))

    stage_dir = exports_dir / f"jianying_{cid}"
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True, exist_ok=True)

    # 1. Extract clean 9:16 video without burned-in subtitles, or fall back to rendered clip
    clean_mp4_name = f"clean_{cid}.mp4"
    clean_mp4_path = stage_dir / clean_mp4_name
    used_clean_source = _extract_clean_vertical_video(props, clip, clean_mp4_path)

    if used_clean_source:
        mp4_name = clean_mp4_name
        staged_mp4 = clean_mp4_path
    else:
        mp4_name = f"{cid}.mp4"
        staged_mp4 = stage_dir / mp4_name
        src_clip_mp4 = clips_dir / f"{cid}.mp4"
        if src_clip_mp4.is_file():
            shutil.copy2(src_clip_mp4, staged_mp4)

    video_size = staged_mp4.stat().st_size if staged_mp4.is_file() else 0

    # Optional cover image from clip poster
    has_cover = False
    src_poster = clips_dir / f"{cid}.jpg"
    staged_cover = stage_dir / "draft_cover.jpg"
    if src_poster.is_file():
        shutil.copy2(src_poster, staged_cover)
        has_cover = True

    # 2. Always generate standard UTF-8 SRT subtitle file (in draft dir and exports_dir)
    srt_text = build_srt_content(captions, fps=fps)
    staged_srt = stage_dir / "captions.srt"
    staged_srt.write_text(srt_text, encoding="utf-8")

    srt_path = exports_dir / f"jianying_{cid}.srt"
    srt_path.write_text(srt_text, encoding="utf-8")

    # 3. Determine local Jianying Pro import target (never overwrite existing drafts)
    local_root = detect_jianying_draft_root() if auto_import_local else None
    draft_id = str(uuid.uuid4()).upper()
    now_us = int(time.time() * 1_000_000)
    now_sec = now_us // 1_000_000

    draft_name = base_draft_name
    local_draft_dir_path: Path | None = None
    mode = "zip_download"

    if local_root is not None:
        draft_name, local_draft_dir_path = _allocate_unique_draft_dir(local_root, base_draft_name)
        mode = "local_imported"

    # 4. Write portable ZIP-ready draft files into staging (never hardcoding server temp paths!)
    portable_video_path = f"{JIANYING_DRAFT_PATH_PLACEHOLDER}/{mp4_name}"
    portable_content = _build_draft_content(
        draft_id=draft_id,
        draft_name=draft_name,
        video_path_str=portable_video_path,
        video_filename=mp4_name,
        dur_us=dur_us,
        fps=fps,
        captions=captions,
        include_text_track=used_clean_source,
        now_sec=now_sec,
    )
    portable_meta = _build_draft_meta_info(
        draft_id=draft_id,
        draft_name=draft_name,
        target_draft_dir=None,
        video_path_str=portable_video_path,
        video_filename=mp4_name,
        video_size=video_size,
        dur_us=dur_us,
        has_cover=has_cover,
        now_us=now_us,
    )

    content_json_portable = json.dumps(portable_content, ensure_ascii=False, indent=2)
    (stage_dir / "draft_content.json").write_text(content_json_portable, encoding="utf-8")
    (stage_dir / "draft_info.json").write_text(content_json_portable, encoding="utf-8")
    (stage_dir / "draft_meta_info.json").write_text(
        json.dumps(portable_meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (stage_dir / "template.tmp").write_text("{}", encoding="utf-8")
    (stage_dir / "导入剪映说明.txt").write_text(
        _build_import_guide_text(
            draft_name=draft_name,
            video_filename=mp4_name,
            used_clean_source=used_clean_source,
            mode="zip_download",
            local_draft_dir="",
        ),
        encoding="utf-8",
    )

    zip_path = exports_dir / f"jianying_{cid}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in sorted(stage_dir.iterdir()):
            if item.is_file():
                zf.write(item, arcname=f"{draft_name}/{item.name}")

    # 5. If local Jianying Pro draft root was detected, write dynamically resolved draft directly into it
    local_draft_dir_str = ""
    if local_draft_dir_path is not None:
        local_draft_dir_path.mkdir(parents=True, exist_ok=False)
        if staged_mp4.is_file():
            shutil.copy2(staged_mp4, local_draft_dir_path / mp4_name)
        if has_cover and staged_cover.is_file():
            shutil.copy2(staged_cover, local_draft_dir_path / "draft_cover.jpg")
        shutil.copy2(staged_srt, local_draft_dir_path / "captions.srt")
        (local_draft_dir_path / "template.tmp").write_text("{}", encoding="utf-8")

        local_video_path = str(local_draft_dir_path / mp4_name)
        local_content = _build_draft_content(
            draft_id=draft_id,
            draft_name=draft_name,
            video_path_str=local_video_path,
            video_filename=mp4_name,
            dur_us=dur_us,
            fps=fps,
            captions=captions,
            include_text_track=used_clean_source,
            now_sec=now_sec,
        )
        local_meta = _build_draft_meta_info(
            draft_id=draft_id,
            draft_name=draft_name,
            target_draft_dir=local_draft_dir_path,
            video_path_str=local_video_path,
            video_filename=mp4_name,
            video_size=video_size,
            dur_us=dur_us,
            has_cover=has_cover,
            now_us=now_us,
        )
        local_content_json = json.dumps(local_content, ensure_ascii=False, indent=2)
        (local_draft_dir_path / "draft_content.json").write_text(local_content_json, encoding="utf-8")
        (local_draft_dir_path / "draft_info.json").write_text(local_content_json, encoding="utf-8")
        (local_draft_dir_path / "draft_meta_info.json").write_text(
            json.dumps(local_meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        local_draft_dir_str = str(local_draft_dir_path)
        (local_draft_dir_path / "导入剪映说明.txt").write_text(
            _build_import_guide_text(
                draft_name=draft_name,
                video_filename=mp4_name,
                used_clean_source=used_clean_source,
                mode="local_imported",
                local_draft_dir=local_draft_dir_str,
            ),
            encoding="utf-8",
        )

    message = (
        "已一键导入本地剪映草稿箱，直接打开剪映 Pro 即可编辑"
        if mode == "local_imported"
        else "未检测到本机剪映草稿目录，已打包为草稿 ZIP 与纯净 SRT 字幕供下载导入"
    )

    return {
        "clip_id": cid,
        "mode": mode,
        "draft_name": draft_name,
        "local_draft_dir": local_draft_dir_str,
        "zip_url": f"/media/exports/{zip_path.name}",
        "srt_url": f"/media/exports/{srt_path.name}",
        "used_clean_source": used_clean_source,
        "message": message,
    }


def build_jianying_draft_zip(
    clip: dict[str, Any],
    clips_dir: Path,
    exports_dir: Path,
) -> Path:
    """Backward-compatible helper returning the exported Jianying Pro draft ZIP path."""
    cid = str(clip["id"])
    export_clip_to_jianying(
        clip,
        clips_dir,
        exports_dir,
        props_path=None,
        auto_import_local=False,
    )
    return Path(exports_dir) / f"jianying_{cid}.zip"
