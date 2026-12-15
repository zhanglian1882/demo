"""质量闸门与融合（设计文档 Task 3 Step 3/4/6）。"""

from __future__ import annotations

import json

from compliance_core.config import REPO_ROOT
from compliance_quality.batch import evaluate_batch
from compliance_quality.normalize import normalize_name, string_similarity
from compliance_quality.ontology import load_pack_ontology


def _sample(name: str) -> dict:
    path = REPO_ROOT / "samples" / "quality" / name
    return json.loads(path.read_text(encoding="utf-8"))


def test_name_normalization_handles_width_case_space_and_punctuation():
    assert normalize_name(" 上海示例建设有限公司。") == normalize_name("上海示例建设有限公司")
    assert normalize_name("ＡＢＣ 公司") == normalize_name("abc公司")
    assert normalize_name("示例（建设）有限公司") == normalize_name("示例建设有限公司")
    assert normalize_name(None) == ""
    assert string_similarity("上海示例建设有限公司", "上海示例建设有限公司。") == 1.0
    assert 0.0 < string_similarity("上海示例建设有限公司", "上海示例建设工程有限公司") < 1.0


def test_bad_sample_is_blocked_with_all_three_categories_and_locators():
    ontology = load_pack_ontology("audit")
    result = evaluate_batch(_sample("candidates.bad.json"), ontology)
    assert result.status == "BLOCKED"
    assert result.fusion is None
    codes = {issue.code for issue in result.validation.issues}
    assert {
        "DANGLING_CLAUSE_REF",
        "MISSING_RELATION_ENDPOINT",
        "WRONG_ENDPOINT_TYPE",
        "SELF_LOOP",
        "DUPLICATE_ID",
        "UNKNOWN_RELATION_TYPE",
        "MISSING_REQUIRED_PROPERTY",
        "INVALID_DATE",
        "INVALID_AMOUNT",
        "INVALID_ENUM",
        "CARDINALITY_VIOLATION",
    } <= codes
    categories = {issue.category for issue in result.validation.issues}
    assert categories == {"CONSISTENCY", "COMPLETENESS", "FORMAT"}

    dangling = [
        issue for issue in result.validation.issues if issue.code == "DANGLING_CLAUSE_REF"
    ]
    assert any(issue.locator.get("clauseNo") == "第九十九条" for issue in dangling)
    assert any(issue.candidate_index is not None for issue in dangling)
    assert all(issue.suggestion for issue in result.validation.issues)
    assert result.validation.summary["byCategory"]["FORMAT"] > 0


def test_good_sample_passes_and_fusion_reduces_entities_and_duplicates():
    ontology = load_pack_ontology("audit")
    result = evaluate_batch(_sample("candidates.good.json"), ontology)
    assert result.status == "PASSED", [
        (issue.code, issue.message) for issue in result.validation.issues
    ]
    assert result.fusion is not None
    stats = result.fusion.stats
    assert stats["entityCountBefore"] == 11
    assert stats["entityCountAfter"] < stats["entityCountBefore"]
    assert stats["duplicateTriplesRemoved"] >= 2
    assert stats["tripleCountAfter"] < stats["tripleCountBefore"]
    assert stats["mergeGroups"] >= 1
    assert stats["conflictCandidates"] >= 1
    assert stats["conflictTriples"] >= 2
    assert stats["pendingReviewCandidates"] >= 1

    # 强标识归并：SUBJ-001 / SUBJ-002 统一社会信用代码相同
    merged = {
        entity.canonical_key: entity
        for entity in result.fusion.entities
        if entity.entity_type == "Subject"
    }
    assert "SUBJ-001" in merged
    member_keys = {member.entity_key for member in merged["SUBJ-001"].members}
    assert {"SUBJ-001", "SUBJ-002", "SUBJ-003"} <= member_keys
    assert "SUBJ-004" not in member_keys

    # 低置信相似候选单独进入人工裁决队列
    pending = [
        item
        for item in result.fusion.pending_candidates
        if item["candidateType"] == "ENTITY_MERGE"
    ]
    assert pending
    assert all(0.75 <= item["similarity"] < 0.92 for item in pending)


def test_self_loop_and_wrong_endpoint_are_blocking_errors():
    ontology = load_pack_ontology("audit")
    payload = {
        "clauses": ["第一条"],
        "entities": [
            {
                "id": "E1",
                "entityType": "Bid",
                "entityKey": "BID-2024-001",
                "properties": {"bidderName": "甲公司", "bidAmount": 100},
                "clauseNo": "第一条",
            }
        ],
        "triples": [
            {
                "id": "T1",
                "subject": {"type": "Bid", "key": "BID-2024-001"},
                "predicate": "BIDS_FOR",
                "object": {"type": "Bid", "key": "BID-2024-001"},
                "clauseNo": "第一条",
            }
        ],
    }
    result = evaluate_batch(payload, ontology)
    assert result.status == "BLOCKED"
    codes = {issue.code for issue in result.validation.issues}
    assert {"SELF_LOOP", "WRONG_ENDPOINT_TYPE"} <= codes


def test_format_checks_date_amount_enum_and_code():
    ontology = load_pack_ontology("audit")
    payload = {
        "clauses": ["第一条"],
        "entities": [
            {
                "id": "E1",
                "entityType": "Tender",
                "entityKey": "BAD-CODE",
                "properties": {"tenderMode": "PUBLIC", "publishDate": "2024-13-40"},
                "clauseNo": "第一条",
            },
            {
                "id": "E2",
                "entityType": "Bid",
                "entityKey": "BID-2024-001",
                "properties": {"bidderName": "甲公司", "bidAmount": "很多钱"},
                "clauseNo": "第一条",
            },
        ],
    }
    result = evaluate_batch(payload, ontology)
    assert result.status == "BLOCKED"
    codes = {issue.code for issue in result.validation.issues}
    assert {"INVALID_DATE", "INVALID_ENUM", "INVALID_CODE", "INVALID_AMOUNT"} <= codes
