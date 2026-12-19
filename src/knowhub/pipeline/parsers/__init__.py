"""解析器入口：按扩展名分发。"""

from __future__ import annotations

from pathlib import Path

from ...services.chunking import Section
from .base import ParseError
from .docx_parser import parse_docx
from .pdf_parser import parse_pdf
from .text_parsers import parse_md, parse_txt

__all__ = ["ParseError", "parse_file"]


def parse_file(path: str | Path, ext: str) -> list[Section]:
    """读取并解析文件（在调用方线程池执行，NFR-S3）。"""
    data = Path(path).read_bytes()
    if ext == "pdf":
        return parse_pdf(data)
    if ext == "docx":
        return parse_docx(data)
    if ext == "md":
        return parse_md(data)
    if ext == "txt":
        return parse_txt(data)
    raise ParseError(f"不支持的扩展名：{ext}")
