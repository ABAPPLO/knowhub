"""DOCX 解析（python-docx）：Heading 样式层级 → section_path = "标题1 > 标题2"。"""

from __future__ import annotations

from ...services.chunking import Section
from .base import ParseError


def parse_docx(data: bytes) -> list[Section]:
    import io

    import docx

    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:
        raise ParseError(f"DOCX 解析失败（文件可能损坏）：{exc}") from exc

    sections: list[Section] = []
    stack: list[str] = []
    current_lines: list[str] = []

    def flush() -> None:
        content = "\n".join(current_lines).strip("\n")
        if content.strip():
            sections.append(
                Section(text=content, page=None, section_path=" > ".join(stack) or None)
            )
        current_lines.clear()

    for para in document.paragraphs:
        text = para.text or ""
        style = (para.style.name if para.style is not None else "") or ""
        if style.startswith("Heading") or style.startswith("标题"):
            flush()
            level_text = style.replace("Heading", "").replace("标题", "").strip()
            try:
                level = int(level_text) if level_text else len(stack) + 1
            except ValueError:
                level = len(stack) + 1
            del stack[level - 1:]
            if len(stack) < level:
                stack.extend([""] * (level - len(stack)))
            stack[level - 1] = text.strip() or f"H{level}"
            current_lines.append(text)
        else:
            current_lines.append(text)
    flush()
    return sections
