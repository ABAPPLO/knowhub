"""RRF 融合（D-混合检索）与解析器纯逻辑。"""

from __future__ import annotations

import pytest

from knowhub.core.errors import AppError
from knowhub.pipeline.parsers import ParseError, parse_file
from knowhub.pipeline.parsers.base import decode_text
from knowhub.services.chunking import markdown_sections
from knowhub.services.search import rrf_fuse


class TestRRFFusion:
    def test_common_top_items_win(self):
        vector = [
            {"chunk_id": "c1", "score": 0.9, "text": "a"},
            {"chunk_id": "c2", "score": 0.8, "text": "b"},
            {"chunk_id": "c3", "score": 0.7, "text": "c"},
        ]
        keyword = [
            {"chunk_id": "c2", "score": 0.5, "text": "b"},
            {"chunk_id": "c1", "score": 0.4, "text": "a"},
            {"chunk_id": "c4", "score": 0.3, "text": "d"},
        ]
        fused = rrf_fuse([vector, keyword], top_k=4)
        ids = [x["chunk_id"] for x in fused]
        assert set(ids) == {"c1", "c2", "c3", "c4"}
        assert ids[0] in ("c1", "c2")  # 双通道命中者居首
        assert ids.index("c1") < ids.index("c4")

    def test_single_channel_passthrough_topk(self):
        one = [{"chunk_id": f"c{i}", "score": 1.0 / (i + 1)} for i in range(10)]
        fused = rrf_fuse([one], top_k=3)
        assert [x["chunk_id"] for x in fused] == ["c0", "c1", "c2"]

    def test_empty_channels(self):
        assert rrf_fuse([[], []], top_k=5) == []


class TestParsersPure:
    def test_decode_utf8_and_gbk(self):
        assert decode_text("中文".encode("utf-8")) == "中文"
        assert decode_text("中文".encode("gbk")) == "中文"

    def test_decode_invalid_rejected(self):
        with pytest.raises(ParseError):
            decode_text(b"\xff\xfe\x00\x01\x02")

    def test_txt_and_md_roundtrip(self, tmp_path):
        txt = tmp_path / "a.txt"
        txt.write_text("纯文本内容", encoding="utf-8")
        sections = parse_file(txt, "txt")
        assert len(sections) == 1 and sections[0].text == "纯文本内容"

        md = tmp_path / "a.md"
        md.write_text("# 标题\n\n正文", encoding="utf-8")
        sections = parse_file(md, "md")
        assert sections[0].section_path == "标题"

    def test_corrupted_pdf_readable_error(self, tmp_path):
        bad = tmp_path / "bad.pdf"
        bad.write_bytes(b"%PDF-1.4 this is not a real pdf body")
        with pytest.raises(ParseError):
            parse_file(bad, "pdf")

    def test_no_text_layer_pdf_readable_error(self, tmp_path):
        """R2：扫描件（无文本层）→ 可读失败信息。"""
        from fpdf import FPDF

        pdf = FPDF()
        pdf.add_page()  # 空页（无任何文本）
        bad = tmp_path / "empty.pdf"
        bad.write_bytes(bytes(pdf.output()))
        with pytest.raises(ParseError) as err:
            parse_file(bad, "pdf")
        assert "无文本层" in str(err.value)

    def test_docx_with_heading_sections(self, tmp_path):
        import docx as docx_lib

        document = docx_lib.Document()
        document.add_heading("一级标题", level=1)
        document.add_paragraph("一级正文内容。")
        document.add_heading("二级标题", level=2)
        document.add_paragraph("二级正文内容。")
        path = tmp_path / "a.docx"
        document.save(str(path))
        sections = parse_file(path, "docx")
        assert any(s.section_path == "一级标题" for s in sections)
        assert any(s.section_path == "一级标题 > 二级标题" for s in sections)

    def test_docx_corrupted(self, tmp_path):
        bad = tmp_path / "bad.docx"
        bad.write_bytes(b"PK\x03\x04 not really a zip")
        with pytest.raises(ParseError) as err:
            parse_file(bad, "docx")
        assert "DOCX" in str(err.value)


class TestMarkdownHeadingEdge:
    def test_heading_stack_pops_correctly(self):
        sections = markdown_sections(
            "# A\n\na\n\n## B\n\nb\n\n# C\n\nc\n\n## D\n\nd\n\n### E\n\ne\n"
        )
        paths = [s.section_path for s in sections if s.text.strip()]
        assert "A" in paths
        assert "A > B" in paths
        assert "C" in paths
        assert "C > D" in paths
        assert "C > D > E" in paths
