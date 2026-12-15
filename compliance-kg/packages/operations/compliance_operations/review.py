"""人工复核工作台：列表、详情聚合、确认/误报/补充说明与批量复核。"""

from __future__ import annotations

from typing import Any, Sequence

from sqlalchemy.orm import Session

from compliance_core.enums import ReviewAction, ReviewDecision
from compliance_core.models import (
    FusedFinding,
    utcnow,
)
from compliance_core.repositories import (
    CitationCheckRepository,
    FindingRepository,
    FusedFindingRepository,
    InferenceTraceRepository,
    ModelFindingRepository,
    ReviewBatchRepository,
    ReviewRecordRepository,
)
from compliance_operations.evidence import (
    DECISION_LABELS,
    RISK_LABELS,
    resolve_clause_sources,
    rule_basis,
)

TARGET_TYPE = "FUSED_FINDING"


class ReviewError(Exception):
    """复核业务错误（由 API 层映射为 HTTP 错误）。"""

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def decision_of(finding: FusedFinding) -> str:
    """读取复核结论；兼容第六阶段只写 review_status 的数据。"""
    value = (finding.review_decision or "").strip()
    if value:
        return value
    mapping = {
        "APPROVED": ReviewDecision.CONFIRMED.value,
        "REJECTED": ReviewDecision.FALSE_POSITIVE.value,
        "PENDING": ReviewDecision.PENDING.value,
        "NOT_REQUIRED": ReviewDecision.NOT_REQUIRED.value,
    }
    return mapping.get(finding.review_status, ReviewDecision.PENDING.value)


def _review_status_for(decision: str) -> str:
    return {
        ReviewDecision.CONFIRMED.value: "APPROVED",
        ReviewDecision.FALSE_POSITIVE.value: "REJECTED",
        ReviewDecision.PENDING.value: "PENDING",
        ReviewDecision.NOT_REQUIRED.value: "NOT_REQUIRED",
    }[decision]


def item_payload(finding: FusedFinding) -> dict[str, Any]:
    decision = decision_of(finding)
    return {
        "id": finding.id,
        "projectId": finding.project_id,
        "screeningRunId": finding.screening_run_id,
        "jobId": finding.job_id,
        "stage": finding.stage,
        "objectType": finding.object_type,
        "objectKey": finding.object_key,
        "findingType": finding.finding_type,
        "riskLevel": finding.risk_level,
        "riskLabel": RISK_LABELS.get(finding.risk_level, finding.risk_level),
        "description": finding.description,
        "confidence": finding.confidence,
        "status": finding.status,
        "incomplete": finding.incomplete,
        "requiresReview": finding.requires_review,
        "reviewStatus": finding.review_status,
        "reviewDecision": decision,
        "reviewDecisionLabel": DECISION_LABELS.get(decision, decision),
        "reviewNote": finding.review_note,
        "reviewedBy": finding.reviewed_by,
        "reviewedAt": finding.reviewed_at,
        "conflictLevel": finding.conflict_level,
        "engineStatus": finding.engine_status,
        "citationStatus": finding.citation_status,
        "citationSummary": finding.citation_summary,
        "ruleFindingIds": finding.rule_finding_ids,
        "modelFindingIds": finding.model_finding_ids,
        "evidence": finding.evidence,
        "conflict": finding.conflict,
        "createdAt": finding.created_at,
        "updatedAt": finding.updated_at,
    }


def list_items(
    session: Session,
    *,
    tenant_id: str,
    project_id: str,
    stage: str | None = None,
    risk_level: str | None = None,
    review_status: str | None = None,
    fused_status: str | None = None,
    keyword: str | None = None,
    run_id: str | None = None,
    requires_review: bool | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    rows = FusedFindingRepository(session, tenant_id).list_for_project(
        project_id,
        stage=stage,
        risk_level=risk_level,
        review_decision=review_status,
        status=fused_status,
        keyword=keyword,
        run_id=run_id,
        requires_review=requires_review,
        limit=limit,
        offset=offset,
    )
    return [item_payload(row) for row in rows]


def _history(session: Session, tenant_id: str, finding_id: str) -> list[dict[str, Any]]:
    records = ReviewRecordRepository(session, tenant_id).list_for_target(
        TARGET_TYPE, finding_id
    )
    return [
        {
            "id": record.id,
            "batchId": record.batch_id,
            "action": record.action,
            "fromStatus": record.from_status,
            "toStatus": record.to_status,
            "opinion": record.opinion,
            "actorId": record.actor_id,
            "snapshot": record.snapshot,
            "createdAt": record.created_at,
        }
        for record in records
    ]


def detail(session: Session, *, tenant_id: str, finding: FusedFinding) -> dict[str, Any]:
    """聚合详情：原文、规则/模型依据、推理链回放、引用校验与复核历史。"""
    rule_findings = []
    finding_repo = FindingRepository(session, tenant_id)
    for finding_id in finding.rule_finding_ids or []:
        row = finding_repo.get(str(finding_id))
        if row is not None:
            rule_findings.append(row)

    model_findings = []
    model_repo = ModelFindingRepository(session, tenant_id)
    for finding_id in finding.model_finding_ids or []:
        row = model_repo.get(str(finding_id))
        if row is not None:
            model_findings.append(row)

    checks = CitationCheckRepository(session, tenant_id).list_for_fused(finding.id)
    traces = []
    trace_repo = InferenceTraceRepository(session, tenant_id)
    for row in rule_findings:
        traces.extend(trace_repo.list_for_finding(row.id))

    evidence_items: list[dict[str, Any] | None] = list(finding.evidence or [])
    for row in rule_findings:
        evidence_items.extend(row.evidence or [])
    for row in model_findings:
        evidence_items.extend(row.evidence or [])
    for check in checks:
        evidence_items.append(
            {
                "clauseId": check.clause_id,
                "clauseNo": check.clause_no,
                "documentId": check.document_id,
                "page": check.page,
                "bbox": check.bbox,
                "paragraphIndex": check.paragraph_index,
                "quote": check.quote,
            }
        )

    clauses = resolve_clause_sources(
        session,
        tenant_id=tenant_id,
        project_id=finding.project_id,
        evidence_items=evidence_items,
    )

    return {
        "item": item_payload(finding),
        "clauses": clauses,
        "ruleFindings": [_finding_payload(row) for row in rule_findings],
        "ruleBasis": rule_basis(
            session, tenant_id=tenant_id, rule_finding_ids=finding.rule_finding_ids or []
        ),
        "modelFindings": [_model_payload(row) for row in model_findings],
        "traces": [_trace_payload(row) for row in traces],
        "citationChecks": [_check_payload(row) for row in checks],
        "history": _history(session, tenant_id, finding.id),
    }


def apply_action(
    session: Session,
    *,
    tenant_id: str,
    finding: FusedFinding,
    action: str,
    opinion: str | None,
    actor_id: str | None,
    batch_id: str | None = None,
) -> dict[str, Any]:
    """执行一次复核动作并留痕；返回新的复核记录。"""
    if action not in {item.value for item in ReviewAction}:
        raise ReviewError(
            "REVIEW_ACTION_INVALID",
            f"未知的复核动作: {action}",
            422,
        )
    opinion = (opinion or "").strip() or None
    if action in {ReviewAction.FALSE_POSITIVE.value, ReviewAction.SUPPLEMENT.value}:
        if not opinion:
            raise ReviewError(
                "REVIEW_OPINION_REQUIRED",
                "误报与补充说明必须填写复核意见",
                422,
            )
    if action == ReviewAction.REOPEN.value and decision_of(finding) not in {
        ReviewDecision.CONFIRMED.value,
        ReviewDecision.FALSE_POSITIVE.value,
    }:
        raise ReviewError(
            "REVIEW_REOPEN_INVALID",
            "只有已确认或已误报的疑点才能重新打开",
            409,
        )

    previous = decision_of(finding)
    if action == ReviewAction.CONFIRM.value:
        target = ReviewDecision.CONFIRMED.value
    elif action == ReviewAction.FALSE_POSITIVE.value:
        target = ReviewDecision.FALSE_POSITIVE.value
    elif action == ReviewAction.REOPEN.value:
        target = ReviewDecision.PENDING.value
    else:
        target = previous

    now = utcnow()
    updates: dict[str, Any] = {"review_decision": target}
    if action == ReviewAction.SUPPLEMENT.value:
        updates["review_note"] = opinion
        updates["reviewed_by"] = actor_id
        updates["reviewed_at"] = now
    else:
        updates["review_note"] = opinion
        updates["reviewed_by"] = actor_id
        updates["reviewed_at"] = now
        updates["review_status"] = _review_status_for(target)
        if action == ReviewAction.REOPEN.value:
            updates["requires_review"] = True
        if batch_id:
            updates["review_batch_id"] = batch_id
    FusedFindingRepository(session, tenant_id).update(finding, **updates)

    record = ReviewRecordRepository(session, tenant_id).create(
        project_id=finding.project_id,
        target_type=TARGET_TYPE,
        target_id=finding.id,
        batch_id=batch_id,
        action=action,
        from_status=previous,
        to_status=target,
        opinion=opinion,
        actor_id=actor_id,
        snapshot={
            "objectType": finding.object_type,
            "objectKey": finding.object_key,
            "findingType": finding.finding_type,
            "riskLevel": finding.risk_level,
            "fusedStatus": finding.status,
            "citationStatus": finding.citation_status,
            "requiresReview": finding.requires_review,
        },
    )
    return {
        "id": record.id,
        "batchId": record.batch_id,
        "action": record.action,
        "fromStatus": record.from_status,
        "toStatus": record.to_status,
        "opinion": record.opinion,
        "actorId": record.actor_id,
        "createdAt": record.created_at,
    }


def batch_action(
    session: Session,
    *,
    tenant_id: str,
    project_id: str,
    target_ids: Sequence[str],
    action: str,
    opinion: str | None,
    actor_id: str | None,
) -> dict[str, Any]:
    if not target_ids:
        raise ReviewError("REVIEW_TARGETS_EMPTY", "批量复核至少选择一个疑点", 422)
    if action not in {item.value for item in ReviewAction}:
        raise ReviewError("REVIEW_ACTION_INVALID", f"未知的复核动作: {action}", 422)
    opinion = (opinion or "").strip() or None
    if action in {ReviewAction.FALSE_POSITIVE.value, ReviewAction.SUPPLEMENT.value} and not opinion:
        raise ReviewError("REVIEW_OPINION_REQUIRED", "误报与补充说明必须填写复核意见", 422)

    unique_ids: list[str] = []
    for target_id in target_ids:
        text = str(target_id).strip()
        if text and text not in unique_ids:
            unique_ids.append(text)

    batch = ReviewBatchRepository(session, tenant_id).create(
        project_id=project_id,
        action=action,
        target_count=len(unique_ids),
        succeeded_count=0,
        skipped_count=0,
        opinion=opinion,
        actor_id=actor_id,
        detail={},
    )
    repo = FusedFindingRepository(session, tenant_id)
    records: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    for target_id in unique_ids:
        finding = repo.get(target_id)
        if finding is None or finding.project_id != project_id:
            skipped.append({"targetId": target_id, "reason": "NOT_FOUND"})
            continue
        try:
            record = apply_action(
                session,
                tenant_id=tenant_id,
                finding=finding,
                action=action,
                opinion=opinion,
                actor_id=actor_id,
                batch_id=batch.id,
            )
        except ReviewError as exc:
            skipped.append({"targetId": target_id, "reason": exc.code})
            continue
        records.append(record)

    if not records:
        raise ReviewError("REVIEW_TARGET_NOT_FOUND", "批量复核没有可处理的目标", 404)

    batch.succeeded_count = len(records)
    batch.skipped_count = len(skipped)
    batch.detail = {"recordIds": [row["id"] for row in records], "skipped": skipped}
    session.flush()

    return {
        "batchId": batch.id,
        "projectId": project_id,
        "action": action,
        "targetCount": batch.target_count,
        "succeededCount": batch.succeeded_count,
        "skippedCount": batch.skipped_count,
        "opinion": batch.opinion,
        "actorId": batch.actor_id,
        "recordIds": [row["id"] for row in records],
        "skipped": skipped,
        "records": records,
        "createdAt": batch.created_at,
    }


def _finding_payload(row: Any) -> dict[str, Any]:
    return {
        "id": row.id,
        "projectId": row.project_id,
        "screeningJobId": row.screening_job_id,
        "objectType": row.object_type,
        "objectKey": row.object_key,
        "findingType": row.finding_type,
        "riskLevel": row.risk_level,
        "description": row.description,
        "ruleDefinitionId": row.rule_definition_id,
        "ruleVersionId": row.rule_version_id,
        "ruleId": row.rule_id,
        "ruleVersion": row.rule_version,
        "ruleChecksum": row.rule_checksum,
        "priority": row.priority,
        "status": row.status,
        "ruleSnapshot": row.rule_snapshot,
        "evidence": row.evidence,
        "createdAt": row.created_at,
    }


def _model_payload(row: Any) -> dict[str, Any]:
    return {
        "id": row.id,
        "projectId": row.project_id,
        "screeningRunId": row.screening_run_id,
        "jobId": row.job_id,
        "provider": row.provider,
        "providerName": row.provider_name,
        "isModel": row.is_model,
        "objectType": row.object_type,
        "objectKey": row.object_key,
        "stage": row.stage,
        "findingType": row.finding_type,
        "riskLevel": row.risk_level,
        "description": row.description,
        "confidence": row.confidence,
        "evidence": row.evidence,
        "citationStatus": row.citation_status,
        "citationSummary": row.citation_summary,
        "raw": row.raw,
        "createdAt": row.created_at,
    }


def _trace_payload(row: Any) -> dict[str, Any]:
    return {
        "id": row.id,
        "projectId": row.project_id,
        "screeningJobId": row.screening_job_id,
        "findingId": row.finding_id,
        "ruleDefinitionId": row.rule_definition_id,
        "ruleVersionId": row.rule_version_id,
        "ruleId": row.rule_id,
        "ruleVersion": row.rule_version,
        "ruleChecksum": row.rule_checksum,
        "objectType": row.object_type,
        "objectKey": row.object_key,
        "findingType": row.finding_type,
        "decision": row.decision,
        "reason": row.reason,
        "suppressedByTraceId": row.suppressed_by_trace_id,
        "stepCount": row.step_count,
        "steps": row.steps,
        "factSnapshot": row.fact_snapshot,
        "legalBasis": row.legal_basis,
        "engine": row.engine,
        "createdAt": row.created_at,
    }


def _check_payload(row: Any) -> dict[str, Any]:
    return {
        "id": row.id,
        "projectId": row.project_id,
        "screeningRunId": row.screening_run_id,
        "fusedFindingId": row.fused_finding_id,
        "targetType": row.target_type,
        "targetId": row.target_id,
        "clauseId": row.clause_id,
        "clauseNo": row.clause_no,
        "documentId": row.document_id,
        "versionNo": row.version_no,
        "page": row.page,
        "bbox": row.bbox,
        "paragraphIndex": row.paragraph_index,
        "quote": row.quote,
        "existenceOk": row.existence_ok,
        "consistencyOk": row.consistency_ok,
        "coordinateOk": row.coordinate_ok,
        "accepted": row.accepted,
        "issues": row.issues,
        "createdAt": row.created_at,
    }


__all__ = [
    "ReviewError",
    "TARGET_TYPE",
    "apply_action",
    "batch_action",
    "decision_of",
    "detail",
    "item_payload",
    "list_items",
]
