"""E-commerce livestream ASR typo correction, semantic splitting, and keyword highlighting."""

from __future__ import annotations

import re

try:
    from opencc import OpenCC
    _T2S = OpenCC("t2s")
except Exception:
    _T2S = None

TYPO_MAP: list[tuple[str, str]] = [
    ("小三亚龙", "小山羊绒"),
    ("蒸发的", "织花的"),
    ("无粪", "无痕"),
    ("清国分", "轻国风"),
    ("国分", "国风"),
    ("额绒夫", "鹅绒服"),
    ("鹅绒夫", "鹅绒服"),
    ("额绒", "鹅绒"),
    ("螺绒", "鹅绒"),
    ("磁细扣", "磁吸扣"),
    ("长高点旁裤", "加点盘扣"),
    ("猪猪", "珠珠"),
    ("林格", "菱格"),
    ("泡服灭料", "泡芙面料"),
    ("不专容", "不钻绒"),
    ("压阁的结盖", "压褶设计"),
    ("显严肿", "显臃肿"),
    ("实装", "时装"),
    ("冲量", "充绒量"),
    ("降温卷", "降温券"),
    ("600减80的卷", "600减80的券"),
    ("明天有卷", "明天有券"),
    ("明天没卷", "明天没券"),
    ("明天没有卷", "明天没有券"),
    ("用这个卷", "用这个券"),
    ("正电子宝", "镇店之宝"),
    ("正殿之宝", "镇店之宝"),
    ("正殿宝", "镇店之宝"),
    ("庸蓝分", "慵懒风"),
    ("弃子", "气质"),
    ("列节", "链接"),
    ("大结", "大件"),
    ("结盖", "姐姐"),
]

FILLER_RE = re.compile(r"^(是的|对|嗯|对呀|对的|啊)$")
CONNECTOR_RE = re.compile(r"(但是|所以|因为|如果|而且|就是|然后|或者|这个|那个|你们|我们)")
HIGHLIGHT_RE = re.compile(
    r"(\d+(?:\.\d+)?(?:克|g|G|ml|ML|L|W|dB|转|微米|单|件|块钱|块|元|多|年|小时|天)|600减80|双11|双十一|"
    r"小山羊绒|山羊绒|不扎皮肤|磁吸扣|轻国风|真鹅绒|鹅绒服|白鹅绒|高充绒|充绒量|"
    r"不钻绒|不显臃肿|暗纹提花|现货直发|源头直发|7天无理由|运费险|小黄车|实测对比|质保|补贴券|优惠券)"
)


def fix_asr_typos(text: str) -> str:
    if _T2S is not None and text:
        text = _T2S.convert(text)
    for wrong, right in TYPO_MAP:
        text = text.replace(wrong, right)
    return text.strip()


def _split_long_phrase(phrase: str, max_chars: int = 12) -> list[str]:
    if len(phrase) <= max_chars:
        return [phrase]
    # Try splitting at natural connectors near the middle
    mid = len(phrase) // 2
    best_idx = None
    best_dist = 999
    for m in CONNECTOR_RE.finditer(phrase):
        idx = m.start()
        if 3 <= idx <= len(phrase) - 3:
            dist = abs(idx - mid)
            if dist < best_dist:
                best_dist = dist
                best_idx = idx
    if best_idx is not None:
        left = phrase[:best_idx].strip()
        right = phrase[best_idx:].strip()
        out = []
        if left:
            out.extend(_split_long_phrase(left, max_chars))
        if right:
            out.extend(_split_long_phrase(right, max_chars))
        return out
    # Balanced midpoint fallback
    return _split_long_phrase(phrase[:mid], max_chars) + _split_long_phrase(phrase[mid:], max_chars)


def semantic_split(
    text: str, start: float, end: float, max_chars: int = 12
) -> list[tuple[float, float, str]]:
    text = fix_asr_typos(text)
    if not text:
        return []
    raw_parts = [p.strip() for p in re.split(r"[，。？！、,.?!]+", text) if p.strip()]
    if len(raw_parts) > 1:
        filtered = [p for p in raw_parts if not FILLER_RE.match(p)]
        if filtered:
            raw_parts = filtered

    phrases: list[str] = []
    for p in raw_parts:
        phrases.extend(_split_long_phrase(p, max_chars=max_chars))

    if not phrases:
        return []

    total_len = sum(len(p) for p in phrases)
    dur = max(0.1, end - start)
    out: list[tuple[float, float, str]] = []
    cur = start
    for p in phrases:
        p_dur = dur * (len(p) / total_len)
        out.append((cur, cur + p_dur, p))
        cur += p_dur
    return out


def tokenize_highlights(text: str) -> list[tuple[str, bool]]:
    if not text:
        return []
    tokens: list[tuple[str, bool]] = []
    last = 0
    for m in HIGHLIGHT_RE.finditer(text):
        if m.start() > last:
            tokens.append((text[last : m.start()], False))
        tokens.append((m.group(0), True))
        last = m.end()
    if last < len(text):
        tokens.append((text[last:], False))
    return tokens
