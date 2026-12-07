#!/usr/bin/env python3
"""Zero-dependency Qianchuan compliance scanner & 4D clip scorer (stdlib only).

Extracted from BlackLive backend/vision.py so WorkBuddy experts can run full
Qianchuan prohibited-word audits and 4-dimension scoring on any Win/Mac machine
with stock python3 and zero third-party packages.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

QIANCHUAN_PROHIBITED_WORDS: list[str] = [
    "全网最低", "史上最低", "全网首发", "销量第一", "假一赔十", "秒杀全网",
    "史无前例", "绝无仅有", "永不褪色", "永不起球", "零瑕疵", "国家级",
    "百分百", "100%", "第一", "唯一", "顶级", "极致", "绝对", "永久",
    "根治", "特效", "独家", "必买", "最",
]

SAFE_REPLACEMENTS: list[tuple[str, str]] = [
    ("全网最低", "源头直降"),
    ("史上最低", "少见好价"),
    ("全网首发", "新品首发"),
    ("销量第一", "热卖爆款"),
    ("假一赔十", "品质保障"),
    ("秒杀全网", "限时补贴"),
    ("史无前例", "少见重工"),
    ("绝无仅有", "少见好款"),
    ("永不褪色", "固色耐洗"),
    ("永不起球", "不易起球"),
    ("零瑕疵", "严选品控"),
    ("国家级", "高标准"),
    ("百分百", "纯"),
    ("100%", "纯"),
    ("第一", "头排"),
    ("唯一", "难得"),
    ("顶级", "高定"),
    ("极致", "细腻"),
    ("绝对", "真正"),
    ("永久", "耐穿"),
    ("根治", "改善"),
    ("特效", "实测"),
    ("独家", "专享"),
    ("必买", "闭眼入"),
    ("最", "超"),
]

SAFE_REPLACEMENT_MAP: dict[str, str] = dict(SAFE_REPLACEMENTS)

_PROOF_KEYWORDS = (
    "泼", "油", "防污", "奇迹", "实测", "克", "g", "微米", "山羊绒",
    "鹅绒", "充绒", "不扎", "显瘦", "压褶", "磁吸", "补贴", "专柜", "面料",
    "对比", "测试", "细节", "工艺", "版型", "高定", "防风", "防水", "透气",
    "起球", "褪色", "尺码", "微胖", "显高", "质感", "源头", "工厂", "直发",
    "价格", "元", "块", "参数", "功率", "材质", "成分", "质保", "检测",
    "转速", "续航", "容量", "保温", "锁温", "负离子", "内胆", "防漏", "低噪",
)
_URGE_ONLY_KEYWORDS = ("别拍了", "卖光", "售罄", "断码", "改拍", "拍蓝白", "只剩几百件", "少量库存")
_HOOK_CONTRAST_KEYWORDS = ("？", "?", "别", "为什么", "显瘦", "不扎", "专柜", "实测", "对比", "千万", "后悔")
_GREETING_KEYWORDS = ("欢迎", "点点赞", "关注一下", "点点关注", "新进直播间")
_AI_SLOP_KEYWORDS = ("赋能", "闭环", "矩阵", "匠心臻品")
_CTA_KEYWORDS = (
    "小黄车", "下方", "链接", "领券", "补贴", "运费险", "无理由", "试穿",
    "直播间", "现货", "直发", "拍", "入手", "下单", "价格", "价", "券",
)
_NUMBER_UNIT_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:g|G|克|%|元|块|斤|微米|支|朵|绒|倍|cm|CM|天|件|ml|ML|L|W|w|dB|转|小时)"
)


def scan_risk_words(text: str, extra_words: list[str] | None = None) -> list[str]:
    """Return all matched Qianchuan prohibited words in priority order (longest phrases first)."""
    if not text:
        return []
    words = list(dict.fromkeys(QIANCHUAN_PROHIBITED_WORDS + (extra_words or [])))
    return [w for w in words if w and w in text]


def sanitize_risk_words(text: str, extra_replacements: list[tuple[str, str]] | None = None) -> str:
    """Replace Qianchuan prohibited/extreme words with compliant ad copy."""
    if not text:
        return ""
    out = text
    if extra_replacements:
        for src, tgt in sorted(extra_replacements, key=lambda item: len(item[0]), reverse=True):
            if src:
                out = out.replace(src, tgt)
    for bad, good in SAFE_REPLACEMENTS:
        out = out.replace(bad, good)
    return out


def build_replacement_table(text: str) -> list[dict[str, Any]]:
    """Scan text non-overlappingly (longest phrase first) and return replacement entries."""
    if not text:
        return []
    remaining = text
    rows: list[dict[str, Any]] = []
    for bad, good in SAFE_REPLACEMENTS:
        cnt = remaining.count(bad)
        if cnt > 0:
            rows.append({"word": bad, "replacement": good, "count": cnt})
            remaining = remaining.replace(bad, "")
    return rows


def _blend_dim(rule_val: int, llm_dims: dict[str, Any] | None, key: str) -> int:
    if isinstance(llm_dims, dict) and key in llm_dims and llm_dims[key] is not None:
        try:
            llm_v = max(1, min(10, int(round(float(llm_dims[key])))))
            return max(1, min(10, int(round(rule_val * 0.55 + llm_v * 0.45))))
        except Exception:
            pass
    return max(1, min(10, rule_val))


def evaluate_qianchuan_clip(
    duration_sec: float,
    title: str,
    hook_text: str,
    selling_angle: str,
    captions_text: str = "",
    risk_words: list[str] | None = None,
    llm_score: int | None = None,
    cta_text: str = "",
    vision_mode: str = "single_face_ready",
    captions: list[dict[str, Any]] | None = None,
    llm_dims: dict[str, Any] | None = None,
    llm_bottleneck: str = "",
) -> dict[str, Any]:
    """Evaluate clip on 4 Qianchuan dimensions (1-10) + overall score (58-98) + bottleneck + stage_hint."""
    hook = (hook_text or "").strip()
    joined = f"{title} {hook} {selling_angle} {captions_text}"
    cap_list = [
        str(c.get("text") or "").strip()
        for c in (captions or [])
        if isinstance(c, dict) and str(c.get("text") or "").strip()
    ]
    if not captions_text and cap_list:
        captions_text = " ".join(cap_list)
        joined = f"{title} {hook} {selling_angle} {captions_text}"

    # 1. hook_3s (1-10)
    hook_rule = 5
    if 6 <= len(hook) <= 20:
        hook_rule += 2
    elif len(hook) >= 4:
        hook_rule += 1
    if any(kw in hook for kw in _HOOK_CONTRAST_KEYWORDS) or re.search(r"\d+", hook):
        hook_rule += 2
    opening_txt = " ".join(cap_list[:2]) if cap_list else captions_text[:40]
    if any(kw in opening_txt for kw in _URGE_ONLY_KEYWORDS) or any(kw in opening_txt for kw in _GREETING_KEYWORDS):
        hook_rule -= 2
    if any(kw in f"{title} {hook}" for kw in _URGE_ONLY_KEYWORDS):
        hook_rule -= 2
    if hook_rule < 9 and any(kw in hook for kw in ("实拍", "对比", "显瘦", "不扎", "专柜")):
        hook_rule += 1
    hook_3s = _blend_dim(hook_rule, llm_dims, "hook_3s")

    # 2. proof (1-10)
    proof_hits = sum(1 for kw in _PROOF_KEYWORDS if kw in joined)
    num_unit_hits = len(_NUMBER_UNIT_RE.findall(joined))
    proof_rule = 4 + min(4, proof_hits) + min(2, num_unit_hits)
    if proof_hits == 0 and num_unit_hits == 0:
        proof_rule = 4
    proof = _blend_dim(proof_rule, llm_dims, "proof")

    # 3. human_feel (1-10)
    human_base_map = {
        "single_face_ready": 9,
        "product_closeup": 7,
        "multi_person": 6,
        "blocked": 2,
    }
    human_rule = human_base_map.get(vision_mode or "single_face_ready", 7)
    if proof_hits == 0 and any(kw in joined for kw in _URGE_ONLY_KEYWORDS):
        human_rule -= 3
    if any(kw in joined for kw in _AI_SLOP_KEYWORDS):
        human_rule -= 2
    human_feel = _blend_dim(human_rule, llm_dims, "human_feel")

    # 4. cta_clarity (1-10)
    if cap_list:
        tail_count = max(1, int(round(len(cap_list) * 0.4)))
        tail_txt = " ".join(cap_list[-tail_count:])
    else:
        tail_txt = captions_text[len(captions_text) // 2 :] if captions_text else ""
    cta_blob = f"{tail_txt} {cta_text or ''}"
    cta_hits = sum(1 for kw in _CTA_KEYWORDS if kw in cta_blob)
    cta_rule = 4 + min(5, cta_hits * 2)
    if cta_text and len(cta_text.strip()) >= 4:
        cta_rule = max(cta_rule, 7) if cta_hits >= 1 else cta_rule
    if cta_hits == 0:
        cta_rule = 4
    cta_clarity = _blend_dim(cta_rule, llm_dims, "cta_clarity")

    # Weighted 4D -> 58..96
    weighted_10 = hook_3s * 0.30 + proof * 0.30 + human_feel * 0.20 + cta_clarity * 0.20
    score = 58.0 + (weighted_10 - 1.0) * (38.0 / 9.0)

    # Duration adjustment
    if 30.0 <= duration_sec <= 52.0:
        score += 4.0
    elif 18.0 <= duration_sec < 30.0:
        score += 2.0
    elif duration_sec < 16.0:
        score -= 10.0
    elif duration_sec > 60.0:
        score -= 5.0

    # Light LLM score blend if provided
    if llm_score is not None:
        try:
            score = score * 0.85 + max(60.0, min(98.0, float(llm_score))) * 0.15
        except Exception:
            pass

    if risk_words:
        score -= 8.0
    else:
        score += 2.0

    if vision_mode == "blocked":
        score -= 12.0

    final_score = max(58, min(98, int(round(score))))

    # Stage hint
    if 30.0 <= duration_sec <= 55.0:
        stage_hint = "30-50s 挂车直投"
    elif 18.0 <= duration_sec < 30.0:
        stage_hint = "18-30s 进直播间引流"
    elif duration_sec < 18.0:
        stage_hint = "偏短(<18s)转化不充分"
    else:
        stage_hint = "偏长(>55s)完播承压"

    # Bottleneck (<=28 chars)
    dim_map = {
        "hook_3s": hook_3s,
        "proof": proof,
        "human_feel": human_feel,
        "cta_clarity": cta_clarity,
    }
    min_key = min(dim_map, key=lambda k: dim_map[k])
    min_val = dim_map[min_key]
    clean_llm_bn = sanitize_risk_words((llm_bottleneck or "").strip())[:28]

    if risk_words:
        bottleneck = f"含千川违禁词({'、'.join(risk_words[:2])})，先点换合规词"[:28]
    elif vision_mode == "blocked":
        bottleneck = "画面偏暗或异常，建议重新裁切区间"
    elif min_val <= 6:
        if clean_llm_bn:
            bottleneck = clean_llm_bn
        else:
            default_bn = {
                "hook_3s": "前3秒钩子偏平，建议精修顶部大字抓痛点",
                "proof": "卖点实证偏少，建议角标补具体参数或对比",
                "human_feel": "真人讲解感偏弱或偏报库存，慎投冷启动",
                "cta_clarity": "结尾缺转化引导，建议补价格或小黄车行动条",
            }
            bottleneck = default_bn[min_key]
    elif min_val >= 8:
        bottleneck = "四维均衡，适合直接进冷启动赛马"
    else:
        bottleneck = clean_llm_bn or "整体可用，可微调前3秒大字拉高点击率"

    return {
        "score": final_score,
        "hook_3s": hook_3s,
        "proof": proof,
        "human_feel": human_feel,
        "cta_clarity": cta_clarity,
        "bottleneck": bottleneck[:28],
        "stage_hint": stage_hint,
    }


def _load_segments_from_transcript(transcript_path: Path) -> list[dict[str, Any]]:
    raw = json.loads(transcript_path.read_text(encoding="utf-8-sig"))
    if isinstance(raw, dict):
        segs = raw.get("segments") or raw.get("captions") or []
    elif isinstance(raw, list):
        segs = raw
    else:
        segs = []
    out: list[dict[str, Any]] = []
    for seg in segs:
        if not isinstance(seg, dict):
            continue
        txt = str(seg.get("text") or "").strip()
        if not txt:
            continue
        start = float(seg.get("start", seg.get("start_sec", 0.0)))
        end = float(seg.get("end", seg.get("end_sec", start + 2.0)))
        out.append({"start": start, "end": end, "text": txt})
    return out


def _slice_captions(segments: list[dict[str, Any]], start: float, end: float) -> list[dict[str, Any]]:
    matched: list[dict[str, Any]] = []
    for seg in segments:
        s = float(seg["start"])
        e = float(seg["end"])
        if e <= start or s >= end:
            continue
        rel_s = round(max(0.0, s - start), 2)
        rel_e = round(max(rel_s + 0.1, min(end, e) - start), 2)
        matched.append({"start_sec": rel_s, "end_sec": rel_e, "text": seg["text"]})
    return matched


def _scan_file(file_path: Path, sanitize: bool = False) -> dict[str, Any]:
    raw_text = file_path.read_text(encoding="utf-8-sig")
    if file_path.suffix.lower() != ".json":
        risk_words = scan_risk_words(raw_text)
        replacements = build_replacement_table(raw_text)
        res: dict[str, Any] = {
            "source": str(file_path),
            "mode": "text",
            "total_prohibited_rules": len(QIANCHUAN_PROHIBITED_WORDS),
            "risk_count": len(risk_words),
            "risk_words": risk_words,
            "replacements": replacements,
            "cleaned_text": sanitize_risk_words(raw_text),
        }
        return res

    data = json.loads(raw_text)
    hits: list[dict[str, Any]] = []
    all_text_parts: list[str] = []

    if isinstance(data, dict) and isinstance(data.get("segments"), list):
        for idx, seg in enumerate(data["segments"], start=1):
            if not isinstance(seg, dict):
                continue
            txt = str(seg.get("text") or "")
            all_text_parts.append(txt)
            rw = scan_risk_words(txt)
            if rw:
                hits.append(
                    {
                        "index": seg.get("id", idx),
                        "start": seg.get("start"),
                        "end": seg.get("end"),
                        "text": txt,
                        "risk_words": rw,
                        "replacements": build_replacement_table(txt),
                        "cleaned_text": sanitize_risk_words(txt),
                    }
                )
            if sanitize and txt:
                seg["text"] = sanitize_risk_words(txt)
        mode = "transcript"
    else:
        clips = data.get("clips") if isinstance(data, dict) else (data if isinstance(data, list) else [])
        for idx, clip in enumerate(clips or [], start=1):
            if not isinstance(clip, dict):
                continue
            fields = [
                str(clip.get("title") or ""),
                str(clip.get("hook_text") or ""),
                str(clip.get("badge_text") or ""),
                str(clip.get("cta_text") or ""),
                str(clip.get("selling_angle") or ""),
                " ".join(str(t) for t in (clip.get("ad_titles") or [])),
                " ".join(str(c.get("text") or "") for c in (clip.get("captions") or []) if isinstance(c, dict)),
            ]
            blob = " ".join(p for p in fields if p)
            all_text_parts.append(blob)
            rw = scan_risk_words(blob)
            if rw:
                hits.append(
                    {
                        "index": clip.get("id", idx),
                        "title": clip.get("title", f"切片 #{idx}"),
                        "risk_words": rw,
                        "replacements": build_replacement_table(blob),
                    }
                )
            if sanitize:
                for key in ("title", "hook_text", "badge_text", "cta_text", "selling_angle"):
                    if isinstance(clip.get(key), str):
                        clip[key] = sanitize_risk_words(clip[key])
                if isinstance(clip.get("ad_titles"), list):
                    clip["ad_titles"] = [sanitize_risk_words(str(t)) for t in clip["ad_titles"]]
                if isinstance(clip.get("captions"), list):
                    for cap in clip["captions"]:
                        if isinstance(cap, dict) and isinstance(cap.get("text"), str):
                            cap["text"] = sanitize_risk_words(cap["text"])
        mode = "clips_plan"

    joined = "\n".join(all_text_parts)
    all_risks = scan_risk_words(joined)
    result: dict[str, Any] = {
        "source": str(file_path),
        "mode": mode,
        "total_prohibited_rules": len(QIANCHUAN_PROHIBITED_WORDS),
        "risk_count": len(all_risks),
        "risk_words": all_risks,
        "replacements": build_replacement_table(joined),
        "hit_items": len(hits),
        "hits": hits,
    }
    if sanitize:
        result["sanitized_data"] = data
    return result


def score_plan(
    raw_plan: Any,
    transcript_segments: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Score every clip in a clips_plan structure and return enhanced payload + summary."""
    if isinstance(raw_plan, list):
        clips_in = raw_plan
        envelope: dict[str, Any] = {"clips": []}
    elif isinstance(raw_plan, dict):
        clips_in = raw_plan.get("clips") or []
        envelope = {k: v for k, v in raw_plan.items() if k != "clips"}
        envelope["clips"] = []
    else:
        raise ValueError("clips_plan JSON 必须为包含 clips 数组的对象，或直接为切片数组")

    enhanced_clips: list[dict[str, Any]] = []
    total_score = 0
    risk_clip_count = 0
    ready_count = 0

    for idx, raw_clip in enumerate(clips_in, start=1):
        if not isinstance(raw_clip, dict):
            continue
        clip = dict(raw_clip)
        start = float(clip.get("start", clip.get("start_sec", 0.0)))
        end = float(clip.get("end", clip.get("end_sec", start)))
        duration_sec = round(float(clip.get("duration_sec") or max(0.0, end - start)), 1)

        title = str(clip.get("title") or f"精选切片 #{idx}").strip()
        hook_text = str(clip.get("hook_text") or "").strip()
        badge_text = str(clip.get("badge_text") or "").strip()
        cta_text = str(clip.get("cta_text") or "").strip()
        selling_angle = str(clip.get("selling_angle") or "").strip()
        vision_mode = str(clip.get("vision_mode") or "single_face_ready").strip()

        captions = clip.get("captions")
        if (not captions) and transcript_segments and end > start:
            captions = _slice_captions(transcript_segments, start, end)
            if captions:
                clip["captions"] = captions

        captions_text = str(clip.get("captions_text") or "").strip()
        if not captions_text and isinstance(captions, list):
            captions_text = " ".join(
                str(c.get("text") or "").strip()
                for c in captions
                if isinstance(c, dict) and str(c.get("text") or "").strip()
            )

        ad_titles_blob = " ".join(str(t) for t in (clip.get("ad_titles") or []))
        audit_blob = " ".join(
            part for part in (title, hook_text, badge_text, cta_text, selling_angle, ad_titles_blob, captions_text) if part
        )
        risk_words = scan_risk_words(audit_blob)
        risk_replacements = build_replacement_table(audit_blob)

        existing_dims = clip.get("score_dims") if isinstance(clip.get("score_dims"), dict) else None
        existing_llm_score = clip.get("llm_score")
        ev = evaluate_qianchuan_clip(
            duration_sec=duration_sec,
            title=title,
            hook_text=hook_text,
            selling_angle=selling_angle,
            captions_text=captions_text,
            risk_words=risk_words,
            llm_score=existing_llm_score,
            cta_text=cta_text,
            vision_mode=vision_mode,
            captions=captions if isinstance(captions, list) else None,
            llm_dims=existing_dims,
            llm_bottleneck=str(clip.get("bottleneck") or ""),
        )

        clip["id"] = clip.get("id", idx)
        clip["title"] = title
        clip["start"] = round(start, 2)
        clip["end"] = round(end, 2)
        clip["duration_sec"] = duration_sec
        clip["score"] = ev["score"]
        clip["hook_3s"] = ev["hook_3s"]
        clip["proof"] = ev["proof"]
        clip["human_feel"] = ev["human_feel"]
        clip["cta_clarity"] = ev["cta_clarity"]
        clip["score_dims"] = {
            "hook_3s": ev["hook_3s"],
            "proof": ev["proof"],
            "human_feel": ev["human_feel"],
            "cta_clarity": ev["cta_clarity"],
        }
        clip["stage_hint"] = ev["stage_hint"]
        clip["bottleneck"] = ev["bottleneck"]
        clip["risk_words"] = risk_words
        clip["risk_replacements"] = risk_replacements

        enhanced_clips.append(clip)
        total_score += ev["score"]
        if risk_words:
            risk_clip_count += 1
        elif ev["score"] >= 80:
            ready_count += 1

    envelope["clips"] = enhanced_clips
    envelope["summary"] = {
        "clip_count": len(enhanced_clips),
        "avg_score": round(total_score / len(enhanced_clips), 1) if enhanced_clips else 0.0,
        "clips_with_risk_words": risk_clip_count,
        "cold_start_ready_count": ready_count,
    }
    return envelope


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Zero-dependency Qianchuan prohibited-word scanner & 4D clip scorer."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan", help="Scan text or JSON/subtitle file for 25 Qianchuan prohibited words")
    src_group = p_scan.add_mutually_exclusive_group(required=True)
    src_group.add_argument("--text", help="Inline text string to scan")
    src_group.add_argument("--file", type=Path, help="Path to JSON (transcript/plan) or text/SRT file")
    p_scan.add_argument("--sanitize", action="store_true", help="Include sanitized copy (and save sanitized JSON with --out)")
    p_scan.add_argument("--out", type=Path, default=None, help="Optional output JSON path")

    p_score = sub.add_parser("score", help="Score candidate clips in clips_plan.json on 4 Qianchuan dimensions")
    p_score.add_argument("--plan", type=Path, required=True, help="Input clips_plan.json")
    p_score.add_argument("--transcript", type=Path, default=None, help="Optional transcript.json to auto-slice clip captions")
    p_score.add_argument("--out", type=Path, default=None, help="Optional path to write enhanced clips_plan.json")

    args = parser.parse_args(argv)

    if args.cmd == "scan":
        if args.text is not None:
            risk_words = scan_risk_words(args.text)
            result: dict[str, Any] = {
                "mode": "text",
                "total_prohibited_rules": len(QIANCHUAN_PROHIBITED_WORDS),
                "risk_count": len(risk_words),
                "risk_words": risk_words,
                "replacements": build_replacement_table(args.text),
                "cleaned_text": sanitize_risk_words(args.text),
            }
        else:
            if not args.file.is_file():
                print(f"错误: 文件不存在: {args.file}", file=sys.stderr)
                return 2
            result = _scan_file(args.file, sanitize=args.sanitize)

        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            to_write = result["sanitized_data"] if (args.sanitize and "sanitized_data" in result) else result
            args.out.write_text(json.dumps(to_write, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        output_payload = {k: v for k, v in result.items() if k != "sanitized_data"}
        print(json.dumps(output_payload, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "score":
        if not args.plan.is_file():
            print(f"错误: 方案文件不存在: {args.plan}", file=sys.stderr)
            return 2
        raw_plan = json.loads(args.plan.read_text(encoding="utf-8-sig"))
        segments: list[dict[str, Any]] | None = None
        if args.transcript is not None:
            if not args.transcript.is_file():
                print(f"错误: 转写文件不存在: {args.transcript}", file=sys.stderr)
                return 2
            segments = _load_segments_from_transcript(args.transcript)

        scored = score_plan(raw_plan, transcript_segments=segments)
        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(scored, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(scored, ensure_ascii=False, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
