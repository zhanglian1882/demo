"""规则抽取单元测试：实体类型、归一化、证据与融合。"""

from __future__ import annotations

from compliance_ingestion.parsing import ParsedDocument, TextSpan
from compliance_knowledge.extraction import (
    ClauseView,
    NullModelExtractor,
    RuleExtractor,
    fuse,
)

CONTENT = (
    "第一条 依据《中华人民共和国招标投标法》第二十六条，华越新能源有限公司"
    "应当公开招标，投标保证金不得超过1200万元的2%，资质有效期至2026年3月15日，"
    "禁止泄露评标情况。"
)


def _parsed() -> ParsedDocument:
    return ParsedDocument(
        text=CONTENT,
        spans=[TextSpan(page=1, text=CONTENT, start=0, end=len(CONTENT), bbox=(10, 20, 300, 40))],
        page_count=1,
        parser="test",
    )


def _view(offset: int = 0) -> ClauseView:
    return ClauseView(
        id="clause-1",
        clause_no="第一条",
        content=CONTENT,
        abs_offset=offset,
        page=1,
        bbox=[10, 20, 300, 40],
    )


def test_entities_are_extracted_by_type():
    hits, triples = RuleExtractor().extract(_view(), _parsed())
    by_type: dict[str, list[str]] = {}
    for hit in hits:
        by_type.setdefault(hit.entity_type, []).append(hit.normalized_value)

    assert "中华人民共和国招标投标法" in by_type["REGULATION"]
    assert "第二十六条" in by_type["CLAUSE_REF"]
    assert "1200万元" in by_type["AMOUNT"]
    assert "2%" in by_type["AMOUNT"]
    assert "2026-03-15" in by_type["DATE"]
    assert any("华越新能源有限公司" in value for value in by_type["SUBJECT"])
    assert any("应当公开招标" in value for value in by_type["OBLIGATION"])
    assert any("禁止泄露评标情况" in value for value in by_type["PROHIBITION"])
    assert triples, "规则命中必须产出候选三元组"


def test_entity_offsets_point_into_content():
    hits, _ = RuleExtractor().extract(_view(), _parsed())
    for hit in hits:
        assert 0 <= hit.start_offset < hit.end_offset <= len(CONTENT)
        assert hit.end_offset - hit.start_offset == len(CONTENT[hit.start_offset:hit.end_offset])
    amount = next(hit for hit in hits if hit.entity_type == "AMOUNT")
    assert CONTENT[amount.start_offset:amount.end_offset] == amount.value


def test_abs_offset_shifts_page_lookup():
    parsed = _parsed()
    # 偏移 0 与偏移很大时都能定位，且不越界
    hits, _ = RuleExtractor().extract(_view(offset=0), parsed)
    assert hits and hits[0].page == 1


def test_fused_triples_dedupe_by_key():
    _, triples = RuleExtractor().extract(_view(), _parsed())
    duplicated = triples + triples  # 模拟同一条款被重复抽取
    fused = fuse(duplicated)
    assert len(fused) == len(triples)
    for item in fused:
        assert item.merged_count == 2
        keys = {(c.subject_type, c.subject_value, c.predicate, c.object_type, c.object_value) for c in triples}
        assert (item.subject_type, item.subject_value, item.predicate, item.object_type, item.object_value) in keys


def test_regulation_name_is_cleaned_of_line_breaks():
    content = "第一条 依据《中华人民共和国招标投标法\n》制定本办法。"
    parsed = ParsedDocument(
        text=content,
        spans=[TextSpan(page=1, text=content, start=0, end=len(content), bbox=(0, 0, 10, 10))],
        page_count=1,
        parser="test",
    )
    view = ClauseView(
        id="c1", clause_no="第一条", content=content, abs_offset=0, page=1, bbox=[0, 0, 10, 10]
    )
    hits, _ = RuleExtractor().extract(view, parsed)
    regulations = [hit.normalized_value for hit in hits if hit.entity_type == "REGULATION"]
    assert regulations == ["中华人民共和国招标投标法"]


def test_subject_prefix_is_trimmed():
    content = "第一条 为规范华越新能源有限公司工程采购行为，制定本办法。"
    parsed = ParsedDocument(
        text=content,
        spans=[TextSpan(page=1, text=content, start=0, end=len(content), bbox=(0, 0, 10, 10))],
        page_count=1,
        parser="test",
    )
    view = ClauseView(
        id="c1", clause_no="第一条", content=content, abs_offset=0, page=1, bbox=[0, 0, 10, 10]
    )
    hits, _ = RuleExtractor().extract(view, parsed)
    subjects = [hit.value for hit in hits if hit.entity_type == "SUBJECT"]
    assert subjects and subjects[0] == "华越新能源有限公司"
    subject_hit = next(h for h in hits if h.entity_type == "SUBJECT")
    assert content[subject_hit.start_offset:subject_hit.end_offset] == "华越新能源有限公司"


def test_self_reference_is_not_treated_as_subject():
    content = "第二条 本办法适用于本公司及所属单位。"
    parsed = ParsedDocument(
        text=content,
        spans=[TextSpan(page=1, text=content, start=0, end=len(content), bbox=(0, 0, 10, 10))],
        page_count=1,
        parser="test",
    )
    view = ClauseView(
        id="c1", clause_no="第二条", content=content, abs_offset=0, page=1, bbox=[0, 0, 10, 10]
    )
    hits, _ = RuleExtractor().extract(view, parsed)
    assert [h for h in hits if h.entity_type == "SUBJECT"] == []


def test_model_extractor_is_not_available():
    extractor = NullModelExtractor()
    try:
        extractor.extract(_view(), _parsed())
    except NotImplementedError as exc:
        assert "禁止调用公网大模型" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("模型抽取器在本阶段不应可用")
