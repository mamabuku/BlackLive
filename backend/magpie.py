"""OpenAI-compatible BYOK LLM client (with Magpie backward compatibility) for hook fission, highlight selection, and copywriting."""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any
from urllib.parse import urlparse

import httpx

from media_adapters import load_env_file
from vision import auto_match_product_id, sanitize_risk_words

logger = logging.getLogger("blacklive.llm")

load_env_file()


def _normalize_chat_url(raw: str) -> str:
    base = (raw or "https://api.openai.com/v1").strip().rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return f"{base}/chat/completions"


def _parse_fallback_models(raw: str) -> list[str]:
    if not raw:
        return []
    return [item.strip() for item in raw.split(",") if item.strip()]


def resolve_llm_config() -> dict[str, Any]:
    """Resolve OpenAI-compatible BYOK config with backward compatibility for MAGPIE_* env vars."""
    load_env_file()
    has_openai = bool(os.environ.get("OPENAI_API_KEY", "").strip() or os.environ.get("OPENAI_BASE_URL", "").strip())
    has_magpie = bool(
        os.environ.get("MAGPIE_BASE_URL", "").strip()
        or os.environ.get("MAGPIE_TOKEN", "").strip()
        or os.environ.get("MAGPIE_MODEL", "").strip()
    )

    if has_openai:
        url = _normalize_chat_url(os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1")
        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        primary = os.environ.get("OPENAI_MODEL", "").strip() or "gpt-4o-mini"
        fallbacks = _parse_fallback_models(os.environ.get("OPENAI_FALLBACK_MODELS", ""))
        provider = "openai"
    elif has_magpie:
        url = _normalize_chat_url(os.environ.get("MAGPIE_BASE_URL") or "http://127.0.0.1:3425/v1/chat/completions")
        api_key = os.environ.get("MAGPIE_TOKEN", "").strip() or "magpie-local"
        primary = os.environ.get("MAGPIE_MODEL", "").strip() or "group/deep-v4.1f"
        fallbacks = _parse_fallback_models(
            os.environ.get("OPENAI_FALLBACK_MODELS", "") or os.environ.get("MAGPIE_FALLBACK_MODELS", "")
        )
        provider = "magpie"
    else:
        url = "https://api.openai.com/v1/chat/completions"
        api_key = ""
        primary = os.environ.get("OPENAI_MODEL", "").strip() or "gpt-4o-mini"
        fallbacks = _parse_fallback_models(os.environ.get("OPENAI_FALLBACK_MODELS", ""))
        provider = "openai"

    seen: set[str] = set()
    models = [m for m in [primary, *fallbacks] if m and not (m in seen or seen.add(m))]
    return {
        "url": url,
        "api_key": api_key,
        "models": models,
        "provider": provider,
    }


def _is_local_endpoint(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "::1"}


def is_llm_configured() -> bool:
    """Return True when an LLM API key or local OpenAI-compatible endpoint is configured."""
    cfg = resolve_llm_config()
    return bool(cfg.get("api_key")) or _is_local_endpoint(str(cfg.get("url") or ""))


def _can_call_llm(cfg: dict[str, Any]) -> bool:
    if cfg.get("api_key"):
        return True
    if _is_local_endpoint(str(cfg.get("url") or "")):
        return True
    logger.warning("OPENAI_API_KEY is not configured; using deterministic fallback copy")
    return False


def _format_product_context(product: dict[str, Any] | None) -> str:
    if not product:
        return "通用电商直播好物实拍"
    parts = [str(product.get("name") or "").strip()]
    cat = str(product.get("category") or "").strip()
    price = product.get("price_rmb")
    sp = str(product.get("selling_points") or "").strip()
    meta: list[str] = []
    if cat:
        meta.append(f"品类:{cat}")
    if price not in (None, "", 0, 0.0):
        meta.append(f"¥{price}")
    if sp:
        meta.append(sp)
    if meta:
        parts.append(f"（{'，'.join(meta)}）")
    return "".join(p for p in parts if p) or "通用电商直播好物实拍"


def _extract_json_array(raw: str) -> list[dict[str, Any]] | None:
    if not raw:
        return None
    cleaned = re.sub(r"```(?:json)?", "", raw, flags=re.IGNORECASE).strip()
    start = cleaned.find("[")
    end = cleaned.rfind("]") + 1
    if start == -1 or end <= start:
        return None
    try:
        parsed = json.loads(cleaned[start:end])
        if isinstance(parsed, list) and all(isinstance(x, dict) for x in parsed):
            return parsed
    except Exception:
        return None
    return None


async def _chat_complete(
    messages: list[dict[str, str]],
    temperature: float = 0.55,
    timeout: float = 45.0,
) -> tuple[str | None, str]:
    """Call configured OpenAI-compatible endpoint across fallback models, returning (cleaned_text, model_used)."""
    cfg = resolve_llm_config()
    if not _can_call_llm(cfg):
        return None, "fallback"
    headers = {"Content-Type": "application/json"}
    if cfg["api_key"]:
        headers["Authorization"] = f"Bearer {cfg['api_key']}"
    async with httpx.AsyncClient(timeout=timeout) as client:
        for model in cfg["models"]:
            try:
                resp = await client.post(
                    cfg["url"],
                    headers=headers,
                    json={"model": model, "messages": messages, "temperature": temperature},
                )
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"].get("content") or ""
                cleaned = re.sub(r"```(?:json)?", "", content, flags=re.IGNORECASE).strip()
                if cleaned:
                    return cleaned, model
            except Exception as exc:
                logger.warning("LLM model %s failed: %s", model, exc)
    return None, "fallback"


async def _call_magpie_json_array(prompt: str, temperature: float = 0.65) -> list[dict[str, Any]] | None:
    cleaned, _ = await _chat_complete(
        [{"role": "user", "content": prompt}],
        temperature=temperature,
        timeout=120.0,
    )
    return _extract_json_array(cleaned or "")


async def _call_magpie_json_obj(
    prompt: str, system: str = "", temperature: float = 0.55
) -> tuple[dict[str, Any] | None, str]:
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    cleaned, model_used = await _chat_complete(msgs, temperature=temperature, timeout=30.0)
    if cleaned:
        s, e = cleaned.find("{"), cleaned.rfind("}") + 1
        if s != -1 and e > s:
            try:
                parsed = json.loads(cleaned[s:e])
                if isinstance(parsed, dict):
                    return parsed, model_used
            except Exception:
                pass
    return None, "fallback"


async def polish_clip_copy(
    clip: dict[str, Any],
    product: dict[str, Any] | None = None,
    angle: str = "auto",
    current_hook: str = "",
    current_badge: str = "",
    current_cta: str = "",
) -> dict[str, str]:
    """Use configured OpenAI-compatible LLM as copywriting & scheme advisor with Qianchuan compliance."""
    angle_hints = {
        "auto": "综合转化最优：一句大白话点出核心痛点或实测反差",
        "pain": "痛点反差：直击日常使用中的高频痛点、踩坑点或低效问题",
        "price": "价格锚点：用日常零售价或同级竞品价对比直播间直发补贴价",
        "proof": "实测硬证：用核心参数、现场对比实验或材质工艺数字说话",
    }
    hint = angle_hints.get(angle, angle_hints["auto"])
    prod_ctx = _format_product_context(product)
    caps_txt = " ".join(str(c.get("text") or "") for c in (clip.get("captions") or [])[:6])
    sd = clip.get("score_detail") if isinstance(clip.get("score_detail"), dict) else None
    diag_ctx = ""
    if sd:
        diag_ctx = (
            f"当前4维诊断(1-10分)：前3秒={sd.get('hook_3s')}, 卖点实证={sd.get('proof')}, "
            f"真人感={sd.get('human_feel')}, 转化引导={sd.get('cta_clarity')}；最大短板：{sd.get('bottleneck', '')}\n"
        )
        if angle == "auto":
            hint = f"{hint}；请优先针对上述最弱维度和短板精准补强"
    system = (
        "你是电商带货千川投流文案顾问。用真实口语大白话写文案，严禁「赋能/闭环/矩阵/不仅…更…」等AI腔，"
        "严禁极限违禁词（最、第一、唯一、顶级、极致、绝对、100%、全网最低、史上最低、全网首发、销量第一、独家、假一赔十、永不褪色、永不起球、必买）。只输出纯 JSON 对象。"
    )
    prompt = (
        f"优化角度：{hint}\n"
        f"{diag_ctx}"
        f"商品信息：{prod_ctx}\n"
        f"切片标题：{clip.get('title', '')}\n"
        f"当前Hook：{current_hook or clip.get('hook_text', '')}\n"
        f"当前角标：{current_badge or clip.get('badge_text', '')}\n"
        f"口播片段：{caps_txt[:220]}\n\n"
        '严格返回 JSON：{"hook_text":"<=15字吸睛大字","badge_text":"<=12字参数角标","cta_text":"<=14字行动条","reason":"<=26字大白话优化理由（说明补强了哪一维）"}'
    )
    obj, model_used = await _call_magpie_json_obj(prompt, system=system, temperature=0.55)
    if obj:
        return {
            "hook_text": sanitize_risk_words(str(obj.get("hook_text") or current_hook or clip.get("hook_text") or ""))[:22],
            "badge_text": sanitize_risk_words(str(obj.get("badge_text") or current_badge or clip.get("badge_text") or ""))[:16],
            "cta_text": sanitize_risk_words(str(obj.get("cta_text") or current_cta or clip.get("cta_text") or "现货直发 · 7天无理由"))[:20],
            "reason": sanitize_risk_words(str(obj.get("reason") or "已按千川高转化节奏收紧前3秒钩子与卖点"))[:40],
            "model": model_used,
            "mode": "llm",
        }

    base_hook = sanitize_risk_words(current_hook or str(clip.get("hook_text") or clip.get("title") or "直播间源头好物实拍"))
    return {
        "hook_text": base_hook[:18],
        "badge_text": sanitize_risk_words(current_badge or str(clip.get("badge_text") or "源头品质实拍"))[:14],
        "cta_text": "现货直发 · 7天无理由 · 运费险",
        "reason": "当前为本地免 Key 模式：已自动清理违禁词并保留核心卖点",
        "model": "fallback",
        "mode": "fallback",
    }


async def draft_cut_copy(
    segments_slice: list[dict[str, Any]],
    products: list[dict[str, Any]],
) -> dict[str, str]:
    """Auto-generate title, hook_text, badge_text, and matched product_id for a manual cut range."""
    transcript_txt = "".join(str(s.get("text") or "").strip() for s in segments_slice)[:320]
    matched_pid = auto_match_product_id(transcript_txt, products)
    prod_names = "；".join(
        f"{p.get('id')}:{p.get('name')}({p.get('category', '通用电商')}:{str(p.get('selling_points') or '')[:30]})"
        for p in products[:6]
    )
    system = "你是通用电商带货千川短视频编导。用大白话拟定高点击标题与Hook，禁用极限违禁词。只输出纯 JSON 对象。"
    prompt = (
        f"根据以下口播片段拟定成片标题与前3秒大字：\n口播：{transcript_txt or '直播间好物实拍演示'}\n可选商品：{prod_names or '暂无预设商品'}\n"
        '严格返回 JSON：{"title":"<=14字标题","hook_text":"<=15字前3秒大字","badge_text":"<=12字参数角标","reason":"<=24字理由"}'
    )
    obj, _ = await _call_magpie_json_obj(prompt, system=system, temperature=0.45)
    if obj:
        return {
            "title": sanitize_risk_words(str(obj.get("title") or "直播高光实拍"))[:18],
            "hook_text": sanitize_risk_words(str(obj.get("hook_text") or "直播实拍细节近看"))[:20],
            "badge_text": sanitize_risk_words(str(obj.get("badge_text") or "源头品质实拍"))[:14],
            "product_id": matched_pid,
            "reason": sanitize_risk_words(str(obj.get("reason") or "已结合口播卖点自动拟定"))[:36],
        }
    snippet = sanitize_risk_words(transcript_txt[:12]) or "精选区间实拍"
    return {
        "title": snippet,
        "hook_text": f"实拍：{snippet}",
        "badge_text": "源头品质实拍",
        "product_id": matched_pid,
        "reason": "已根据口播内容自动拟定标题与角标",
    }


async def generate_fission_hooks(
    title: str,
    selling_angle: str,
    original_hook: str,
    count: int = 3,
    product: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Generate `count` racing hook variants for Qianchuan."""
    prod_line = f"\n绑定商品：{_format_product_context(product)}" if product else ""
    prompt = (
        f"你是通用电商带货千川投流爆款编导。基于以下原切片信息，生成 {count} 个不同情绪切入点的赛马前3秒 Hook 变体"
        f"（分别侧重：1.痛点反差 2.渠道价格锚点 3.参数或现场实测实证 4.真实使用场景）。\n"
        f"千川防判重铁律：每条变体必须在切入角度、开场句式和情绪钩子上明显不同，严禁只做同义词替换以免被千川判重限流！\n"
        f"注意：严禁出现千川极限违禁词（最、第一、绝对、100%、全网最低、史上最低、独家、假一赔十、永不起球、必买）。\n"
        f"严格只返回 JSON 数组，每项包含 hook_text（<=16字）、badge_text（<=12字）、cta_text（<=14字）。\n"
        f"原片标题：{title}\n核心卖点：{selling_angle}\n原Hook：{original_hook}{prod_line}"
    )
    items = await _call_magpie_json_array(prompt, temperature=0.7)
    if items and len(items) >= count:
        return [
            {
                "hook_text": sanitize_risk_words(str(it.get("hook_text") or original_hook))[:24],
                "badge_text": sanitize_risk_words(str(it.get("badge_text") or "源头品质实测"))[:18],
                "cta_text": sanitize_risk_words(str(it.get("cta_text") or "下方小黄车领补贴"))[:20],
            }
            for it in items[:count]
        ]

    return [
        {
            "hook_text": f"别踩坑！{original_hook[:12]}",
            "badge_text": "核心参数实测",
            "cta_text": "点击下方小黄车核对参数",
        },
        {
            "hook_text": "线下专柜买贵了？源头直发什么价",
            "badge_text": "源头工厂直发",
            "cta_text": "点击下方领直播间补贴",
        },
        {
            "hook_text": "真实场景实测对比，好不好用看细节",
            "badge_text": "现场实拍对比",
            "cta_text": "含运费险 · 7天无理由试单",
        },
    ][:count]


async def select_highlights_from_transcript(
    segments: list[dict[str, Any]],
    total_duration: float,
    max_clips: int = 4,
    dur_mode: str = "cart_30_50",
    product: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Pick Qianchuan cold-start highlights from ASR segments."""
    is_feed = dur_mode == "feed_18_30"
    raw_range = "20~35 秒" if is_feed else "34~58 秒"
    min_raw_dur = 15.0 if is_feed else 24.0
    mode_hint = (
        "用于【短视频引流进直播间】，每段建议截取 20~35 秒（抛出强悬念或实测奇观立刻收尾引流）。"
        if is_feed
        else "用于【挂小黄车直投】，因为后续会自动剪掉约15%呼吸停顿，每段原片请选取 34~58 秒（确保成片落在 30~50 秒黄金转化带，讲透痛点+核心卖点/参数+价格）。"
    )
    prod_ctx = f"【当前绑定商品】：{_format_product_context(product)}\n" if product else ""

    # Group short ASR lines into ~8s blocks to keep context compact and prevent timeout
    compact_lines: list[str] = []
    buf_txt: list[str] = []
    buf_s, buf_e = 0.0, 0.0
    for s in segments:
        t = str(s.get("text", "")).strip()
        if not t:
            continue
        st, ed = float(s.get("start", 0.0)), float(s.get("end", 0.0))
        if not buf_txt:
            buf_s, buf_e = st, ed
            buf_txt.append(t)
        elif ed - buf_s <= 8.0 and len("".join(buf_txt)) < 45:
            buf_e = ed
            buf_txt.append(t)
        else:
            compact_lines.append(f"[{buf_s:.1f}-{buf_e:.1f}s] {''.join(buf_txt)}")
            buf_s, buf_e, buf_txt = st, ed, [t]
    if buf_txt:
        compact_lines.append(f"[{buf_s:.1f}-{buf_e:.1f}s] {''.join(buf_txt)}")

    prompt = (
        f"你是年消耗千万的电商带货千川投手。从以下直播转写（总时长 {total_duration:.1f}s）中挑选最多 {max_clips} 段适合**冷流量陌生人**点击的高转化独立成片。\n"
        f"{prod_ctx}"
        f"【时长要求】：{mode_hint} 原片区间控制在 {raw_range}。\n"
        f"【千川三段式结构标准】：优先选取符合「黄金3秒抛痛点/反差 → 5-15秒具体实证/数字对比 → 15-30+秒价格锚点/福利/小黄车转化引导」节奏的片段。\n"
        f"【差异化赛马要求】：多条切片应尽量覆盖不同切入角度（痛点反差 / 渠道比价 / 参数实测 / 使用场景），禁止选同质化片段。\n"
        f"【一票否决废片】：纯报库存缺货（如“只剩几件/拍某号/改颜色”）、催付款、感谢关注闲聊、未交代商品品类的无头无尾片段一律跳过！\n"
        f"【高优入选】：①强视觉/现场实测对比；②痛点反差与使用前后对比；③核心参数+价格福利完整讲解。\n"
        f"禁用极限词（最、第一、绝对、100%、全网最低、史上最低、永不起球、必买）。严格只返回 JSON 数组：\n"
        f'[{{"id": 1, "title": "简体短标题", "hook_text": "前3.5秒吸睛大字", "badge_text": "左上角参数角标", '
        f'"start": 12.0, "end": 44.0, "score": 94, "selling_angle": "转化逻辑", '
        f'"score_dims": {{"hook_3s": 9, "proof": 9, "human_feel": 8, "cta_clarity": 8}}, '
        f'"bottleneck": "<=24字最大短板或优势"}}]\n\n'
        + "\n".join(compact_lines[:140])
    )
    items = await _call_magpie_json_array(prompt, temperature=0.35)
    valid: list[dict[str, Any]] = []
    if items:
        for idx, it in enumerate(items[:max_clips], start=1):
            st = max(0.0, float(it.get("start") or 0.0))
            ed = min(total_duration, float(it.get("end") or (st + 30.0)))
            sc = int(it.get("score") or 90)
            if ed - st >= min_raw_dur and sc >= 82:
                raw_dims = it.get("score_dims")
                score_dims: dict[str, int] = {}
                if isinstance(raw_dims, dict):
                    for dk in ("hook_3s", "proof", "human_feel", "cta_clarity"):
                        if dk in raw_dims and raw_dims[dk] is not None:
                            try:
                                score_dims[dk] = max(1, min(10, int(round(float(raw_dims[dk])))))
                            except Exception:
                                pass
                bottleneck = sanitize_risk_words(str(it.get("bottleneck") or "").strip())[:24]
                valid.append(
                    {
                        "id": idx,
                        "title": sanitize_risk_words(str(it.get("title") or f"高光切片 #{idx}")),
                        "hook_text": sanitize_risk_words(str(it.get("hook_text") or "源头好物实拍对比")),
                        "badge_text": sanitize_risk_words(str(it.get("badge_text") or "源头品质实拍")),
                        "start": round(st, 1),
                        "end": round(ed, 1),
                        "score": min(98, max(82, sc)),
                        "selling_angle": str(it.get("selling_angle") or "核心卖点提炼"),
                        "score_dims": score_dims,
                        "bottleneck": bottleneck,
                    }
                )
    if valid:
        return valid

    # Deterministic fallback if LLM unavailable or video very short
    win = min(35.0, max(10.0, total_duration))
    first_line = sanitize_risk_words(str(segments[0].get("text") or "").strip()[:12]) if segments else ""
    return [
        {
            "id": 1,
            "title": first_line or "直播高光实拍片段",
            "hook_text": f"实拍：{first_line}" if first_line else "源头实拍：核心卖点与细节近看",
            "badge_text": "源头品质实拍",
            "start": 0.0,
            "end": round(win, 1),
            "score": 88,
            "selling_angle": "实拍质感展示",
        }
    ]


async def proofread_clip_captions(
    title: str,
    selling_angle: str,
    captions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Fix homophone typos and Traditional->Simplified without altering timeline."""
    if not captions:
        return captions
    texts = [str(c.get("text") or "") for c in captions]
    prompt = (
        f"你是电商带货字幕校对员。请将以下 {len(texts)} 条语音识别字幕修正为**规范简体中文**，仅纠正同音错别字与常见直播热词误识别（如“列节”->“链接”、“小黄测”->“小黄车”、“运飞险”->“运费险”），"
        f"**严禁合并、拆分或增减条数**，必须严格返回等长（{len(texts)} 项）的 JSON 字符串数组。\n"
        f"片段背景：{title}（{selling_angle}）\n"
        f"原字幕：{json.dumps(texts, ensure_ascii=False)}"
    )
    cleaned, _ = await _chat_complete([{"role": "user", "content": prompt}], temperature=0.1, timeout=35.0)
    if cleaned:
        s, e = cleaned.find("["), cleaned.rfind("]") + 1
        if s != -1 and e > s:
            try:
                fixed = json.loads(cleaned[s:e])
                if isinstance(fixed, list) and len(fixed) == len(captions):
                    return [{**c, "text": str(fixed[i] or c.get("text") or "")} for i, c in enumerate(captions)]
            except Exception as exc:
                logger.warning("Caption proofread parse failed: %s", exc)
    return captions


async def generate_ad_titles_with_mode(
    title: str,
    selling_angle: str,
    hook_text: str,
    count: int = 5,
    product: dict[str, Any] | None = None,
) -> tuple[list[str], str]:
    """Generate Qianchuan ad racing titles and report whether LLM or deterministic fallback was used."""
    prod_line = f"\n商品信息：{_format_product_context(product)}" if product else ""
    prompt = (
        f"你是电商带货千川资深投手。基于以下切片卖点，生成 {count} 条高点击率千川短视频标题"
        f"（带痛点/场景/利益点，严禁出现极限词：最、第一、绝对、100%、全网最低）。\n"
        f"严格只返回 JSON 字符串数组，例如 [\"标题1\", \"标题2\"]。\n"
        f"切片：{title}\nHook：{hook_text}\n卖点：{selling_angle}{prod_line}"
    )
    cleaned, _ = await _chat_complete([{"role": "user", "content": prompt}], temperature=0.75, timeout=45.0)
    if cleaned:
        s, e = cleaned.find("["), cleaned.rfind("]") + 1
        if s != -1 and e > s:
            try:
                arr = json.loads(cleaned[s:e])
                if isinstance(arr, list) and len(arr) >= 1:
                    parsed = [sanitize_risk_words(str(x).strip()) for x in arr[:count] if str(x).strip()]
                    if parsed:
                        return parsed, "llm"
            except Exception as exc:
                logger.warning("LLM ad_titles parse failed: %s", exc)

    fallback = [
        f"{hook_text} #直播间实拍",
        f"同款品质为什么敢卖这个价？{title}",
        f"实测对比再下单！{selling_angle[:24]}",
        "现货直发+运费险，7天无理由放心试",
        f"今天直播间重点推荐：{hook_text}",
    ][:count]
    return fallback, "fallback"


async def generate_ad_titles(
    title: str,
    selling_angle: str,
    hook_text: str,
    count: int = 5,
    product: dict[str, Any] | None = None,
) -> list[str]:
    """Generate Qianchuan ad racing titles via configured OpenAI-compatible LLM."""
    titles, _ = await generate_ad_titles_with_mode(
        title, selling_angle, hook_text, count=count, product=product
    )
    return titles
