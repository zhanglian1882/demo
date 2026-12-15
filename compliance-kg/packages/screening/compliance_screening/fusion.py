"""双引擎结果融合：按项目/环节/对象/疑点类型/证据重叠对齐。

规则：
- 两引擎同一对齐键且风险等级一致、证据有重叠 → ALIGNED，置信度提升；
- 风险等级差异或证据不重叠 → CONFLICT，进入人工复核（PENDING），并按严重度分级；
- 只有单引擎命中 → RULE_ONLY / MODEL_ONLY，标记 incomplete；
- 引用校验被拒绝的结论不能被当作放行依据，必须人工复核。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

RISK_ORDER = {"low": 1, "medium": 2, "high": 3, "critical": 4}
RULE_BASE_CONFIDENCE = 0.8
CITATION_FACTORS = {
    "ACCEPTED": 1.0,
    "PARTIAL": 0.7,
    "UNCHECKED": 0.5,
    "REJECTED": 0.2,
}


@dataclass
class EngineFinding:
    engine: str
    finding_id: str
    stage: str | None
    object_type: str
    object_key: str
    finding_type: str
    risk_level: str
    description: str
    confidence: float
    citation_status: str
    citation_summary: dict[str, Any] = field(default_factory=dict)
    clause_ids: set[str] = field(default_factory=set)
    clause_nos: set[str] = field(default_factory=set)
    evidence: list[dict[str, Any]] = field(default_factory=list)

    @property
    def key(self) -> tuple[str, str, str, str]:
        return (
            (self.stage or "").strip(),
            self.object_type,
            self.object_key,
            self.finding_type,
        )


@dataclass
class FusedFindingDraft:
    stage: str | None
    object_type: str
    object_key: str
    finding_type: str
    risk_level: str
    description: str
    confidence: float
    status: str
    incomplete: bool
    requires_review: bool
    review_status: str
    review_decision: str
    conflict_level: str
    citation_status: str
    citation_summary: dict[str, Any]
    engine_status: dict[str, Any]
    rule_finding_ids: list[str]
    model_finding_ids: list[str]
    evidence: list[dict[str, Any]]
    conflict: dict[str, Any]

    def to_row(self, *, project_id: str, screening_run_id: str, job_id: str | None) -> dict[str, Any]:
        return {
            "project_id": project_id,
            "screening_run_id": screening_run_id,
            "job_id": job_id,
            "stage": self.stage,
            "object_type": self.object_type,
            "object_key": self.object_key,
            "finding_type": self.finding_type,
            "risk_level": self.risk_level,
            "description": self.description,
            "confidence": self.confidence,
            "status": self.status,
            "incomplete": self.incomplete,
            "requires_review": self.requires_review,
            "review_status": self.review_status,
            "review_decision": self.review_decision,
            "conflict_level": self.conflict_level,
            "engine_status": self.engine_status,
            "citation_status": self.citation_status,
            "citation_summary": self.citation_summary,
            "rule_finding_ids": self.rule_finding_ids,
            "model_finding_ids": self.model_finding_ids,
            "evidence": self.evidence,
            "conflict": self.conflict,
        }


def _risk_rank(level: str | None) -> int:
    return RISK_ORDER.get((level or "").lower(), 2)


def _combine_citation(statuses: list[str]) -> str:
    if not statuses:
        return "UNCHECKED"
    unique = set(statuses)
    if unique == {"ACCEPTED"}:
        return "ACCEPTED"
    if unique == {"UNCHECKED"}:
        return "UNCHECKED"
    if unique == {"REJECTED"}:
        return "REJECTED"
    if "REJECTED" in unique and unique == {"REJECTED", "UNCHECKED"}:
        return "REJECTED"
    return "PARTIAL"


def _merge_citation_summaries(items: list[EngineFinding]) -> dict[str, Any]:
    by_code: dict[str, int] = {}
    total = accepted = refused = 0
    for item in items:
        summary = item.citation_summary or {}
        total += int(summary.get("total") or 0)
        accepted += int(summary.get("accepted") or 0)
        refused += int(summary.get("rejected") or 0)
        for code, count in (summary.get("byCode") or {}).items():
            by_code[code] = by_code.get(code, 0) + int(count)
    return {
        "status": _combine_citation([item.citation_status for item in items]),
        "total": total,
        "accepted": accepted,
        "rejected": refused,
        "byCode": by_code,
    }


def _evidence_overlap(left: EngineFinding, right: EngineFinding) -> int:
    overlap = len(left.clause_ids & right.clause_ids)
    if overlap == 0:
        overlap = len(left.clause_nos & right.clause_nos)
    return overlap


def _evidence_payload(item: EngineFinding) -> dict[str, Any]:
    return {
        "engine": item.engine,
        "findingId": item.finding_id,
        "clauseIds": sorted(item.clause_ids),
        "clauseNos": sorted(item.clause_nos),
        "citationStatus": item.citation_status,
        "items": item.evidence,
    }


def _single_engine_draft(
    item: EngineFinding,
    *,
    engine_status: dict[str, Any],
) -> FusedFindingDraft:
    status = "RULE_ONLY" if item.engine == "RULE" else "MODEL_ONLY"
    factor = CITATION_FACTORS.get(item.citation_status, 0.5)
    base = RULE_BASE_CONFIDENCE if item.engine == "RULE" else item.confidence
    confidence = round(max(0.05, min(0.95, base * factor)), 3)
    requires_review = item.citation_status == "REJECTED"
    return FusedFindingDraft(
        stage=item.stage,
        object_type=item.object_type,
        object_key=item.object_key,
        finding_type=item.finding_type,
        risk_level=item.risk_level,
        description=item.description,
        confidence=confidence,
        status=status,
        incomplete=True,
        requires_review=requires_review,
        review_status="PENDING" if requires_review else "NOT_REQUIRED",
        review_decision="PENDING" if requires_review else "NOT_REQUIRED",
        conflict_level="NONE",
        citation_status=item.citation_status,
        citation_summary=_merge_citation_summaries([item]),
        engine_status=engine_status,
        rule_finding_ids=[item.finding_id] if item.engine == "RULE" else [],
        model_finding_ids=[item.finding_id] if item.engine == "MODEL" else [],
        evidence=[_evidence_payload(item)],
        conflict={
            "level": "NONE",
            "reason": f"仅 {item.engine} 引擎有结论，另一引擎无同键结果",
            "missingEngine": "MODEL" if item.engine == "RULE" else "RULE",
        },
    )


def _paired_draft(
    rule: EngineFinding,
    model: EngineFinding,
    *,
    engine_status: dict[str, Any],
) -> FusedFindingDraft:
    overlap = _evidence_overlap(rule, model)
    distance = abs(_risk_rank(rule.risk_level) - _risk_rank(model.risk_level))
    reasons: list[str] = []
    if "REJECTED" in {rule.citation_status, model.citation_status}:
        level = "HIGH"
        reasons.append("至少一个引擎的引用校验被拒绝")
    elif distance >= 2:
        level = "HIGH"
        reasons.append(f"风险等级差异过大（{rule.risk_level} vs {model.risk_level}）")
    elif overlap == 0:
        level = "MEDIUM"
        reasons.append("两引擎结论对象相同但引用证据不重叠")
    elif distance == 1:
        level = "MEDIUM"
        reasons.append(f"风险等级不一致（{rule.risk_level} vs {model.risk_level}）")
    else:
        level = "NONE"

    citation_status = _combine_citation([rule.citation_status, model.citation_status])
    highest_risk = (
        rule.risk_level
        if _risk_rank(rule.risk_level) >= _risk_rank(model.risk_level)
        else model.risk_level
    )
    description = (
        rule.description
        if _risk_rank(rule.risk_level) >= _risk_rank(model.risk_level)
        else model.description
    )
    rule_factor = CITATION_FACTORS.get(rule.citation_status, 0.5)
    model_factor = CITATION_FACTORS.get(model.citation_status, 0.5)
    if level == "NONE":
        confidence = (
            (RULE_BASE_CONFIDENCE + model.confidence) / 2
            + 0.15
            + 0.05 * min(overlap, 3)
        )
        status = "ALIGNED"
    else:
        confidence = (RULE_BASE_CONFIDENCE + model.confidence) / 2 - 0.15
        status = "CONFLICT"
    confidence = round(
        max(0.05, min(0.99, confidence * min(rule_factor, model_factor))), 3
    )
    requires_review = level != "NONE" or citation_status == "REJECTED"
    return FusedFindingDraft(
        stage=rule.stage or model.stage,
        object_type=rule.object_type,
        object_key=rule.object_key,
        finding_type=rule.finding_type,
        risk_level=highest_risk,
        description=description,
        confidence=confidence,
        status=status,
        incomplete=False,
        requires_review=requires_review,
        review_status="PENDING" if requires_review else "NOT_REQUIRED",
        review_decision="PENDING" if requires_review else "NOT_REQUIRED",
        conflict_level=level,
        citation_status=citation_status,
        citation_summary=_merge_citation_summaries([rule, model]),
        engine_status=engine_status,
        rule_finding_ids=[rule.finding_id],
        model_finding_ids=[model.finding_id],
        evidence=[_evidence_payload(rule), _evidence_payload(model)],
        conflict={
            "level": level,
            "reasons": reasons,
            "riskLevels": {"rule": rule.risk_level, "model": model.risk_level},
            "evidenceOverlap": overlap,
        },
    )


def fuse_findings(
    rule_findings: list[EngineFinding],
    model_findings: list[EngineFinding],
    *,
    engine_status: dict[str, Any],
) -> list[FusedFindingDraft]:
    rule_by_key: dict[tuple[str, str, str, str], list[EngineFinding]] = {}
    for item in rule_findings:
        rule_by_key.setdefault(item.key, []).append(item)
    model_by_key: dict[tuple[str, str, str, str], list[EngineFinding]] = {}
    for item in model_findings:
        model_by_key.setdefault(item.key, []).append(item)

    drafts: list[FusedFindingDraft] = []
    for key in sorted(set(rule_by_key) | set(model_by_key)):
        rules = rule_by_key.get(key, [])
        models = model_by_key.get(key, [])
        if rules and models:
            # 同键多命中时按风险降序配对，剩余按单引擎处理
            rules.sort(key=lambda item: (-_risk_rank(item.risk_level), item.finding_id))
            models.sort(key=lambda item: (-_risk_rank(item.risk_level), item.finding_id))
            for index in range(min(len(rules), len(models))):
                drafts.append(_paired_draft(rules[index], models[index], engine_status=engine_status))
            for item in rules[len(models):]:
                drafts.append(_single_engine_draft(item, engine_status=engine_status))
            for item in models[len(rules):]:
                drafts.append(_single_engine_draft(item, engine_status=engine_status))
        else:
            for item in rules:
                drafts.append(_single_engine_draft(item, engine_status=engine_status))
            for item in models:
                drafts.append(_single_engine_draft(item, engine_status=engine_status))
    drafts.sort(key=lambda item: (-_risk_rank(item.risk_level), -item.confidence, item.object_key))
    return drafts


def summarize(drafts: list[FusedFindingDraft]) -> dict[str, Any]:
    by_status: dict[str, int] = {}
    by_conflict: dict[str, int] = {}
    for draft in drafts:
        by_status[draft.status] = by_status.get(draft.status, 0) + 1
        by_conflict[draft.conflict_level] = by_conflict.get(draft.conflict_level, 0) + 1
    return {
        "total": len(drafts),
        "byStatus": by_status,
        "byConflictLevel": by_conflict,
        "requiresReview": sum(1 for draft in drafts if draft.requires_review),
        "incomplete": sum(1 for draft in drafts if draft.incomplete),
        "aligned": by_status.get("ALIGNED", 0),
        "conflicts": by_status.get("CONFLICT", 0),
    }


__all__ = [
    "CITATION_FACTORS",
    "EngineFinding",
    "FusedFindingDraft",
    "RISK_ORDER",
    "RULE_BASE_CONFIDENCE",
    "fuse_findings",
    "summarize",
]
