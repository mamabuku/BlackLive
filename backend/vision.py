"""OpenCV 2fps vision gate & Qianchuan prohibited words scanner."""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np

try:
    from opencc import OpenCC
    _T2S = OpenCC("t2s")
except Exception:  # pragma: no cover
    _T2S = None

QIANCHUAN_PROHIBITED_WORDS = [
    "全网最低", "史上最低", "全网首发", "销量第一", "假一赔十", "秒杀全网",
    "史无前例", "绝无仅有", "永不褪色", "永不起球", "零瑕疵", "国家级",
    "百分百", "100%", "第一", "唯一", "顶级", "极致", "绝对", "永久",
    "根治", "特效", "独家", "必买", "最",
]

_SAFE_REPLACEMENTS: list[tuple[str, str]] = [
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


def sanitize_risk_words(text: str) -> str:
    """Replace Qianchuan prohibited/extreme words and user-defined risk words with compliant copy."""
    if not text:
        return ""
    out = text
    for src, tgt in _load_dynamic_lexicon("typo"):
        if src and tgt:
            out = out.replace(src, tgt)
    for src, tgt in sorted(_load_dynamic_lexicon("risk_word"), key=lambda item: len(item[0]), reverse=True):
        if src:
            out = out.replace(src, tgt if tgt else "")
    for bad, good in _SAFE_REPLACEMENTS:
        out = out.replace(bad, good)
    return out


def auto_match_product_id(text: str, products: list[dict]) -> str:
    """Match clip text against products using >=2 distinct dynamic keyword hits; return '' if uncertain."""
    if not text or not products:
        return ""
    best_id = ""
    best_hits = 0
    for prod in products:
        pid = str(prod.get("id") or "")
        if not pid:
            continue
        blob = " ".join(
            [
                str(prod.get("spu_code") or ""),
                str(prod.get("name") or ""),
                str(prod.get("category") or ""),
                str(prod.get("selling_points") or ""),
            ]
        )
        tokens: set[str] = set()
        for part in re.split(r"[\s·,，。/|、：:()（）\-]+", blob):
            part = part.strip()
            if len(part) >= 2 and not part.startswith(("示例", "商品", "SPU")):
                tokens.add(part)
        for num_tok in re.findall(r"\d+(?:\.\d+)?(?:[a-zA-Zμ]+|[克转小时年天mlLMgW]+)?", blob):
            if len(num_tok) >= 2:
                tokens.add(num_tok)
        for seg in re.findall(r"[\u4e00-\u9fff]{2,}", blob):
            if len(seg) <= 6:
                tokens.add(seg)
            else:
                for i in range(0, len(seg) - 1):
                    tokens.add(seg[i : i + 2])
                    if i <= len(seg) - 3:
                        tokens.add(seg[i : i + 3])

        hits = sum(1 for tok in tokens if tok and tok in text)
        if hits >= 2 and hits > best_hits:
            best_hits = hits
            best_id = pid
    return best_id

_FACE_CASCADE = None
if hasattr(cv2, "CascadeClassifier") and hasattr(cv2, "data"):
    _FACE_CASCADE = cv2.CascadeClassifier(
        cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    )


_LEXICON_CACHE: dict[tuple[str, str], tuple[float, list[tuple[str, str]]]] = {}
_LEXICON_TTL_SEC = 30.0


def invalidate_lexicon_cache() -> None:
    """Clear in-memory lexicon cache after lexicon mutations."""
    _LEXICON_CACHE.clear()


def _load_dynamic_lexicon(kind: str) -> list[tuple[str, str]]:
    try:
        import db as db_mod

        cache_key = (str(db_mod.DB_PATH), kind)
        now = time.monotonic()
        cached = _LEXICON_CACHE.get(cache_key)
        if cached and (now - cached[0]) < _LEXICON_TTL_SEC:
            return cached[1]

        conn = db_mod.get_conn()
        try:
            rows = conn.execute(
                "SELECT source_term, target_term FROM lexicon WHERE kind = ?", (kind,)
            ).fetchall()
            items = [(str(r["source_term"]), str(r["target_term"] or "")) for r in rows if r["source_term"]]
            _LEXICON_CACHE[cache_key] = (now, items)
            return items
        finally:
            conn.close()
    except Exception:
        return []


def scan_risk_words(text: str) -> list[str]:
    if not text:
        return []
    dynamic = [src for src, _ in _load_dynamic_lexicon("risk_word")]
    words = list(dict.fromkeys(QIANCHUAN_PROHIBITED_WORDS + dynamic))
    return [w for w in words if w in text]


def to_simplified_chinese(text: str) -> str:
    if not text:
        return ""
    return _T2S.convert(text) if _T2S is not None else text


def apply_dynamic_typos(text: str) -> str:
    if not text:
        return ""
    text = to_simplified_chinese(text)
    for src, tgt in _load_dynamic_lexicon("typo"):
        if src and tgt:
            text = text.replace(src, tgt)
    return text


def analyze_clip_vision(video_path: Path) -> str:
    """Sample at 2fps and return vision_mode: single_face_ready | multi_person | product_closeup | blocked."""
    if not video_path.exists():
        return "single_face_ready"

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return "blocked"

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    duration_ms = int((total_frames / fps) * 1000) if fps > 0 else 0

    step_ms = 500
    cur_ms = 0
    sampled = 0
    face_counts: list[int] = []
    dark_frames = 0

    while cur_ms <= duration_ms and sampled < 20:
        cap.set(cv2.CAP_PROP_POS_MSEC, float(cur_ms))
        ok, frame = cap.read()
        if not ok or frame is None:
            break
        sampled += 1
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        mean_luma = float(np.mean(gray))
        if mean_luma < 12.0:
            dark_frames += 1

        if _FACE_CASCADE is not None:
            faces = _FACE_CASCADE.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(40, 40))
            face_counts.append(len(faces))
        else:
            lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
            face_counts.append(1 if lap_var >= 20.0 and mean_luma >= 15.0 else 0)

        cur_ms += step_ms

    cap.release()

    if sampled == 0 or dark_frames == sampled:
        return "blocked"
    if any(c >= 2 for c in face_counts):
        return "multi_person"
    if any(c == 1 for c in face_counts):
        return "single_face_ready"
    return "product_closeup"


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
_NUMBER_UNIT_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:g|G|克|%|元|块|斤|微米|支|朵|绒|倍|cm|CM|天|件|ml|ML|L|W|w|dB|转|小时)")


def _clamp_dim(val: Any, default: int = 7) -> int:
    try:
        return max(1, min(10, int(round(float(val)))))
    except Exception:
        return default


def _blend_dim(rule_val: int, llm_dims: dict | None, key: str) -> int:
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
    captions: list[dict] | None = None,
    llm_dims: dict | None = None,
    llm_bottleneck: str = "",
) -> dict[str, Any]:
    """Evaluate clip on 4 Qianchuan dimensions (1-10) + overall score (58-98) + bottleneck + stage_hint."""
    hook = (hook_text or "").strip()
    joined = f"{title} {hook} {selling_angle} {captions_text}"
    cap_list = [str(c.get("text") or "").strip() for c in (captions or []) if isinstance(c, dict) and str(c.get("text") or "").strip()]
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


def compute_qianchuan_score(
    duration_sec: float,
    title: str,
    hook_text: str,
    selling_angle: str,
    captions_text: str = "",
    risk_words: list[str] | None = None,
    llm_score: int | None = None,
    cta_text: str = "",
    vision_mode: str = "single_face_ready",
    captions: list[dict] | None = None,
    llm_dims: dict | None = None,
) -> int:
    """Compute a differentiating 58-98 Qianchuan ad-readiness score."""
    return int(
        evaluate_qianchuan_clip(
            duration_sec=duration_sec,
            title=title,
            hook_text=hook_text,
            selling_angle=selling_angle,
            captions_text=captions_text,
            risk_words=risk_words,
            llm_score=llm_score,
            cta_text=cta_text,
            vision_mode=vision_mode,
            captions=captions,
            llm_dims=llm_dims,
        )["score"]
    )
