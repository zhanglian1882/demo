"""融合单元测试：对齐、置信度提升、冲突分级、单引擎不完整。"""

from __future__ import annotations

from compliance_screening.fusion import EngineFinding, fuse_findings, summarize

ENGINE_STATUS = {
    "rule": {"status": "SUCCEEDED"},
    "model": {"status": "SUCCEEDED"},
}


def _finding(
    engine: str,
    *,
    finding_id: str,
    risk: str = "medium",
    finding_type: str = "投标保证金超限",
    object_key: str = "BID-001",
    clause_ids: set[str] | None = None,
    citation: str = "ACCEPTED",
    confidence: float = 0.7,
) -> EngineFinding:
    return EngineFinding(
        engine=engine,
        finding_id=finding_id,
        stage="投标",
        object_type="Bid",
        object_key=object_key,
        finding_type=finding_type,
        risk_level=risk,
        description=f"{engine} 结论",
        confidence=confidence,
        citation_status=citation,
        citation_summary={"total": 1, "accepted": 1 if citation == "ACCEPTED" else 0},
        clause_ids=clause_ids or set(),
        clause_nos=set(),
        evidence=[{"type": "clause"}],
    )


def test_aligned_pair_boosts_confidence():
    rule = _finding("RULE", finding_id="r1", clause_ids={"c1"})
    model = _finding("MODEL", finding_id="m1", clause_ids={"c1", "c2"})
    drafts = fuse_findings([rule], [model], engine_status=ENGINE_STATUS)
    assert len(drafts) == 1
    draft = drafts[0]
    assert draft.status == "ALIGNED"
    assert draft.conflict_level == "NONE"
    assert draft.confidence > 0.8
    assert draft.requires_review is False
    assert draft.incomplete is False
    assert set(draft.rule_finding_ids) == {"r1"}
    assert set(draft.model_finding_ids) == {"m1"}


def test_risk_level_conflict_goes_to_manual_review():
    rule = _finding("RULE", finding_id="r1", risk="medium", clause_ids={"c1"})
    model = _finding("MODEL", finding_id="m1", risk="high", clause_ids={"c1"})
    draft = fuse_findings([rule], [model], engine_status=ENGINE_STATUS)[0]
    assert draft.status == "CONFLICT"
    assert draft.conflict_level == "MEDIUM"
    assert draft.requires_review is True
    assert draft.review_status == "PENDING"
    assert draft.risk_level == "high"


def test_large_risk_gap_is_high_conflict():
    rule = _finding("RULE", finding_id="r1", risk="low", clause_ids={"c1"})
    model = _finding("MODEL", finding_id="m1", risk="high", clause_ids={"c1"})
    draft = fuse_findings([rule], [model], engine_status=ENGINE_STATUS)[0]
    assert draft.status == "CONFLICT"
    assert draft.conflict_level == "HIGH"


def test_disjoint_evidence_is_medium_conflict():
    rule = _finding("RULE", finding_id="r1", clause_ids={"c1"})
    model = _finding("MODEL", finding_id="m1", clause_ids={"c9"})
    draft = fuse_findings([rule], [model], engine_status=ENGINE_STATUS)[0]
    assert draft.status == "CONFLICT"
    assert draft.conflict_level == "MEDIUM"
    assert draft.conflict["evidenceOverlap"] == 0


def test_rejected_citation_forces_high_conflict():
    rule = _finding("RULE", finding_id="r1", clause_ids={"c1"}, citation="REJECTED")
    model = _finding("MODEL", finding_id="m1", clause_ids={"c1"})
    draft = fuse_findings([rule], [model], engine_status=ENGINE_STATUS)[0]
    assert draft.status == "CONFLICT"
    assert draft.conflict_level == "HIGH"
    assert draft.citation_status == "PARTIAL"
    assert draft.requires_review is True


def test_single_engine_result_is_marked_incomplete():
    rule = _finding("RULE", finding_id="r1")
    drafts = fuse_findings([rule], [], engine_status=ENGINE_STATUS)
    assert len(drafts) == 1
    assert drafts[0].status == "RULE_ONLY"
    assert drafts[0].incomplete is True
    assert drafts[0].engine_status == ENGINE_STATUS
    assert drafts[0].conflict["missingEngine"] == "MODEL"

    summary = summarize(drafts)
    assert summary["incomplete"] == 1
    assert summary["byStatus"] == {"RULE_ONLY": 1}
