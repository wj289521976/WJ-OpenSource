"""切段：先把段落切成句子，再按目标时长拼成一段一段。

规则（见开发方案 4.2 节 F06）：
- 只在句子读完的地方断开（句号、问号、感叹号、省略号、分号）。
- 一段可以跨章节；一本读完处不足一段的，单独成最后一段。
"""

import re
from dataclasses import dataclass

SENTENCE_ENDS = "。！？…；"
# 朗读速度先按每秒 4.4 个汉字估算，S1 用实际音色校准
CHARS_PER_SECOND = 4.4


@dataclass
class Segment:
    """拼好的一段：带段号和段落范围（用来算这段对应哪一章）。"""

    index: int  # 段号，从 1 开始
    text: str
    start_para: int  # 起始段落下标（含）
    end_para: int  # 结束段落下标（含）


def target_chars(minutes: float) -> int:
    """把目标时长（分钟）换算成大约多少字。"""
    if minutes <= 0:
        raise ValueError("每段时长必须大于 0 分钟")
    return max(1, round(minutes * 60 * CHARS_PER_SECOND))


def split_sentences(paragraph: str) -> list[str]:
    """把一个段落切成句子，句子末尾带标点。"""
    out: list[str] = []
    buf = ""
    for ch in paragraph:
        buf += ch
        if ch in SENTENCE_ENDS:
            out.append(buf)
            buf = ""
    if buf.strip():
        out.append(buf)
    return [s for s in out if s.strip()]


def _count(s: str) -> int:
    return len(re.sub(r"\s", "", s))


def pack_sentences(text: str, limit: int) -> list[str]:
    """把一段文字按句子打包成不超过 limit 字的小块（送给语音服务用）。"""
    out, cur = [], ""
    for s in split_sentences(text):
        if len(cur) + len(s) > limit and cur:
            out.append(cur)
            cur = ""
        while len(s) > limit:  # 单句超长就硬切
            out.append(s[:limit])
            s = s[limit:]
        cur += s
    if cur:
        out.append(cur)
    return out


def group_segments(paragraphs: list[str], chars_per_segment: int) -> list[str]:
    """按目标字数把段落拼成段，只在句子末尾断开。"""
    return [s.text for s in group_detailed(paragraphs, chars_per_segment)]


def group_detailed(paragraphs: list[str], chars_per_segment: int) -> list[Segment]:
    """按目标字数拼段，同时记录每段的段落范围。"""
    if chars_per_segment <= 0:
        raise ValueError("每段的字数必须大于 0")
    result: list[Segment] = []
    cur: list[str] = []
    cur_len = 0
    start_para = 0
    for i, p in enumerate(paragraphs):
        for s in split_sentences(p):
            if not cur:
                start_para = i
            cur.append(s)
            cur_len += _count(s)
            if cur_len >= chars_per_segment:
                result.append(Segment(len(result) + 1, "".join(cur), start_para, i))
                cur, cur_len = [], 0
    if cur:
        result.append(Segment(len(result) + 1, "".join(cur), start_para, len(paragraphs) - 1))
    return result
