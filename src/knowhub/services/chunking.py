"""结构化切块 + 血缘（FR-1.3，design.md §6.2）——纯函数，重点单测对象。

不变量（tests/unit/test_chunking.py 断言）：
- 每个 chunk 文本 == 原文[char_start:char_end]（精确切片）；
- 按序拼接（去重叠）不缺失原文（覆盖完整），重叠区允许重复；
- char_start 单调不减、seq 连续从 0 起。

参数：目标块长 800（上限 1200）、相邻块重叠 100、段落边界优先（\\n\\n）其次句边界（。！？；!?）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

TARGET_CHARS = 800
MAX_CHARS = 1200
OVERLAP_CHARS = 100

_SENTENCE_END = "。！？；!?.\n"
_MIN_WINDOW = TARGET_CHARS - 100  # 期望断点不早于该长度


@dataclass
class Section:
    """解析器产出的结构段：全文本中的一个连续片段。"""

    text: str
    page: int | None
    section_path: str | None


@dataclass
class ChunkSpan:
    seq: int
    text: str
    char_start: int
    char_end: int
    page: int | None
    section_path: str | None


def join_sections(sections: list[Section]) -> str:
    """全文本 = 各段以 \\n\\n 连接（char 偏移以此为基准）。"""
    return "\n\n".join(s.text for s in sections)


def _find_break(text: str, start: int, end_limit: int) -> int:
    """在 (start+_MIN_WINDOW, 上限] 内找最优断点：段落边界 > 句边界 > 硬切。"""
    # 剩余全部 ≤ 上限时直接收尾
    if end_limit - start <= MAX_CHARS:
        return end_limit
    window = text[start : start + MAX_CHARS]  # 硬上限窗口，断点不得越界
    lo = start + _MIN_WINDOW
    # 段落边界（取窗口内最后一个 \n\n）
    para = window.rfind("\n\n", _MIN_WINDOW - 1)
    if para != -1 and start + para + 2 >= lo:
        return start + para + 2
    # 句边界（取窗口内最后一个句末字符）
    best = -1
    for i in range(_MIN_WINDOW, len(window)):
        if window[i - 1] in _SENTENCE_END and start + i >= lo:
            best = i
    if best != -1:
        return start + best
    return min(start + MAX_CHARS, end_limit)


def chunk_sections(sections: list[Section]) -> list[ChunkSpan]:
    spans: list[ChunkSpan] = []
    base = 0
    for section in sections:
        text = section.text
        if not text.strip():
            base += len(text) + 2
            continue
        pos = 0
        n = len(text)
        while pos < n:
            end = _find_break(text, pos, n)
            if end <= pos:  # 防御：确保前进
                end = min(pos + MAX_CHARS, n)
            spans.append(
                ChunkSpan(
                    seq=len(spans),
                    text=text[pos:end],
                    char_start=base + pos,
                    char_end=base + end,
                    page=section.page,
                    section_path=section.section_path,
                )
            )
            if end >= n:
                break
            # 重叠 100 字符：下一块起点回退，但不越过本块起点（保证前进）
            pos = max(end - OVERLAP_CHARS, pos + 1)
        base += n + 2  # 段间 "\n\n"
    return spans


# ---------------- Markdown 结构段（ATX 标题 → section_path = "H1 > H2"）----------------
_ATX_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def markdown_sections(text: str) -> list[Section]:
    sections: list[Section] = []
    heading_stack: list[tuple[int, str]] = []
    current_lines: list[str] = []
    current_path: str | None = None

    def flush() -> None:
        content = "\n".join(current_lines).strip("\n")
        if content.strip():
            sections.append(Section(text=content, page=None, section_path=current_path))
        current_lines.clear()

    for line in text.splitlines():
        m = _ATX_RE.match(line)
        if m:
            flush()
            level, title = len(m.group(1)), m.group(2).strip()
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, title))
            current_path = " > ".join(t for _, t in heading_stack)
            current_lines.append(line)
        else:
            current_lines.append(line)
    flush()
    return sections or [Section(text=text, page=None, section_path=None)]
