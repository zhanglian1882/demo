"""报告生成、版本快照、版本对比与状态机。

报告只读取已落库的融合结论与复核结论，生成时冻结：
- 模板快照（templateId/version/digest/sections/exportPolicy）；
- Findings 快照（结论、复核意见、规则版本、条款出处、引用校验）；
- 渲染后的正文与 sha256 指纹。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable, Sequence

from sqlalchemy.orm import Session

from compliance_core.enums import ReportApprovalAction, ReportStatus, ReviewDecision
from compliance_core.models import (
    Finding,
    FusedFinding,
    Project,
    Report,
    ReportApproval,
    ReportVersion,
    ScreeningRun,
    utcnow,
)
from compliance_core.repositories import (
    FindingRepository,
    FusedFindingRepository,
    ModelFindingRepository,
    ProjectRepository,
    ReportApprovalRepository,
    ReportRepository,
    ReportVersionRepository,
    ScreeningRunRepository,
)
from compliance_operations.evidence import (
    DECISION_LABELS,
    RISK_LABELS,
    clause_source_text,
    resolve_clause_sources,
)
from compliance_operations.templates import ReportTemplate, parse_template

CONCLUSION_LABELS = {
    ReviewDecision.NOT_REQUIRED.value: "无需复核",
    ReviewDecision.PENDING.value: "待复核",
    ReviewDecision.CONFIRMED.value: "确认成立",
    ReviewDecision.FALSE_POSITIVE.value: "误报，不成立",
}

RISK_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


class ReportError(Exception):
    """报告业务错误（由 API 层映射为 HTTP 错误）。"""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


def canonical_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def compute_digest(content: dict[str, Any], findings: list[dict[str, Any]]) -> str:
    payload = canonical_json({"content": content, "findings": findings})
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _iso(value: Any) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else value


def resolve_scope(
    session: Session,
    *,
    tenant_id: str,
    project_id: str,
    run_id: str | None = None,
) -> tuple[ScreeningRun | None, list[FusedFinding], list[Finding]]:
    run_repo = ScreeningRunRepository(session, tenant_id)
    run: ScreeningRun | None = None
    if run_id:
        run = run_repo.get(run_id)
        if run is None or run.project_id != project_id:
            raise ReportError("SCREENING_RUN_NOT_FOUND", "筛查运行不存在", 404)
    else:
        runs = run_repo.list_for_project(project_id, limit=1, offset=0)
        run = runs[0] if runs else None

    fused = FusedFindingRepository(session, tenant_id).list_for_project(
        project_id,
        run_id=run.id if run else None,
        limit=1000,
        offset=0,
    )
    if not fused:
        raise ReportError(
            "REPORT_NO_FINDINGS",
            "当前项目没有可纳入报告的融合结论，请先执行双引擎筛查",
            409,
        )

    finding_repo = FindingRepository(session, tenant_id)
    rule_rows = finding_repo.list(
        project_id=project_id,
        job_id=run.job_id if run is not None else None,
        limit=1000,
        offset=0,
    )
    return run, fused, rule_rows


def _rule_basis_rows(rows: Sequence[Finding]) -> list[dict[str, Any]]:
    basis: list[dict[str, Any]] = []
    for finding in rows:
        snapshot = finding.rule_snapshot or {}
        refs = (snapshot.get("legalBasis") or {}).get("clauseRefs") or []
        basis.append(
            {
                "findingId": finding.id,
                "ruleId": finding.rule_id,
                "ruleVersion": finding.rule_version,
                "ruleName": snapshot.get("name"),
                "checksum": finding.rule_checksum,
                "riskLevel": finding.risk_level,
                "findingType": finding.finding_type,
                "legalBasis": refs,
                "legalBasisText": "；".join(str(item) for item in refs),
                "ruleSnapshot": snapshot,
            }
        )
    return basis


def _finding_snapshot(
    session: Session,
    *,
    tenant_id: str,
    project_id: str,
    fused: FusedFinding,
    rule_map: dict[str, Finding],
) -> dict[str, Any]:
    rule_rows = [
        rule_map[str(item)] for item in fused.rule_finding_ids or [] if str(item) in rule_map
    ]
    model_repo = ModelFindingRepository(session, tenant_id)
    model_rows = [
        row
        for row in (
            model_repo.get(str(item)) for item in fused.model_finding_ids or []
        )
        if row is not None
    ]

    evidence_items: list[dict[str, Any] | None] = list(fused.evidence or [])
    for row in rule_rows:
        evidence_items.extend(row.evidence or [])
    for row in model_rows:
        evidence_items.extend(row.evidence or [])

    clauses = resolve_clause_sources(
        session,
        tenant_id=tenant_id,
        project_id=project_id,
        evidence_items=evidence_items,
    )
    basis = _rule_basis_rows(rule_rows)
    decision = fused.review_decision or "PENDING"
    return {
        "findingId": fused.id,
        "status": fused.status,
        "stage": fused.stage,
        "objectType": fused.object_type,
        "objectKey": fused.object_key,
        "findingType": fused.finding_type,
        "riskLevel": fused.risk_level,
        "riskLabel": RISK_LABELS.get(fused.risk_level, fused.risk_level),
        "description": fused.description,
        "confidence": fused.confidence,
        "incomplete": fused.incomplete,
        "requiresReview": fused.requires_review,
        "reviewStatus": fused.review_status,
        "reviewDecision": decision,
        "reviewDecisionLabel": DECISION_LABELS.get(decision, decision),
        "reviewConclusion": CONCLUSION_LABELS.get(decision, decision),
        "reviewOpinion": fused.review_note,
        "reviewedBy": fused.reviewed_by,
        "reviewedAt": _iso(fused.reviewed_at),
        "citationStatus": fused.citation_status,
        "citationSummary": fused.citation_summary,
        "engineStatus": fused.engine_status,
        "conflictLevel": fused.conflict_level,
        "ruleBasis": basis,
        "legalBasisText": "；".join(
            filter(None, [item["legalBasisText"] for item in basis])
        ),
        "clauses": clauses,
        "clauseSource": clause_source_text(clauses),
        "ruleFindingIds": fused.rule_finding_ids or [],
        "modelFindingIds": fused.model_finding_ids or [],
    }


def _summary(snapshots: list[dict[str, Any]]) -> dict[str, Any]:
    by_risk: dict[str, int] = {}
    by_stage: dict[str, int] = {}
    by_type: dict[str, int] = {}
    by_status: dict[str, int] = {}
    citation: dict[str, int] = {}
    review = {"confirmed": 0, "falsePositive": 0, "pending": 0, "notRequired": 0}
    for item in snapshots:
        by_risk[item["riskLevel"]] = by_risk.get(item["riskLevel"], 0) + 1
        stage = item.get("stage") or "未标注"
        by_stage[stage] = by_stage.get(stage, 0) + 1
        by_type[item["findingType"]] = by_type.get(item["findingType"], 0) + 1
        by_status[item["status"]] = by_status.get(item["status"], 0) + 1
        citation[item["citationStatus"]] = citation.get(item["citationStatus"], 0) + 1
        decision = item["reviewDecision"]
        if decision == ReviewDecision.CONFIRMED.value:
            review["confirmed"] += 1
        elif decision == ReviewDecision.FALSE_POSITIVE.value:
            review["falsePositive"] += 1
        elif decision == ReviewDecision.NOT_REQUIRED.value:
            review["notRequired"] += 1
        else:
            review["pending"] += 1
    review["reviewed"] = review["confirmed"] + review["falsePositive"]
    return {
        "total": len(snapshots),
        "byRisk": dict(sorted(by_risk.items())),
        "byStage": dict(sorted(by_stage.items())),
        "byType": dict(sorted(by_type.items())),
        "byStatus": dict(sorted(by_status.items())),
        "citation": dict(sorted(citation.items())),
        "review": review,
        "incomplete": sum(1 for item in snapshots if item["incomplete"]),
        "requiresReview": sum(1 for item in snapshots if item["requiresReview"]),
        "falsePositiveRate": round(
            review["falsePositive"] / review["reviewed"], 4
        )
        if review["reviewed"]
        else 0.0,
    }


def _variables(
    *,
    project: Project,
    run: ScreeningRun | None,
    summary: dict[str, Any],
    rule_versions: list[dict[str, Any]],
    title: str,
    template: ReportTemplate,
    generated_at: str,
) -> dict[str, Any]:
    risk_text = " / ".join(
        f"{RISK_LABELS.get(key, key)} {value}"
        for key, value in (summary.get("byRisk") or {}).items()
    )
    review = summary.get("review") or {}
    review_text = (
        f"已复核 {review.get('reviewed', 0)}/{summary.get('total', 0)}："
        f"确认 {review.get('confirmed', 0)}，误报 {review.get('falsePositive', 0)}，"
        f"待复核 {review.get('pending', 0)}"
    )
    citation_text = " / ".join(
        f"{key} {value}" for key, value in (summary.get("citation") or {}).items()
    )
    rule_text = "；".join(
        f"{item['ruleId']} v{item['version']}" for item in rule_versions
    )
    model_text = (
        f"{run.provider_name}（provider={run.provider}，isModel={run.is_model}）"
        if run is not None
        else "未关联筛查运行"
    )
    return {
        "projectName": project.name,
        "projectCode": project.code or "—",
        "projectDescription": project.description or "—",
        "domainPackId": project.domain_pack_id,
        "reportTitle": title,
        "templateName": template.name,
        "templateId": template.template_id,
        "templateVersion": template.version,
        "generatedAt": generated_at,
        "screeningDate": _iso(run.finished_at or run.created_at) if run else "—",
        "screeningRunId": run.id if run else "—",
        "screeningStatus": run.status if run else "—",
        "rulePackageVersion": rule_text or "—",
        "modelVersion": model_text,
        "findingCount": summary.get("total", 0),
        "riskDistribution": risk_text or "—",
        "reviewSummary": review_text,
        "citationSummary": citation_text or "—",
        "falsePositiveRate": f"{summary.get('falsePositiveRate', 0):.2%}",
    }


def _format_value(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (list, tuple)):
        return "；".join(_format_value(item) for item in value) or "—"
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def render_report(
    template: ReportTemplate,
    *,
    variables: dict[str, Any],
    snapshots: list[dict[str, Any]],
) -> dict[str, Any]:
    label_of = {item["name"]: item.get("label") or item["name"] for item in template.variables}
    sections: list[dict[str, Any]] = []
    for section in template.sections:
        section_type = section["type"]
        rendered: dict[str, Any] = {
            "id": section["id"],
            "type": section_type,
            "title": section.get("title") or "",
        }
        if section_type in {"cover", "key_values"}:
            fields = []
            for name in section.get("fields") or []:
                fields.append(
                    {
                        "name": name,
                        "label": label_of.get(name, name),
                        "value": _format_value(variables.get(name)),
                    }
                )
            rendered["fields"] = fields
        elif section_type == "paragraphs":
            paragraphs = []
            for text in section.get("paragraphs") or []:
                line = str(text)
                for name, value in variables.items():
                    line = line.replace(f"{{{{{name}}}}}", _format_value(value))
                paragraphs.append(line)
            rendered["paragraphs"] = paragraphs
        elif section_type == "table":
            source = str(section.get("rowsSource") or "findings")
            rows = snapshots
            columns = section.get("columns") or []
            rendered["columns"] = [
                {
                    "key": str(column["key"]),
                    "label": str(column["label"]),
                    "width": column.get("width"),
                }
                for column in columns
            ]
            rendered["rows"] = [
                {
                    str(column["key"]): (
                        str(row_index)
                        if str(column["key"]) == "index" and row.get("index") is None
                        else _format_value(row.get(column["key"]))
                    )
                    for column in columns
                }
                for row_index, row in enumerate(rows, start=1)
            ]
            rendered["source"] = source
        sections.append(rendered)
    return {
        "templateId": template.template_id,
        "templateVersion": template.version,
        "templateName": template.name,
        "reportType": template.report_type,
        "title": variables.get("reportTitle"),
        "generatedAt": variables.get("generatedAt"),
        "sections": sections,
    }


def _build(
    session: Session,
    *,
    tenant_id: str,
    project: Project,
    template: ReportTemplate,
    run_id: str | None,
    title: str,
    finding_ids: Iterable[str] | None,
) -> tuple[ScreeningRun | None, list[dict[str, Any]], dict[str, Any], dict[str, Any], list[dict[str, Any]], list[str]]:
    run, fused, rule_rows = resolve_scope(
        session, tenant_id=tenant_id, project_id=project.id, run_id=run_id
    )
    wanted = {str(item) for item in (finding_ids or []) if str(item)}
    if wanted:
        fused = [item for item in fused if item.id in wanted]
        if not fused:
            raise ReportError("REPORT_NO_FINDINGS", "筛选后没有可纳入报告的疑点", 409)
        rule_ids = {rid for item in fused for rid in (item.rule_finding_ids or [])}
        rule_rows = [row for row in rule_rows if row.id in rule_ids]

    rule_map = {row.id: row for row in rule_rows}
    snapshots = [
        _finding_snapshot(
            session,
            tenant_id=tenant_id,
            project_id=project.id,
            fused=item,
            rule_map=rule_map,
        )
        for item in fused
    ]
    if template.report_type == "RISK_LIST":
        snapshots.sort(
            key=lambda item: (
                RISK_ORDER.get(str(item.get("riskLevel")), 9),
                str(item.get("objectKey")),
            )
        )

    summary = _summary(snapshots)
    generated_at = utcnow().isoformat(timespec="seconds")
    rule_versions: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for row in rule_rows:
        key = (row.rule_id, row.rule_version)
        if key in seen:
            continue
        seen.add(key)
        rule_versions.append(
            {
                "ruleId": row.rule_id,
                "version": row.rule_version,
                "name": (row.rule_snapshot or {}).get("name"),
                "checksum": row.rule_checksum,
            }
        )
    variables = _variables(
        project=project,
        run=run,
        summary=summary,
        rule_versions=rule_versions,
        title=title,
        template=template,
        generated_at=generated_at,
    )
    content = render_report(template, variables=variables, snapshots=snapshots)
    context = {
        "variables": variables,
        "ruleVersions": rule_versions,
        "scope": {
            "projectId": project.id,
            "runId": run.id if run else None,
            "runStatus": run.status if run else None,
            "screeningDate": _iso(run.finished_at or run.created_at) if run else None,
            "provider": run.provider if run else None,
            "providerName": run.provider_name if run else None,
            "isModel": run.is_model if run else False,
        },
    }
    rule_version_ids = [str(row.id) for row in rule_rows]
    return run, snapshots, summary, context, content, rule_version_ids


def generate_report(
    session: Session,
    *,
    tenant_id: str,
    project: Project,
    template: ReportTemplate,
    run_id: str | None,
    title: str | None,
    actor_id: str | None,
    finding_ids: Iterable[str] | None = None,
) -> tuple[Report, ReportVersion]:
    report_title = (title or f"{project.name} · {template.name}").strip()[:300]
    run, snapshots, summary, context, content, rule_version_ids = _build(
        session,
        tenant_id=tenant_id,
        project=project,
        template=template,
        run_id=run_id,
        title=report_title,
        finding_ids=finding_ids,
    )
    digest = compute_digest(content, snapshots)
    report = ReportRepository(session, tenant_id).create(
        project_id=project.id,
        template_id=template.template_id,
        template_version=template.version,
        template_digest=template.digest,
        template_snapshot=template.to_snapshot(),
        report_type=template.report_type,
        title=report_title,
        screening_run_id=run.id if run else None,
        status=ReportStatus.DRAFT.value,
        version_no=1,
        filters={"findingIds": list(finding_ids or [])},
        context=context,
        summary=summary,
        rule_version_ids=rule_version_ids,
        created_by=actor_id,
    )
    version = ReportVersionRepository(session, tenant_id).create(
        report_id=report.id,
        version_no=1,
        content=content,
        findings_snapshot=snapshots,
        context=context,
        summary=summary,
        digest=digest,
        note="初始草稿",
        created_by=actor_id,
    )
    ReportRepository(session, tenant_id).update(report, current_version_id=version.id)
    return report, version


def regenerate_report(
    session: Session,
    *,
    tenant_id: str,
    report: Report,
    project: Project,
    actor_id: str | None,
    note: str | None = None,
) -> tuple[Report, ReportVersion]:
    template = parse_template(report.template_snapshot, ref=str(report.template_snapshot.get("ref") or ""))
    run_id = report.screening_run_id
    _, snapshots, summary, context, content, rule_version_ids = _build(
        session,
        tenant_id=tenant_id,
        project=project,
        template=template,
        run_id=run_id,
        title=report.title,
        finding_ids=(report.filters or {}).get("findingIds") or None,
    )
    digest = compute_digest(content, snapshots)
    version_no = ReportRepository(session, tenant_id).next_version_no(report.id)
    version = ReportVersionRepository(session, tenant_id).create(
        report_id=report.id,
        version_no=version_no,
        content=content,
        findings_snapshot=snapshots,
        context=context,
        summary=summary,
        digest=digest,
        note=note or f"重新生成 v{version_no}",
        created_by=actor_id,
    )
    ReportRepository(session, tenant_id).update(
        report,
        status=ReportStatus.DRAFT.value,
        version_no=version_no,
        current_version_id=version.id,
        context=context,
        summary=summary,
        rule_version_ids=rule_version_ids,
        reviewed_by=None,
        reviewed_at=None,
        review_opinion=None,
        approved_by=None,
        approved_at=None,
        approval_opinion=None,
    )
    return report, version


def compare_versions(
    from_version: ReportVersion, to_version: ReportVersion
) -> dict[str, Any]:
    old = {item["findingId"]: item for item in from_version.findings_snapshot or []}
    new = {item["findingId"]: item for item in to_version.findings_snapshot or []}
    added = [new[key] for key in new if key not in old]
    removed = [old[key] for key in old if key not in new]
    fields = [
        "reviewDecision",
        "reviewStatus",
        "riskLevel",
        "description",
        "findingType",
        "citationStatus",
        "status",
    ]
    changes: list[dict[str, Any]] = []
    for key in new:
        if key not in old:
            continue
        before, after = old[key], new[key]
        diff = {}
        for field in fields:
            if before.get(field) != after.get(field):
                diff[field] = {"from": before.get(field), "to": after.get(field)}
        if diff:
            changes.append(
                {
                    "findingId": key,
                    "objectType": after.get("objectType"),
                    "objectKey": after.get("objectKey"),
                    "findingType": after.get("findingType"),
                    "changes": diff,
                }
            )
    return {
        "fromVersionId": from_version.id,
        "toVersionId": to_version.id,
        "fromVersionNo": from_version.version_no,
        "toVersionNo": to_version.version_no,
        "fromDigest": from_version.digest,
        "toDigest": to_version.digest,
        "contentChanged": from_version.digest != to_version.digest,
        "summary": {
            "added": len(added),
            "removed": len(removed),
            "changed": len(changes),
            "fromTotal": len(old),
            "toTotal": len(new),
        },
        "added": added,
        "removed": removed,
        "conclusionChanges": changes,
    }


TRANSITIONS: dict[str, tuple[set[str], str]] = {
    ReportApprovalAction.SUBMIT.value: (
        {ReportStatus.DRAFT.value, ReportStatus.REJECTED.value},
        ReportStatus.PENDING_REVIEW.value,
    ),
    ReportApprovalAction.REVIEW_APPROVE.value: (
        {ReportStatus.PENDING_REVIEW.value},
        ReportStatus.REVIEWED.value,
    ),
    ReportApprovalAction.REVIEW_REJECT.value: (
        {ReportStatus.PENDING_REVIEW.value},
        ReportStatus.REJECTED.value,
    ),
    ReportApprovalAction.APPROVE.value: (
        {ReportStatus.REVIEWED.value},
        ReportStatus.APPROVED.value,
    ),
    ReportApprovalAction.REJECT.value: (
        {ReportStatus.REVIEWED.value},
        ReportStatus.REJECTED.value,
    ),
}


def transition_report(
    session: Session,
    *,
    tenant_id: str,
    report: Report,
    action: str,
    opinion: str | None,
    actor_id: str | None,
) -> ReportApproval:
    if action not in TRANSITIONS:
        raise ReportError("REPORT_ACTION_INVALID", f"未知的报告动作: {action}", 422)
    allowed, target = TRANSITIONS[action]
    if report.status not in allowed:
        raise ReportError(
            "REPORT_STATUS_INVALID",
            f"报告当前状态 {report.status} 不允许执行 {action}",
            409,
            {"status": report.status, "allowed": sorted(allowed), "action": action},
        )
    if action in {
        ReportApprovalAction.REVIEW_REJECT.value,
        ReportApprovalAction.REJECT.value,
    } and not (opinion or "").strip():
        raise ReportError("REPORT_OPINION_REQUIRED", "驳回必须填写意见", 422)
    if action == ReportApprovalAction.SUBMIT.value and not report.current_version_id:
        raise ReportError("REPORT_VERSION_MISSING", "报告没有可提交的版本", 409)

    previous = report.status
    now = utcnow()
    updates: dict[str, Any] = {"status": target}
    if action in {
        ReportApprovalAction.REVIEW_APPROVE.value,
        ReportApprovalAction.REVIEW_REJECT.value,
    }:
        updates.update(
            reviewed_by=actor_id,
            reviewed_at=now,
            review_opinion=(opinion or "").strip() or None,
        )
    if action in {
        ReportApprovalAction.APPROVE.value,
        ReportApprovalAction.REJECT.value,
    }:
        updates.update(
            approved_by=actor_id,
            approved_at=now,
            approval_opinion=(opinion or "").strip() or None,
        )
    ReportRepository(session, tenant_id).update(report, **updates)
    return ReportApprovalRepository(session, tenant_id).create(
        report_id=report.id,
        report_version_id=report.current_version_id,
        action=action,
        from_status=previous,
        to_status=target,
        opinion=(opinion or "").strip() or None,
        actor_id=actor_id,
    )


def ensure_exportable(report: Report, version: ReportVersion) -> None:
    if report.status != ReportStatus.APPROVED.value:
        raise ReportError(
            "REPORT_NOT_APPROVED",
            f"报告状态为 {report.status}，未完成复核与审批，禁止正式导出",
            409,
            {"status": report.status},
        )
    if version.report_id != report.id or version.id != report.current_version_id:
        raise ReportError(
            "REPORT_VERSION_INVALID",
            "只能导出报告当前生效版本",
            409,
            {"currentVersionId": report.current_version_id, "versionId": version.id},
        )
    expected = compute_digest(version.content, version.findings_snapshot)
    if expected != version.digest:
        raise ReportError(
            "REPORT_VERSION_TAMPERED",
            "报告版本指纹与内容不一致，禁止导出",
            409,
            {"expected": expected, "actual": version.digest},
        )
    policy = (report.template_snapshot or {}).get("exportPolicy") or {}
    if policy.get("requireReviewedFindings", True):
        pending = [
            item
            for item in version.findings_snapshot or []
            if item.get("reviewDecision") == ReviewDecision.PENDING.value
        ]
        if pending:
            raise ReportError(
                "REPORT_FINDINGS_NOT_REVIEWED",
                f"仍有 {len(pending)} 条疑点未复核，禁止正式导出",
                409,
                {
                    "pendingCount": len(pending),
                    "findingIds": [item.get("findingId") for item in pending],
                },
            )


def get_project(session: Session, tenant_id: str, project_id: str) -> Project:
    project = ProjectRepository(session, tenant_id).get(project_id)
    if project is None:
        raise ReportError("PROJECT_NOT_FOUND", "项目不存在", 404)
    return project


__all__ = [
    "CONCLUSION_LABELS",
    "RISK_ORDER",
    "ReportError",
    "canonical_json",
    "compare_versions",
    "compute_digest",
    "ensure_exportable",
    "generate_report",
    "get_project",
    "regenerate_report",
    "render_report",
    "resolve_scope",
    "transition_report",
]
