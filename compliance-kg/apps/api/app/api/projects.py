"""项目接口（租户隔离）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.deps import TenantContext, get_session, require_tenant
from app.errors import ApiError
from app.schemas import ProjectCreate, ProjectOut
from compliance_core.models import Project
from compliance_core.repositories import AuditLogRepository, ProjectRepository

router = APIRouter(prefix="/v1/projects", tags=["projects"])


def _to_out(project: Project) -> ProjectOut:
    return ProjectOut.model_validate(project)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=ProjectOut,
    summary="创建项目（租户来自 X-Tenant-Id）",
)
def create_project(
    payload: ProjectCreate,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> ProjectOut:
    repo = ProjectRepository(session, ctx.tenant_id)
    if payload.code:
        existing = repo.get_by_code(payload.code)
        if existing is not None:
            raise ApiError(409, "PROJECT_CODE_EXISTS", f"项目编号已存在: {payload.code}")
    project = repo.create(
        name=payload.name,
        code=payload.code,
        description=payload.description,
        domain_pack_id=payload.domain_pack_id,
        created_by=ctx.actor_id,
    )
    AuditLogRepository(session, ctx.tenant_id).record(
        action="project.created",
        object_type="Project",
        object_id=project.id,
        actor_id=ctx.actor_id,
        detail={"name": project.name, "code": project.code, "domainPackId": project.domain_pack_id},
    )
    return _to_out(project)


@router.get(
    "",
    response_model=list[ProjectOut],
    summary="按租户查询项目列表（只返回当前租户数据）",
)
def list_projects(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> list[ProjectOut]:
    projects = ProjectRepository(session, ctx.tenant_id).list(limit=limit, offset=offset)
    return [_to_out(p) for p in projects]


@router.get(
    "/{project_id}",
    response_model=ProjectOut,
    summary="项目详情（跨租户返回 404，不泄露存在性）",
)
def get_project(
    project_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> ProjectOut:
    project = ProjectRepository(session, ctx.tenant_id).get(project_id)
    if project is None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return _to_out(project)
