"""条款切分单元测试：层级、父子、路径、原文区间与退化处理。"""

from __future__ import annotations

from compliance_ingestion.clause_split import build_rows, split_clauses
from compliance_ingestion.parsing import ParsedDocument, TextSpan

LINES = [
    "测试办法（样例）",
    "第一章 总则",
    "第一条 为规范管理，制定本办法。",
    "第二条 本办法适用于所有项目。",
    "第二章 程序",
    "第一节 招标",
    "第三条 应当公开招标。",
    "（一）公告期限不得少于5个工作日。",
    "（二）公告应载明资格条件。",
    "第二节 评标",
    "第四条 评标委员会由5人组成。",
    "第三章 附则",
    "第五条 本办法自2026年1月1日起施行。",
    "  本办法由采购管理部负责解释。",
]


def _parsed(lines: list[str], page: int = 1) -> ParsedDocument:
    text = ""
    spans: list[TextSpan] = []
    cursor = 0
    for index, line in enumerate(lines):
        start = cursor
        text += line
        cursor += len(line)
        top = float(index * 20)
        spans.append(
            TextSpan(page=page, text=line, start=start, end=cursor, bbox=(10.0, top, 200.0, top + 14))
        )
        text += "\n"
        cursor += 1
    return ParsedDocument(text=text, spans=spans, page_count=page, parser="test")


def test_hierarchy_levels_and_numbers():
    clauses = split_clauses(_parsed(LINES))
    assert [c.clause_no for c in clauses] == [
        "第一章",
        "第一条",
        "第二条",
        "第二章",
        "第一节",
        "第三条",
        "（一）",
        "（二）",
        "第二节",
        "第四条",
        "第三章",
        "第五条",
    ]
    assert [c.level for c in clauses] == [0, 2, 2, 0, 1, 2, 3, 3, 1, 2, 0, 2]


def test_parent_and_path():
    clauses = split_clauses(_parsed(LINES))
    by_no = {c.clause_no: c for c in clauses}
    assert by_no["第一章"].parent_index is None
    assert by_no["第一章"].path == "0"
    assert by_no["第一条"].parent_index == 0
    assert by_no["第二章"].parent_index is None
    assert by_no["第一节"].parent_index == 3
    assert by_no["第三条"].parent_index == 4
    assert by_no["（一）"].parent_index == 5
    assert by_no["（二）"].parent_index == 5
    assert by_no["第二条"].path == "0/1"
    assert by_no["第三条"].path == "1/0/0"
    assert by_no["（一）"].path == "1/0/0/0"


def test_content_covers_text_until_next_marker():
    clauses = split_clauses(_parsed(LINES))
    first = next(c for c in clauses if c.clause_no == "第二条")
    # 无编号的续行应归入上一条款
    assert "本办法适用于所有项目。" in first.content
    third = next(c for c in clauses if c.clause_no == "第三条")
    assert third.content == "第三条 应当公开招标。"
    item = next(c for c in clauses if c.clause_no == "（一）")
    assert "公告期限不得少于5个工作日" in item.content
    assert "（二）" not in item.content


def test_char_offsets_are_valid_and_ordered():
    parsed = _parsed(LINES)
    clauses = split_clauses(parsed)
    for clause in clauses:
        assert 0 <= clause.char_start < clause.char_end <= len(parsed.text)
        assert parsed.text[clause.char_start:clause.char_end].strip() == clause.content
    starts = [c.char_start for c in clauses]
    assert starts == sorted(starts)


def test_bbox_and_page_are_mapped():
    parsed = _parsed(LINES, page=2)
    clauses = split_clauses(parsed)
    first = clauses[0]
    assert first.page == 2
    assert first.bbox is not None and len(first.bbox) == 4
    assert first.bbox[1] == 20.0  # 第一行（索引 1）的 top


def test_build_rows_backfills_parent_id():
    clauses = split_clauses(_parsed(LINES))
    rows = build_rows(clauses)
    first_article = next(row for row in rows if row["clause_no"] == "第一条")
    assert first_article["parent_id"] == clauses[0].id


def test_fallback_when_no_markers():
    parsed = _parsed(["这是一段没有条款编号的正文。", "第二段内容。"])
    clauses = split_clauses(parsed)
    assert len(clauses) == 1
    assert clauses[0].clause_no == "全文"
    assert clauses[0].level == 2
    assert clauses[0].content == parsed.text.strip()


def test_article_with_suffix():
    clauses = split_clauses(_parsed(["第一章 总则", "第八条之一 补充规定。"]))
    assert clauses[1].clause_no == "第八条之一"
    assert clauses[1].level == 2
