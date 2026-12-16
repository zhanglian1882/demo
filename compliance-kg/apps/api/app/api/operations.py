"""人工复核、报告、审批、导出与运营统计接口（第七阶段）。"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.deps import (
    TenantContext,
    get_session,
    get_settings_dep,
    require_permission,
    require_tenant,
)
from app.errors import ApiError
from app.schemas import (
    OperationsStatsOut,
    ReportApprovalOut,
    ReportCompareOut,
    ReportCreateIn,
    ReportDetailOut,
    ReportExportIn,
    ReportExportOut,
    ReportOpinionIn,
    ReportOut,
    ReportStatusActionIn,
    ReportTemplateOut,
    ReportVersionDetailOut,
    ReportVersionOut,
    ReviewActionIn,
    ReviewActionOut,
    ReviewBatchIn,
    ReviewBatchOut,
    ReviewItemOut,
    ReviewRecordOut,
    ReviewTargetDetailOut,
)
from compliance_core.config import Settings
from compliance_core.models import Report, ReportExport, ReportVersion
from compliance_core.repositories import (
    AuditLogRepository,
    FusedFindingRepository,
    ProjectRepository,
    ReportApprovalRepository,
    ReportExportRepository,
    ReportRepository,
    ReportVersionRepository,
    ReviewRecordRepository,
    ScreeningRunRepository,
)
from compliance_operations.exporters import (
    ExportError,
    PdfFontUnavailable,
    export_document,
)
from compliance_operations.reports import (
    ReportError,
    compare_versions,
    ensure_exportable,
    generate_report,
    regenerate_report,
    transition_report,
)
from compliance_operations.review import (
    ReviewError,
    apply_action,
    batch_action,
    detail as review_detail,
    item_payload,
    list_items,
)
from compliance_operations.stats import project_stats
from compliance_operations.templates import (
    ReportTemplateError,
    get_template,
    load_report_templates,
)

router = APIRouter(prefix="/v1", tags=["review-reports"])


def _require_project(session: Session, tenant_id: str, project_id: str):
    project = ProjectRepository(session, tenant_id).get(project_id)
    if project is None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


def _raise_review(exc: ReviewError) -> None:
    raise ApiError(exc.status_code, exc.code, exc.message)


def _raise_report(exc: ReportError) -> None:
    raise ApiError(exc.status_code, exc.code, exc.message, exc.details or None)


def _fused(session: Session, tenant_id: str, finding_id: str):
    finding = FusedFindingRepository(session, tenant_id).get(finding_id)
    if finding is None:
        raise ApiError(404, "REVIEW_TARGET_NOT_FOUND", "复核目标不存在")
    return finding


def _report(session: Session, tenant_id: str, report_id: str) -> Report:
    report = ReportRepository(session, tenant_id).get(report_id)
    if report is None:
        raise ApiError(404, "REPORT_NOT_FOUND", "报告不存在")
    return report


def _export_out(row: ReportExport) -> ReportExportOut:
    data = ReportExportOut.model_validate(row)
    data.download_url = (
        f"/v1/report-exports/{row.id}/download"
        if row.status == "SUCCEEDED" and row.relative_path
        else None
    )
    return data


def _report_detail(
    session: Session, tenant_id: str, report: Report
) -> ReportDetailOut:
    versions = ReportVersionRepository(session, tenant_id).list_for_report(report.id)
    approvals = ReportApprovalRepository(session, tenant_id).list_for_report(report.id)
    exports = ReportExportRepository(session, tenant_id).list_for_report(report.id)
    current = None
    if report.current_version_id:
        current_row = ReportVersionRepository(session, tenant_id).get(
            report.current_version_id
        )
        if current_row is not None:
            current = ReportVersionDetailOut.model_validate(current_row)
    return ReportDetailOut(
        **ReportOut.model_validate(report).model_dump(),
        versions=[ReportVersionOut.model_validate(row) for row in versions],
        approvals=[ReportApprovalOut.model_validate(row) for row in approvals],
        exports=[_export_out(row) for row in exports],
        current_version=current,
    )


# ---------------------------------------------------------------- 复核
@router.get(
    "/projects/{project_id}/review/items",
    response_model=list[ReviewItemOut],
    summary="复核工作台：疑点列表（项目/环节/风险/复核状态/关键词筛选）",
)
def list_review_items(
    project_id: str,
    stage: str | None = Query(default=None),
    risk_level: str | None = Query(default=None, alias="riskLevel"),
    review_status: str | None = Query(default=None, alias="reviewStatus"),
    fused_status: str | None = Query(default=None, alias="status"),
    keyword: str | None = Query(default=None),
    run_id: str | None = Query(default=None, alias="runId"),
    requires_review: bool | None = Query(default=None, alias="requiresReview"),
    limit: int = Query(default=100, ge=1, le=300),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(require_permission("view")),
    session: Session = Depends(get_session),
) -> list[ReviewItemOut]:
    _require_project(session, ctx.tenant_id, project_id)
    rows = list_items(
        session,
        tenant_id=ctx.tenant_id,
        project_id=project_id,
        stage=stage,
        risk_level=risk_level,
        review_status=review_status,
        fused_status=fused_status,
        keyword=keyword,
        run_id=run_id,
        requires_review=requires_review,
        limit=limit,
        offset=offset,
    )
    return [ReviewItemOut.model_validate(row) for row in rows]


@router.get(
    "/review/items/{finding_id}",
    response_model=ReviewTargetDetailOut,
    summary="复核详情：条款原文、规则/模型依据、推理链回放、引用校验与复核历史",
)
def get_review_item(
    finding_id: str,
    ctx: TenantContext = Depends(require_permission("view")),
    session: Session = Depends(get_session),
) -> ReviewTargetDetailOut:
    finding = _fused(session, ctx.tenant_id, finding_id)
    return ReviewTargetDetailOut.model_validate(
        review_detail(session, tenant_id=ctx.tenant_id, finding=finding)
    )


@router.post(
    "/review/items/{finding_id}/actions",
    response_model=ReviewActionOut,
    summary="复核动作：确认 / 误报 / 补充说明 / 重新打开",
)
def review_action(
    finding_id: str,
    payload: ReviewActionIn,
    ctx: TenantContext = Depends(require_permission("review")),
    session: Session = Depends(get_session),
) -> ReviewActionOut:
    finding = _fused(session, ctx.tenant_id, finding_id)
    try:
        record = apply_action(
            session,
            tenant_id=ctx.tenant_id,
            finding=finding,
            action=payload.action,
            opinion=payload.opinion,
            actor_id=ctx.actor_id,
        )
    except ReviewError as exc:
        _raise_review(exc)
    AuditLogRepository(session, ctx.tenant_id).record(
        action=f"review.{payload.action.lower()}",
        object_type="FusedFinding",
        object_id=finding.id,
        actor_id=ctx.actor_id,
        detail={
            "projectId": finding.project_id,
            "fromStatus": record["fromStatus"],
            "toStatus": record["toStatus"],
            "opinion": record["opinion"],
        },
    )
    return ReviewActionOut(
        item=ReviewItemOut.model_validate(item_payload(finding)),
        record=ReviewRecordOut.model_validate(record),
    )


@router.post(
    "/projects/{project_id}/review/batch",
    response_model=ReviewBatchOut,
    summary="批量复核：一次操作多个疑点，逐条留痕",
)
def review_batch(
    project_id: str,
    payload: ReviewBatchIn,
    ctx: TenantContext = Depends(require_permission("review")),
    session: Session = Depends(get_session),
) -> ReviewBatchOut:
    _require_project(session, ctx.tenant_id, project_id)
    try:
        result = batch_action(
            session,
            tenant_id=ctx.tenant_id,
            project_id=project_id,
            target_ids=payload.target_ids,
            action=payload.action,
            opinion=payload.opinion,
            actor_id=ctx.actor_id,
        )
    except ReviewError as exc:
        _raise_review(exc)
    AuditLogRepository(session, ctx.tenant_id).record(
        action="review.batch",
        object_type="ReviewBatch",
        object_id=result["batchId"],
        actor_id=ctx.actor_id,
        detail={
            "projectId": project_id,
            "action": payload.action,
            "targetCount": result["targetCount"],
            "succeededCount": result["succeededCount"],
            "skippedCount": result["skippedCount"],
        },
    )
    return ReviewBatchOut.model_validate(result)


@router.get(
    "/projects/{project_id}/review/history",
    response_model=list[ReviewRecordOut],
    summary="复核操作历史（按项目倒序）",
)
def list_review_history(
    project_id: str,
    action: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=300),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> list[ReviewRecordOut]:
    _require_project(session, ctx.tenant_id, project_id)
    rows = ReviewRecordRepository(session, ctx.tenant_id).list_for_project(
        project_id, action=action, limit=limit, offset=offset
    )
    return [ReviewRecordOut.model_validate(row) for row in rows]


# ---------------------------------------------------------------- 报告模板
@router.get(
    "/report-templates",
    response_model=list[ReportTemplateOut],
    summary="领域包报告模板（疑点清单 / 审计底稿 / 风险清单）",
)
def list_report_templates(
    domain_pack: str = Query(default="audit", alias="domainPack", pattern="^[a-z0-9-]+$"),
    settings: Settings = Depends(get_settings_dep),
) -> list[ReportTemplateOut]:
    try:
        templates = load_report_templates(settings.domain_pack_root, pack_id=domain_pack)
    except ReportTemplateError as exc:
        raise ApiError(404, "REPORT_TEMPLATE_NOT_FOUND", str(exc))
    return [ReportTemplateOut.model_validate(item.to_summary()) for item in templates]


# ---------------------------------------------------------------- 报告
@router.post(
    "/projects/{project_id}/reports",
    response_model=ReportDetailOut,
    status_code=status.HTTP_201_CREATED,
    summary="生成报告草稿并保存版本快照（DRAFT）",
)
def create_report(
    project_id: str,
    payload: ReportCreateIn,
    ctx: TenantContext = Depends(require_permission("report.generate")),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> ReportDetailOut:
    project = _require_project(session, ctx.tenant_id, project_id)
    try:
        template = get_template(settings.domain_pack_root, payload.template_id)
        report, _ = generate_report(
            session,
            tenant_id=ctx.tenant_id,
            project=project,
            template=template,
            run_id=payload.screening_run_id,
            title=payload.title,
            actor_id=ctx.actor_id,
            finding_ids=payload.finding_ids,
        )
    except ReportTemplateError as exc:
        raise ApiError(404, "REPORT_TEMPLATE_NOT_FOUND", str(exc))
    except ReportError as exc:
        _raise_report(exc)
    AuditLogRepository(session, ctx.tenant_id).record(
        action="report.generated",
        object_type="Report",
        object_id=report.id,
        actor_id=ctx.actor_id,
        detail={
            "projectId": project.id,
            "templateId": report.template_id,
            "versionNo": report.version_no,
            "findings": report.summary.get("total"),
        },
    )
    return _report_detail(session, ctx.tenant_id, report)


@router.get(
    "/projects/{project_id}/reports",
    response_model=list[ReportOut],
    summary="报告台账（按状态/模板/类型筛选）",
)
def list_reports(
    project_id: str,
    report_status: str | None = Query(default=None, alias="status"),
    template_id: str | None = Query(default=None, alias="templateId"),
    report_type: str | None = Query(default=None, alias="reportType"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(require_permission("view")),
    session: Session = Depends(get_session),
) -> list[ReportOut]:
    _require_project(session, ctx.tenant_id, project_id)
    rows = ReportRepository(session, ctx.tenant_id).list_for_project(
        project_id,
        status=report_status,
        template_id=template_id,
        report_type=report_type,
        limit=limit,
        offset=offset,
    )
    return [ReportOut.model_validate(row) for row in rows]


@router.get(
    "/reports/{report_id}",
    response_model=ReportDetailOut,
    summary="报告详情（版本、审批记录、导出记录）",
)
def get_report(
    report_id: str,
    ctx: TenantContext = Depends(require_permission("view")),
    session: Session = Depends(get_session),
) -> ReportDetailOut:
    report = _report(session, ctx.tenant_id, report_id)
    return _report_detail(session, ctx.tenant_id, report)


@router.post(
    "/reports/{report_id}/versions",
    response_model=ReportDetailOut,
    summary="重新生成报告：新增版本快照并回到 DRAFT",
)
def create_report_version(
    report_id: str,
    ctx: TenantContext = Depends(require_permission("report.generate")),
    session: Session = Depends(get_session),
) -> ReportDetailOut:
    report = _report(session, ctx.tenant_id, report_id)
    project = _require_project(session, ctx.tenant_id, report.project_id)
    try:
        report, version = regenerate_report(
            session,
            tenant_id=ctx.tenant_id,
            report=report,
            project=project,
            actor_id=ctx.actor_id,
        )
    except ReportError as exc:
        _raise_report(exc)
    AuditLogRepository(session, ctx.tenant_id).record(
        action="report.regenerated",
        object_type="Report",
        object_id=report.id,
        actor_id=ctx.actor_id,
        detail={"versionNo": version.version_no, "digest": version.digest},
    )
    return _report_detail(session, ctx.tenant_id, report)


@router.get(
    "/reports/{report_id}/versions",
    response_model=list[ReportVersionOut],
    summary="报告版本列表（快照摘要）",
)
def list_report_versions(
    report_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> list[ReportVersionOut]:
    report = _report(session, ctx.tenant_id, report_id)
    rows = ReportVersionRepository(session, ctx.tenant_id).list_for_report(report.id)
    return [ReportVersionOut.model_validate(row) for row in rows]


@router.get(
    "/reports/{report_id}/versions/{version_id}",
    response_model=ReportVersionDetailOut,
    summary="报告版本快照详情（渲染正文 + Findings 快照）",
)
def get_report_version(
    report_id: str,
    version_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> ReportVersionDetailOut:
    report = _report(session, ctx.tenant_id, report_id)
    version = ReportVersionRepository(session, ctx.tenant_id).get(version_id)
    if version is None or version.report_id != report.id:
        raise ApiError(404, "REPORT_VERSION_NOT_FOUND", "报告版本不存在")
    return ReportVersionDetailOut.model_validate(version)


@router.get(
    "/reports/{report_id}/compare",
    response_model=ReportCompareOut,
    summary="报告版本对比（新增 / 移除 / 结论变化）",
)
def compare_report_versions(
    report_id: str,
    from_version_id: str | None = Query(default=None, alias="fromVersionId"),
    to_version_id: str | None = Query(default=None, alias="toVersionId"),
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> ReportCompareOut:
    report = _report(session, ctx.tenant_id, report_id)
    repo = ReportVersionRepository(session, ctx.tenant_id)
    versions = repo.list_for_report(report.id)
    if len(versions) < 2:
        raise ApiError(409, "REPORT_COMPARE_NEED_TWO_VERSIONS", "至少需要两个版本才能对比")
    to_version = (
        repo.get(to_version_id) if to_version_id else versions[0]
    )
    if to_version is None or to_version.report_id != report.id:
        raise ApiError(404, "REPORT_VERSION_NOT_FOUND", "目标版本不存在")
    if from_version_id:
        from_version = repo.get(from_version_id)
    else:
        from_version = next(
            (item for item in versions if item.version_no < to_version.version_no), None
        )
    if from_version is None or from_version.report_id != report.id:
        raise ApiError(404, "REPORT_VERSION_NOT_FOUND", "起始版本不存在")
    return ReportCompareOut.model_validate(compare_versions(from_version, to_version))


@router.post(
    "/reports/{report_id}/submit-review",
    response_model=ReportDetailOut,
    summary="提交报告复核（DRAFT → PENDING_REVIEW）",
)
def submit_report_review(
    report_id: str,
    payload: ReportOpinionIn | None = None,
    ctx: TenantContext = Depends(require_permission("report.generate")),
    session: Session = Depends(get_session),
) -> ReportDetailOut:
    report = _report(session, ctx.tenant_id, report_id)
    opinion = payload.opinion if payload else None
    try:
        transition_report(
            session,
            tenant_id=ctx.tenant_id,
            report=report,
            action="SUBMIT",
            opinion=opinion,
            actor_id=ctx.actor_id,
        )
    except ReportError as exc:
        _raise_report(exc)
    AuditLogRepository(session, ctx.tenant_id).record(
        action="report.submitted",
        object_type="Report",
        object_id=report.id,
        actor_id=ctx.actor_id,
        detail={"versionNo": report.version_no},
    )
    return _report_detail(session, ctx.tenant_id, report)


def _decide(
    session: Session,
    *,
    tenant_id: str,
    report: Report,
    action: str,
    payload: ReportStatusActionIn,
    actor_id: str | None,
) -> ReportDetailOut:
    try:
        transition_report(
            session,
            tenant_id=tenant_id,
            report=report,
            action=action,
            opinion=payload.opinion,
            actor_id=actor_id,
        )
    except ReportError as exc:
        _raise_report(exc)
    AuditLogRepository(session, tenant_id).record(
        action=f"report.{action.lower()}",
        object_type="Report",
        object_id=report.id,
        actor_id=actor_id,
        detail={
            "decision": payload.decision,
            "opinion": payload.opinion,
            "status": report.status,
        },
    )
    return _report_detail(session, tenant_id, report)


@router.post(
    "/reports/{report_id}/review",
    response_model=ReportDetailOut,
    summary="报告复核：通过或驳回（PENDING_REVIEW → REVIEWED / REJECTED）",
)
def review_report(
    report_id: str,
    payload: ReportStatusActionIn,
    ctx: TenantContext = Depends(require_permission("report.approve")),
    session: Session = Depends(get_session),
) -> ReportDetailOut:
    report = _report(session, ctx.tenant_id, report_id)
    action = "REVIEW_APPROVE" if payload.decision == "APPROVE" else "REVIEW_REJECT"
    return _decide(
        session,
        tenant_id=ctx.tenant_id,
        report=report,
        action=action,
        payload=payload,
        actor_id=ctx.actor_id,
    )


@router.post(
    "/reports/{report_id}/approve",
    response_model=ReportDetailOut,
    summary="报告审批：通过或驳回（REVIEWED → APPROVED / REJECTED）",
)
def approve_report(
    report_id: str,
    payload: ReportStatusActionIn,
    ctx: TenantContext = Depends(require_permission("report.approve")),
    session: Session = Depends(get_session),
) -> ReportDetailOut:
    report = _report(session, ctx.tenant_id, report_id)
    action = "APPROVE" if payload.decision == "APPROVE" else "REJECT"
    return _decide(
        session,
        tenant_id=ctx.tenant_id,
        report=report,
        action=action,
        payload=payload,
        actor_id=ctx.actor_id,
    )


# ---------------------------------------------------------------- 导出
def _export_root(settings: Settings) -> Path:
    root = Path(settings.export_root)
    root.mkdir(parents=True, exist_ok=True)
    return root


@router.post(
    "/reports/{report_id}/export",
    response_model=ReportExportOut,
    status_code=status.HTTP_201_CREATED,
    summary="正式导出报告（仅 APPROVED 且疑点已复核；带水印与 SHA-256 指纹）",
)
def export_report(
    report_id: str,
    payload: ReportExportIn,
    ctx: TenantContext = Depends(require_permission("report.export")),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> ReportExportOut:
    report = _report(session, ctx.tenant_id, report_id)
    version_repo = ReportVersionRepository(session, ctx.tenant_id)
    version_id = payload.version_id or report.current_version_id
    version: ReportVersion | None = version_repo.get(version_id) if version_id else None
    if version is None or version.report_id != report.id:
        raise ApiError(404, "REPORT_VERSION_NOT_FOUND", "报告版本不存在")
    try:
        ensure_exportable(report, version)
    except ReportError as exc:
        _raise_report(exc)

    exported_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    watermark = (
        f"内部资料 · 租户 {ctx.tenant_id[:8]} · 报告 {report.id[:8]} "
        f"v{version.version_no} · {exported_at}"
    )
    root = _export_root(settings)
    export_repo = ReportExportRepository(session, ctx.tenant_id)
    try:
        artifact = export_document(
            payload.format,
            version.content,
            watermark=watermark,
            title=report.title,
        )
    except PdfFontUnavailable as exc:
        row = export_repo.create(
            project_id=report.project_id,
            report_id=report.id,
            report_version_id=version.id,
            format=payload.format,
            status="UNAVAILABLE",
            file_name=f"{report.title}-v{version.version_no}.{payload.format}",
            relative_path=None,
            size_bytes=0,
            sha256=None,
            watermark=watermark,
            font_mode=None,
            font_embedded=False,
            is_official=False,
            generated_by=ctx.actor_id,
            error_message=str(exc),
            metadata_json={"reason": "PDF_FONT_UNAVAILABLE"},
        )
        session.commit()
        raise ApiError(
            503,
            "REPORT_PDF_FONT_UNAVAILABLE",
            str(exc),
            {"exportId": row.id, "status": row.status},
        )
    except ExportError as exc:
        row = export_repo.create(
            project_id=report.project_id,
            report_id=report.id,
            report_version_id=version.id,
            format=payload.format,
            status="FAILED",
            file_name=f"{report.title}-v{version.version_no}.{payload.format}",
            relative_path=None,
            size_bytes=0,
            sha256=None,
            watermark=watermark,
            font_mode=None,
            font_embedded=False,
            is_official=False,
            generated_by=ctx.actor_id,
            error_message=str(exc),
            metadata_json={"reason": "EXPORT_FAILED"},
        )
        session.commit()
        raise ApiError(
            422,
            "REPORT_EXPORT_FAILED",
            str(exc),
            {"exportId": row.id, "status": row.status},
        )

    target_dir = root / ctx.tenant_id / report.id
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{version.version_no}-{artifact.file_name}"
    target.write_bytes(artifact.content)
    row = export_repo.create(
        project_id=report.project_id,
        report_id=report.id,
        report_version_id=version.id,
        format=artifact.format,
        status="SUCCEEDED",
        file_name=artifact.file_name,
        relative_path=str(target.relative_to(root)),
        size_bytes=artifact.size_bytes,
        sha256=artifact.sha256,
        watermark=artifact.watermark,
        font_mode=artifact.font_mode,
        font_embedded=artifact.font_embedded,
        is_official=True,
        generated_by=ctx.actor_id,
        error_message=None,
        metadata_json={
            "templateId": report.template_id,
            "templateVersion": report.template_version,
            "reportStatus": report.status,
            "versionDigest": version.digest,
            "warnings": artifact.warnings,
        },
    )
    AuditLogRepository(session, ctx.tenant_id).record(
        action="report.exported",
        object_type="ReportExport",
        object_id=row.id,
        actor_id=ctx.actor_id,
        detail={
            "reportId": report.id,
            "format": artifact.format,
            "sha256": artifact.sha256,
            "sizeBytes": artifact.size_bytes,
            "fontMode": artifact.font_mode,
        },
    )
    return _export_out(row)


@router.get(
    "/reports/{report_id}/exports",
    response_model=list[ReportExportOut],
    summary="单个报告的导出记录",
)
def list_report_exports(
    report_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> list[ReportExportOut]:
    report = _report(session, ctx.tenant_id, report_id)
    rows = ReportExportRepository(session, ctx.tenant_id).list_for_report(report.id)
    return [_export_out(row) for row in rows]


@router.get(
    "/report-exports",
    response_model=list[ReportExportOut],
    summary="导出记录台账（按项目/报告/格式/状态筛选）",
)
def list_exports(
    project_id: str = Query(alias="projectId"),
    report_id: str | None = Query(default=None, alias="reportId"),
    export_format: str | None = Query(default=None, alias="format"),
    export_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=300),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(require_permission("view")),
    session: Session = Depends(get_session),
) -> list[ReportExportOut]:
    _require_project(session, ctx.tenant_id, project_id)
    rows = ReportExportRepository(session, ctx.tenant_id).list_for_project(
        project_id,
        report_id=report_id,
        export_format=export_format,
        status=export_status,
        limit=limit,
        offset=offset,
    )
    return [_export_out(row) for row in rows]


@router.get(
    "/report-exports/{export_id}/download",
    summary="下载报告导出文件（校验租户与路径边界）",
)
def download_export(
    export_id: str,
    ctx: TenantContext = Depends(require_permission("report.export")),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
):
    row = ReportExportRepository(session, ctx.tenant_id).get(export_id)
    if row is None:
        raise ApiError(404, "REPORT_EXPORT_NOT_FOUND", "导出记录不存在")
    if row.status != "SUCCEEDED" or not row.relative_path:
        raise ApiError(409, "REPORT_EXPORT_NOT_AVAILABLE", "该导出记录没有可下载文件")
    root = Path(settings.export_root).resolve()
    target = (root / row.relative_path).resolve()
    if root != target and root not in target.parents:
        raise ApiError(403, "REPORT_EXPORT_PATH_INVALID", "导出文件路径非法")
    if not target.is_file():
        raise ApiError(404, "REPORT_EXPORT_FILE_MISSING", "导出文件已丢失")
    AuditLogRepository(session, ctx.tenant_id).record(
        action="report.export.downloaded",
        object_type="ReportExport",
        object_id=row.id,
        actor_id=ctx.actor_id,
        detail={"format": row.format, "sha256": row.sha256},
    )
    return FileResponse(
        path=target,
        media_type=_media_type(row.format),
        filename=row.file_name,
    )


def _media_type(fmt: str) -> str:
    return {
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "pdf": "application/pdf",
    }.get(fmt, "application/octet-stream")


# ---------------------------------------------------------------- 统计
@router.get(
    "/projects/{project_id}/operations/stats",
    response_model=OperationsStatsOut,
    summary="运营统计：规则命中、误报率、分布、高发主体、双引擎一致性、误报回流",
)
def get_operations_stats(
    project_id: str,
    run_id: str | None = Query(default=None, alias="runId"),
    top_n: int = Query(default=10, ge=1, le=50, alias="topN"),
    ctx: TenantContext = Depends(require_permission("view")),
    session: Session = Depends(get_session),
) -> OperationsStatsOut:
    _require_project(session, ctx.tenant_id, project_id)
    if run_id:
        run = ScreeningRunRepository(session, ctx.tenant_id).get(run_id)
        if run is None or run.project_id != project_id:
            raise ApiError(404, "SCREENING_RUN_NOT_FOUND", "筛查运行不存在")
    return OperationsStatsOut.model_validate(
        project_stats(
            session,
            tenant_id=ctx.tenant_id,
            project_id=project_id,
            run_id=run_id,
            top_n=top_n,
        )
    )


@router.get(
    "/projects/{project_id}/review/summary",
    response_model=dict[str, Any],
    summary="复核工作台概览（待复核/已确认/误报数量）",
)
def review_summary(
    project_id: str,
    run_id: str | None = Query(default=None, alias="runId"),
    ctx: TenantContext = Depends(require_permission("view")),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _require_project(session, ctx.tenant_id, project_id)
    if run_id:
        run = ScreeningRunRepository(session, ctx.tenant_id).get(run_id)
        if run is None or run.project_id != project_id:
            raise ApiError(404, "SCREENING_RUN_NOT_FOUND", "筛查运行不存在")
    stats = project_stats(
        session,
        tenant_id=ctx.tenant_id,
        project_id=project_id,
        run_id=run_id,
        top_n=1,
    )
    return {
        "projectId": project_id,
        "runId": stats.get("runId"),
        **stats.get("reviewRecords", {}),
        "ruleHits": (stats.get("ruleHits") or {}).get("total", 0),
        "falsePositiveRate": (stats.get("totals") or {}).get("falsePositiveRate", 0.0),
    }
