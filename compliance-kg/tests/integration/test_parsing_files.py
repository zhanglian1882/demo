"""真实文件解析测试：样例 PDF（2 页，带 bbox）与 DOCX（段落序号）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from compliance_ingestion.clause_split import split_clauses
from compliance_ingestion.parsing import ParseError, parse_document


def test_parse_sample_pdf(sample_pdf: Path):
    parsed = parse_document(sample_pdf.read_bytes(), sample_pdf.name)
    assert parsed.parser == "pymupdf"
    assert parsed.page_count == 2
    assert "工程采购管理办法" in parsed.text
    assert "第一章 总则" in parsed.text

    with_bbox = [span for span in parsed.spans if span.bbox is not None]
    assert with_bbox, "PDF 解析必须保留行级 bbox"
    assert {span.page for span in with_bbox} == {1, 2}
    for span in with_bbox:
        x0, y0, x1, y1 = span.bbox
        assert x0 < x1 and y0 < y1


def test_pdf_clause_pages_are_split_across_pages(sample_pdf: Path):
    parsed = parse_document(sample_pdf.read_bytes(), sample_pdf.name)
    clauses = split_clauses(parsed)
    assert len(clauses) >= 15
    pages = {clause.page for clause in clauses if clause.page}
    assert pages == {1, 2}, f"条款应分布在第 1、2 页，实际 {pages}"
    chapter_two = next(c for c in clauses if c.clause_no == "第二章")
    assert chapter_two.page == 2


def test_parse_sample_docx(sample_docx: Path):
    parsed = parse_document(sample_docx.read_bytes(), sample_docx.name)
    assert parsed.parser == "python-docx"
    assert parsed.page_count == 1
    assert "第一章 总则" in parsed.text
    assert parsed.spans, "DOCX 必须解析出段落"
    assert any(span.paragraph is not None for span in parsed.spans)
    assert any("DOCX 无分页信息" in warning for warning in parsed.warnings)

    clauses = split_clauses(parsed)
    assert len(clauses) >= 15
    # DOCX 无 bbox，只能定位到段落
    assert all(clause.bbox is None for clause in clauses)
    assert all(clause.page == 1 for clause in clauses)


def test_unsupported_extension_is_rejected():
    with pytest.raises(ParseError, match="不支持的文件类型"):
        parse_document(b"hello", "notes.txt", "text/plain")


def test_corrupt_pdf_is_rejected():
    with pytest.raises(ParseError):
        parse_document(b"%PDF-1.4 broken content", "broken.pdf", "application/pdf")


def test_empty_file_is_rejected():
    with pytest.raises(ParseError, match="文件内容为空"):
        parse_document(b"", "empty.pdf", "application/pdf")
