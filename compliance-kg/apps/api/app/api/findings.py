"""规则筛查与疑点接口。

- 发起规则筛查：202 + jobId，由 Worker 的 `rule.screening` 处理器执行；
- Finding 与 InferenceTrace 均为正本，查询强制租户隔离，跨租户一律 404。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.deps import TenantContext, get_session, require_tenant
from app.errors import ApiError
from app.schemas import (
    FindingDetailOut,
    FindingOut,
    FindingTraceOut,
    InferenceTraceOut,
    JobAccepted,
    ScreeningCreate,
)
from compliance_core.models import Finding
from compliance_core.repositories import (
    AuditLogRepository,
    FindingRepository,
    InferenceTraceRepository,
    JobRepository,
    ProjectRepository,
    RuleVersionRepository,
)

router = APIRouter(prefix="/v1", tags=["screenings"])


def _finding_out(finding: Finding) -> FindingOut:
    return FindingOut.model_validate(finding)


@router.post(
    "/projects/{project_id}/screenings",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobAccepted,
    summary="发起规则筛查任务（异步，返回 202 与 jobId）",
)
def create_screening(
    project_id: str,
    payload: ScreeningCreate,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> JobAccepted:
    project = ProjectRepository(session, ctx.tenant_id).get(project_id)
    if project is None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "项目不存在")

    versions_repo = RuleVersionRepository(session, ctx.tenant_id)
    for version_id in payload.rule_version_ids:
        if versions_repo.get(version_id) is None:
            raise ApiError(404, "RULE_VERSION_NOT_FOUND", f"规则版本不存在: {version_id}")

    job_payload: dict = {
        "projectId": project.id,
        "ruleIds": payload.rule_ids,
        "ruleVersionIds": payload.rule_version_ids,
    }
    if payload.as_of is not None:
        job_payload["asOf"] = payload.as_of.isoformat()

    job = JobRepository(session, ctx.tenant_id).create(
        job_type="rule.screening",
        project_id=project.id,
        payload=job_payload,
        created_by=ctx.actor_id,
    )
    AuditLogRepository(session, ctx.tenant_id).record(
        action="screening.requested",
        object_type="Job",
        object_id=job.id,
        actor_id=ctx.actor_id,
        detail={
            "projectId": project.id,
            "ruleIds": payload.rule_ids,
            "ruleVersionIds": payload.rule_version_ids,
            "asOf": job_payload.get("asOf"),
        },
    )
    return JobAccepted(
        job_id=job.id,
        status=job.status,
        job_type=job.job_type,
        project_id=job.project_id,
        links={
            "self": f"/v1/jobs/{job.id}",
            "findings": f"/v1/findings?jobId={job.id}",
        },
    )


@router.get("/findings", response_model=list[FindingOut], summary="疑点列表（可按项目/任务/风险/状态过滤）")
def list_findings(
    project_id: str | None = Query(default=None, alias="projectId"),
    job_id: str | None = Query(default=None, alias="jobId"),
    object_type: str | None = Query(default=None, alias="objectType"),
    object_key: str | None = Query(default=None, alias="objectKey"),
    risk_level: str | None = Query(default=None, alias="riskLevel"),
    finding_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> list[FindingOut]:
    rows = FindingRepository(session, ctx.tenant_id).list(
        project_id=project_id,
        job_id=job_id,
        object_type=object_type,
        object_key=object_key,
        risk_level=risk_level,
        status=finding_status,
        limit=limit,
        offset=offset,
    )
    return [_finding_out(row) for row in rows]


@router.get(
    "/findings/{finding_id}",
    response_model=FindingDetailOut,
    summary="疑点详情（含冻结的规则版本、条款依据与全部竞争推理链）",
)
def get_finding(
    finding_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> FindingDetailOut:
    finding = FindingRepository(session, ctx.tenant_id).get(finding_id)
    if finding is None:
        raise ApiError(404, "FINDING_NOT_FOUND", "疑点不存在")
    traces = InferenceTraceRepository(session, ctx.tenant_id).list_for_finding(finding.id)
    data = FindingDetailOut.model_validate(finding)
    data.traces = [InferenceTraceOut.model_validate(trace) for trace in traces]
    return data


@router.get(
    "/findings/{finding_id}/trace",
    response_model=FindingTraceOut,
    summary="推理链：规则版本、事实快照、判断步骤、条款出处与坐标",
)
def get_finding_trace(
    finding_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> FindingTraceOut:
    finding = FindingRepository(session, ctx.tenant_id).get(finding_id)
    if finding is None:
        raise ApiError(404, "FINDING_NOT_FOUND", "疑点不存在")
    traces = InferenceTraceRepository(session, ctx.tenant_id).list_for_finding(finding.id)
    selected = next((item for item in traces if item.decision == "SELECTED"), None)
    return FindingTraceOut(
        finding_id=finding.id,
        object_type=finding.object_type,
        object_key=finding.object_key,
        finding_type=finding.finding_type,
        selected_trace_id=selected.id if selected else None,
        traces=[InferenceTraceOut.model_validate(trace) for trace in traces],
    )
