"""切块血缘不变量（FR-1.3 / NFR-M1 重点单测，design.md §6.2）。"""

from __future__ import annotations

from knowhub.services.chunking import (
    MAX_CHARS,
    OVERLAP_CHARS,
    Section,
    chunk_sections,
    join_sections,
    markdown_sections,
)

LONG_CN = (
    "空压机巡检作业规范。每日开机前检查油位与油温，确认在标准范围内。"
    "运行期间每两小时记录一次排气压力与排气温度，异常波动立即停机检查。"
    "轴承温度上限为六十五摄氏度，超过上限应切换备用设备并通知维修班组。"
    "每周清洁进气过滤器滤芯，每月更换油气分离器芯并做记录归档。"
) * 20  # 长中文文本（约 5000 字）


def _sections_from(text: str) -> list[Section]:
    return [Section(text=text, page=None, section_path=None)]


class TestChunkInvariants:
    def test_chunks_are_exact_slices_of_fulltext(self):
        sections = _sections_from(LONG_CN)
        full = join_sections(sections)
        for span in chunk_sections(sections):
            assert span.text == full[span.char_start : span.char_end]

    def test_coverage_no_gap(self):
        """按序拼接（允许重叠、不允许缺失）必须覆盖全部非空字符区间。"""
        sections = _sections_from(LONG_CN)
        full = join_sections(sections)
        spans = chunk_sections(sections)
        covered = 0
        prev_end = 0
        for span in spans:
            assert span.char_start <= span.char_end
            assert span.char_start < span.char_end  # 无空块
            covered += span.char_end - max(span.char_start, prev_end)
            prev_end = max(prev_end, span.char_end)
        assert covered == len(full)

    def test_offsets_monotonic_and_seq_contiguous(self):
        spans = chunk_sections(_sections_from(LONG_CN))
        starts = [s.char_start for s in spans]
        assert starts == sorted(starts)
        assert [s.seq for s in spans] == list(range(len(spans)))

    def test_overlap_between_adjacent_chunks(self):
        spans = chunk_sections(_sections_from(LONG_CN))
        assert len(spans) >= 2
        for prev, nxt in zip(spans, spans[1:]):
            overlap = prev.char_end - nxt.char_start
            if overlap > 0:
                assert overlap <= OVERLAP_CHARS + 50  # 断点对齐容差
                # 重叠区文本必须一致（都是原文切片）
                assert prev.text[-overlap:] == nxt.text[:overlap]

    def test_chunk_size_bounds(self):
        for span in chunk_sections(_sections_from(LONG_CN)):
            assert len(span.text) <= MAX_CHARS

    def test_short_text_single_chunk(self):
        spans = chunk_sections(_sections_from("很短的文本"))
        assert len(spans) == 1
        assert spans[0].text == "很短的文本"
        assert (spans[0].char_start, spans[0].char_end) == (0, 5)

    def test_multi_section_offsets_span_join_separator(self):
        sections = [
            Section(text="第一段内容" * 100, page=1, section_path="p1"),
            Section(text="第二段内容" * 100, page=2, section_path="p2"),
        ]
        full = join_sections(sections)
        spans = chunk_sections(sections)
        assert spans, "必须产出切块"
        for span in spans:
            assert span.text == full[span.char_start : span.char_end]
        # 两个 section 的块各自携带页码/章节路径
        p1_spans = [s for s in spans if s.section_path == "p1"]
        p2_spans = [s for s in spans if s.section_path == "p2"]
        assert p1_spans and p2_spans
        assert all(s.page == 1 for s in p1_spans)
        assert all(s.page == 2 for s in p2_spans)


class TestMarkdownSections:
    def test_atx_headings_build_section_path(self):
        md = (
            "# 总则\n\n"
            "总则内容甲。\n\n"
            "## 日常点检\n\n"
            "点检内容乙。\n\n"
            "### 记录\n\n"
            "记录内容丙。\n\n"
            "# 附录\n\n"
            "附录内容丁。\n"
        )
        sections = markdown_sections(md)
        paths = [s.section_path for s in sections if s.text.strip()]
        texts = [s.text for s in sections if s.text.strip()]
        joined = "\n\n".join(texts)
        assert "总则内容甲" in joined and "附录内容丁" in joined
        assert any(p and p.startswith("总则") and "日常点检" in p for p in paths)
        assert any(p == "总则 > 日常点检 > 记录" for p in paths)
        assert any(p == "附录" for p in paths)

    def test_content_before_first_heading_has_null_path(self):
        sections = markdown_sections("开头无标题内容。\n\n# 一级\n\n正文。")
        assert sections[0].section_path is None
        assert "开头无标题内容" in sections[0].text
