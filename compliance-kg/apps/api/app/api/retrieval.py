"""混合检索、双引擎筛查、FusedFinding 与引用校验报告接口。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.deps import TenantContext, get_graph, get_session, require_tenant
from app.errors import ApiError
from app.schemas import (
    CitationCheckOut,
    CitationReportOut,
    DualScreeningCreate,
    FusedFindingDetailOut,
    FusedFindingOut,
    JobAccepted,
    ModelFindingOut,
    RetrievalRunOut,
    RetrievalSearchIn,
    RetrievalSearchOut,
    ScreeningRunDetailOut,
    ScreeningRunOut,
)
from compliance_core.graph import GraphStore
from compliance_core.models import ScreeningRun
from compliance_core.repositories import (
    AuditLogRepository,
    CitationCheckRepository,
    FusedFindingRepository,
    JobRepository,
    ModelFindingRepository,
    ProjectRepository,
    RetrievalRunRepository,
    RuleVersionRepository,
    ScreeningRunRepository,
)
from compliance_retrieval.corpus import RetrievalFilters
from compliance_retrieval.service import RetrievalService
from compliance_screening.providers import PROVIDER_FACTORIES

router = APIRouter(prefix="/v1", tags=["retrieval-screening"])


def _require_project(session: Session, tenant_id: str, project_id: str):
    project = ProjectRepository(session, tenant_id).get(project_id)
    if project is None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


def _citation_report(scope: str, scope_id: str, checks) -> CitationReportOut:
    by_code: dict[str, int] = {}
    for check in checks:
        for issue in check.issues or []:
            code = str(issue.get("code") or "UNKNOWN")
            by_code[code] = by_code.get(code, 0) + 1
    total = len(checks)
    accepted = sum(1 for check in checks if check.accepted)
    if total == 0:
        state = "UNCHECKED"
    elif accepted == total:
        state = "ACCEPTED"
    elif accepted == 0:
        state = "REJECTED"
    else:
        state = "PARTIAL"
    return CitationReportOut(
        scope=scope,
        scope_id=scope_id,
        status=state,
        total=total,
        accepted=accepted,
        rejected=total - accepted,
        by_code=by_code,
        checks=[CitationCheckOut.model_validate(check) for check in checks],
    )


def _run_detail(session: Session, tenant_id: str, run: ScreeningRun) -> ScreeningRunDetailOut:
    data = ScreeningRunDetailOut.model_validate(run)
    data.model_findings = [
        ModelFindingOut.model_validate(item)
        for item in ModelFindingRepository(session, tenant_id).list_for_run(run.id)
    ]
    data.fused_findings = [
        FusedFindingOut.model_validate(item)
        for item in FusedFindingRepository(session, tenant_id).list_for_run(run.id)
    ]
    return data


@router.post(
    "/projects/{project_id}/retrieval/search",
    response_model=RetrievalSearchOut,
    summary="混合检索：bm25 / vector / relation / hybrid（RRF 融合）",
)
def search(
    project_id: str,
    payload: RetrievalSearchIn,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
    graph: GraphStore = Depends(get_graph),
) -> RetrievalSearchOut:
    project = _require_project(session, ctx.tenant_id, project_id)
    filters = RetrievalFilters(
        document_ids=tuple(payload.filters.document_ids),
        version_ids=tuple(payload.filters.version_ids),
        clause_types=tuple(payload.filters.clause_types),
        validity_status=payload.filters.validity_status,
    )
    outcome = RetrievalService(session, graph, ctx.tenant_id).search(
        project_id=project.id,
        query=payload.query,
        mode=payload.mode,
        top_k=payload.top_k,
        filters=filters,
        actor_id=ctx.actor_id,
    )
    AuditLogRepository(session, ctx.tenant_id).record(
        action="retrieval.search",
        object_type="RetrievalRun",
        object_id=outcome.run_id or None,
        actor_id=ctx.actor_id,
        detail={
            "projectId": project.id,
            "mode": outcome.mode,
            "query": outcome.query[:120],
            "hits": len(outcome.hits),
        },
    )
    return RetrievalSearchOut.model_validate(outcome.to_dict())


@router.get(
    "/projects/{project_id}/retrieval/runs",
    response_model=list[RetrievalRunOut],
    summary="检索审计记录（按项目）",
)
def list_retrieval_runs(
    project_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> list[RetrievalRunOut]:
    project = _require_project(session, ctx.tenant_id, project_id)
    rows = RetrievalRunRepository(session, ctx.tenant_id).list_for_project(
        project.id, limit=limit, offset=offset
    )
    return [RetrievalRunOut.model_validate(row) for row in rows]


@router.post(
    "/projects/{project_id}/screenings/dual",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobAccepted,
    summary="发起双引擎筛查（规则 + 模型，异步返回 202 与 jobId）",
)
def create_dual_screening(
    project_id: str,
    payload: DualScreeningCreate,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> JobAccepted:
    project = _require_project(session, ctx.tenant_id, project_id)
    provider = payload.provider.strip().lower()
    if provider not in PROVIDER_FACTORIES:
        raise ApiError(
            422,
            "MODEL_PROVIDER_UNKNOWN",
            f"未知的模型 provider: {payload.provider}",
            details={"available": sorted(PROVIDER_FACTORIES)},
        )
    versions_repo = RuleVersionRepository(session, ctx.tenant_id)
    for version_id in payload.rule_version_ids:
        if versions_repo.get(version_id) is None:
            raise ApiError(404, "RULE_VERSION_NOT_FOUND", f"规则版本不存在: {version_id}")

    job_payload: dict = {
        "projectId": project.id,
        "provider": provider,
        "ruleIds": payload.rule_ids,
        "ruleVersionIds": payload.rule_version_ids,
    }
    if payload.as_of is not None:
        job_payload["asOf"] = payload.as_of.isoformat()

    job = JobRepository(session, ctx.tenant_id).create(
        job_type="screening.dual",
        project_id=project.id,
        payload=job_payload,
        created_by=ctx.actor_id,
    )
    AuditLogRepository(session, ctx.tenant_id).record(
        action="screening.dual.requested",
        object_type="Job",
        object_id=job.id,
        actor_id=ctx.actor_id,
        detail={
            "projectId": project.id,
            "provider": provider,
            "ruleIds": payload.rule_ids,
            "ruleVersionIds": payload.rule_version_ids,
        },
    )
    return JobAccepted(
        job_id=job.id,
        status=job.status,
        job_type=job.job_type,
        project_id=job.project_id,
        links={
            "self": f"/v1/jobs/{job.id}",
            "screeningRuns": f"/v1/screening-runs?projectId={project.id}",
            "fusedFindings": f"/v1/projects/{project.id}/fused-findings",
        },
    )


@router.get(
    "/screening-runs",
    response_model=list[ScreeningRunOut],
    summary="双引擎筛查运行列表（含各引擎状态）",
)
def list_screening_runs(
    project_id: str = Query(alias="projectId"),
    run_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> list[ScreeningRunOut]:
    project = _require_project(session, ctx.tenant_id, project_id)
    rows = ScreeningRunRepository(session, ctx.tenant_id).list_for_project(
        project.id, status=run_status, limit=limit, offset=offset
    )
    return [ScreeningRunOut.model_validate(row) for row in rows]


@router.get(
    "/screening-runs/{run_id}",
    response_model=ScreeningRunDetailOut,
    summary="筛查运行详情（引擎状态、模型结论、融合结论）",
)
def get_screening_run(
    run_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> ScreeningRunDetailOut:
    run = ScreeningRunRepository(session, ctx.tenant_id).get(run_id)
    if run is None:
        raise ApiError(404, "SCREENING_RUN_NOT_FOUND", "筛查运行不存在")
    return _run_detail(session, ctx.tenant_id, run)


@router.get(
    "/screening-runs/{run_id}/citation-report",
    response_model=CitationReportOut,
    summary="筛查运行的引用校验报告（存在性/一致性/坐标）",
)
def get_run_citation_report(
    run_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> CitationReportOut:
    run = ScreeningRunRepository(session, ctx.tenant_id).get(run_id)
    if run is None:
        raise ApiError(404, "SCREENING_RUN_NOT_FOUND", "筛查运行不存在")
    checks = CitationCheckRepository(session, ctx.tenant_id).list_for_run(run.id)
    return _citation_report("SCREENING_RUN", run.id, checks)


@router.get(
    "/projects/{project_id}/fused-findings",
    response_model=list[FusedFindingOut],
    summary="融合结论列表（可按状态/风险/是否待复核过滤）",
)
def list_fused_findings(
    project_id: str,
    fused_status: str | None = Query(default=None, alias="status"),
    risk_level: str | None = Query(default=None, alias="riskLevel"),
    requires_review: bool | None = Query(default=None, alias="requiresReview"),
    run_id: str | None = Query(default=None, alias="runId"),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> list[FusedFindingOut]:
    project = _require_project(session, ctx.tenant_id, project_id)
    rows = FusedFindingRepository(session, ctx.tenant_id).list_for_project(
        project.id,
        status=fused_status,
        risk_level=risk_level,
        requires_review=requires_review,
        run_id=run_id,
        limit=limit,
        offset=offset,
    )
    return [FusedFindingOut.model_validate(row) for row in rows]


@router.get(
    "/fused-findings/{fused_id}",
    response_model=FusedFindingDetailOut,
    summary="融合结论详情（模型结论与逐条引用校验）",
)
def get_fused_finding(
    fused_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> FusedFindingDetailOut:
    row = FusedFindingRepository(session, ctx.tenant_id).get(fused_id)
    if row is None:
        raise ApiError(404, "FUSED_FINDING_NOT_FOUND", "融合结论不存在")
    data = FusedFindingDetailOut.model_validate(row)
    model_repo = ModelFindingRepository(session, ctx.tenant_id)
    model_findings = []
    for item in row.model_finding_ids:
        model_row = model_repo.get(item)
        if model_row is not None:
            model_findings.append(ModelFindingOut.model_validate(model_row))
    data.model_findings = model_findings
    data.citation_checks = [
        CitationCheckOut.model_validate(check)
        for check in CitationCheckRepository(session, ctx.tenant_id).list_for_fused(row.id)
    ]
    return data


@router.get(
    "/fused-findings/{fused_id}/citation-report",
    response_model=CitationReportOut,
    summary="单条融合结论的引用校验报告",
)
def get_fused_citation_report(
    fused_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> CitationReportOut:
    row = FusedFindingRepository(session, ctx.tenant_id).get(fused_id)
    if row is None:
        raise ApiError(404, "FUSED_FINDING_NOT_FOUND", "融合结论不存在")
    checks = CitationCheckRepository(session, ctx.tenant_id).list_for_fused(row.id)
    return _citation_report("FUSED_FINDING", row.id, checks)


__all__ = ["router"]
