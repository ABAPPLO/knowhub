"""PDF 解析（pypdf 文本层）。无文本层（R2）→ 可读降级失败；损坏 → ParseError。"""

from __future__ import annotations

from ...services.chunking import Section
from .base import ParseError

_MIN_TEXT_CHARS = 50  # 低于该字符数视为无文本层（扫描件）


def parse_pdf(data: bytes) -> list[Section]:
    import io

    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        pages: list[str] = []
        for page in reader.pages:
            try:
                pages.append(page.extract_text() or "")
            except Exception as exc:  # 单页失败：记空文本，整册继续
                pages.append(f"[第{len(pages) + 1}页文本抽取失败：{exc}]")
    except (PdfReadError, ValueError, KeyError, IndexError, ZeroDivisionError) as exc:
        raise ParseError(f"PDF 解析失败（文件可能损坏）：{exc}") from exc

    total = sum(len(p.strip()) for p in pages)
    if total < _MIN_TEXT_CHARS:
        raise ParseError(
            f"PDF 无文本层（总抽取字符 {total} < {_MIN_TEXT_CHARS}），需 OCR（二期）；"
            "请上传含文本层的 PDF 或使用其他格式"
        )
    return [
        Section(text=page.strip(), page=i + 1, section_path=f"p{i + 1}")
        for i, page in enumerate(pages)
        if page.strip()
    ]
