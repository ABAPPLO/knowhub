"""MD / TXT 解析：MD 按 ATX 标题分段（chunking.markdown_sections），TXT 无结构。"""

from __future__ import annotations

from ...services.chunking import Section, markdown_sections
from .base import ParseError, decode_text


def parse_md(data: bytes) -> list[Section]:
    try:
        return markdown_sections(decode_text(data))
    except ParseError:
        raise
    except Exception as exc:
        raise ParseError(f"Markdown 解析失败：{exc}") from exc


def parse_txt(data: bytes) -> list[Section]:
    try:
        text = decode_text(data)
    except ParseError:
        raise
    except Exception as exc:
        raise ParseError(f"TXT 解析失败：{exc}") from exc
    return [Section(text=text, page=None, section_path=None)]
