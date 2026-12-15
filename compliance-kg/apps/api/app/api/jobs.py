"""任务接口。

长任务一律 202 Accepted + 任务 ID，不阻塞 HTTP；执行由 apps/worker 轮询完成。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.deps import TenantContext, get_session, require_tenant
from app.errors import ApiError
from app.schemas import JobAccepted, JobCreate, JobOut
from compliance_core.enums import JobStatus
from compliance_core.job_state import InvalidJobTransition
from compliance_core.models import Job
from compliance_core.repositories import AuditLogRepository, JobRepository, ProjectRepository

router = APIRouter(prefix="/v1", tags=["jobs"])


def _to_out(job: Job) -> JobOut:
    return JobOut.model_validate(job)


@router.post(
    "/projects/{project_id}/jobs",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobAccepted,
    summary="创建任务（异步，返回 202 与任务 ID）",
)
def create_job(
    project_id: str,
    payload: JobCreate,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> JobAccepted:
    project = ProjectRepository(session, ctx.tenant_id).get(project_id)
    if project is None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "项目不存在")

    job = JobRepository(session, ctx.tenant_id).create(
        job_type=payload.job_type,
        project_id=project.id,
        payload=payload.payload,
        created_by=ctx.actor_id,
    )
    AuditLogRepository(session, ctx.tenant_id).record(
        action="job.created",
        object_type="Job",
        object_id=job.id,
        actor_id=ctx.actor_id,
        detail={"jobType": job.job_type, "projectId": project.id, "status": job.status},
    )
    return JobAccepted(
        job_id=job.id,
        status=job.status,
        job_type=job.job_type,
        project_id=job.project_id,
        links={"self": f"/v1/jobs/{job.id}"},
    )


@router.get("/jobs", response_model=list[JobOut], summary="按租户查询任务列表")
def list_jobs(
    project_id: str | None = Query(default=None, alias="projectId"),
    job_status: JobStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> list[JobOut]:
    jobs = JobRepository(session, ctx.tenant_id).list(
        project_id=project_id, status=job_status, limit=limit, offset=offset
    )
    return [_to_out(j) for j in jobs]


@router.get(
    "/jobs/{job_id}",
    response_model=JobOut,
    summary="任务详情（跨租户返回 404）",
)
def get_job(
    job_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> JobOut:
    job = JobRepository(session, ctx.tenant_id).get(job_id)
    if job is None:
        raise ApiError(404, "JOB_NOT_FOUND", "任务不存在")
    return _to_out(job)


@router.post(
    "/jobs/{job_id}/cancel",
    response_model=JobOut,
    summary="取消任务（终态任务返回 409）",
)
def cancel_job(
    job_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> JobOut:
    repo = JobRepository(session, ctx.tenant_id)
    job = repo.get(job_id)
    if job is None:
        raise ApiError(404, "JOB_NOT_FOUND", "任务不存在")
    previous = job.status
    try:
        repo.cancel(job)
    except InvalidJobTransition as exc:
        raise ApiError(409, "JOB_NOT_CANCELLABLE", str(exc)) from exc
    AuditLogRepository(session, ctx.tenant_id).record(
        action="job.cancelled",
        object_type="Job",
        object_id=job.id,
        actor_id=ctx.actor_id,
        detail={"from": previous, "to": job.status},
    )
    return _to_out(job)
