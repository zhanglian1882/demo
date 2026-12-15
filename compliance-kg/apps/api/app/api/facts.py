"""项目事实接口：导入/查询/清空规则引擎的输入数据。

项目事实是正本（PostgreSQL），图谱只是派生视图；规则引擎只读 project_facts，
因此样例数据可以先通过本接口导入，再发起规则筛查。
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.deps import TenantContext, get_session, require_tenant
from app.errors import ApiError
from app.schemas import ProjectFactOut, ProjectFactsImport, ProjectFactsImportOut
from compliance_core.config import REPO_ROOT
from compliance_core.repositories import (
    AuditLogRepository,
    ProjectFactRepository,
    ProjectRepository,
)

router = APIRouter(prefix="/v1", tags=["facts"])


def _bundled_sample_facts() -> list[dict]:
    path = REPO_ROOT / "samples" / "project-facts.sample.json"
    if not path.is_file():
        raise ApiError(404, "SAMPLE_FACTS_NOT_FOUND", "内置样例事实文件不存在")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ApiError(500, "SAMPLE_FACTS_INVALID", f"内置样例事实解析失败: {exc}") from exc
    facts = data.get("facts") if isinstance(data, dict) else None
    if not isinstance(facts, list) or not facts:
        raise ApiError(500, "SAMPLE_FACTS_INVALID", "内置样例事实为空")
    return facts


@router.post(
    "/projects/{project_id}/facts",
    status_code=status.HTTP_201_CREATED,
    response_model=ProjectFactsImportOut,
    summary="导入项目事实（按 objectType+objectKey 幂等 upsert，可整体替换）",
)
def import_facts(
    project_id: str,
    payload: ProjectFactsImport,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> ProjectFactsImportOut:
    project = ProjectRepository(session, ctx.tenant_id).get(project_id)
    if project is None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "项目不存在")

    repo = ProjectFactRepository(session, ctx.tenant_id)
    rows = repo.upsert_many(
        project_id=project.id,
        facts=[fact.model_dump(by_alias=True) for fact in payload.facts],
        created_by=ctx.actor_id,
        replace=payload.replace,
        source="api",
    )
    total = repo.count_for_project(project.id)
    AuditLogRepository(session, ctx.tenant_id).record(
        action="project.facts.imported",
        object_type="ProjectFact",
        object_id=project.id,
        actor_id=ctx.actor_id,
        detail={
            "imported": len(rows),
            "total": total,
            "replaced": payload.replace,
            "objectTypes": sorted({row.object_type for row in rows}),
        },
    )
    return ProjectFactsImportOut(
        project_id=project.id,
        imported=len(rows),
        total=total,
        replaced=payload.replace,
    )


@router.post(
    "/projects/{project_id}/facts/sample",
    response_model=ProjectFactsImportOut,
    summary="导入内置样例项目事实（整体替换，便于一键演示）",
)
def import_sample_facts(
    project_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> ProjectFactsImportOut:
    project = ProjectRepository(session, ctx.tenant_id).get(project_id)
    if project is None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "项目不存在")
    repo = ProjectFactRepository(session, ctx.tenant_id)
    rows = repo.upsert_many(
        project_id=project.id,
        facts=_bundled_sample_facts(),
        created_by=ctx.actor_id,
        replace=True,
        source="samples/project-facts.sample.json",
    )
    total = repo.count_for_project(project.id)
    AuditLogRepository(session, ctx.tenant_id).record(
        action="project.facts.sample_imported",
        object_type="ProjectFact",
        object_id=project.id,
        actor_id=ctx.actor_id,
        detail={"imported": len(rows), "total": total},
    )
    return ProjectFactsImportOut(
        project_id=project.id,
        imported=len(rows),
        total=total,
        replaced=True,
    )


@router.get(
    "/projects/{project_id}/facts",
    response_model=list[ProjectFactOut],
    summary="查询项目事实（租户隔离）",
)
def list_facts(
    project_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> list[ProjectFactOut]:
    project = ProjectRepository(session, ctx.tenant_id).get(project_id)
    if project is None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "项目不存在")
    rows = ProjectFactRepository(session, ctx.tenant_id).list_for_project(project.id)
    return [ProjectFactOut.model_validate(row) for row in rows]


@router.delete(
    "/projects/{project_id}/facts",
    summary="清空项目事实（便于重复演示；同时写审计日志）",
)
def delete_facts(
    project_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> dict:
    project = ProjectRepository(session, ctx.tenant_id).get(project_id)
    if project is None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "项目不存在")
    deleted = ProjectFactRepository(session, ctx.tenant_id).delete_for_project(project.id)
    AuditLogRepository(session, ctx.tenant_id).record(
        action="project.facts.cleared",
        object_type="ProjectFact",
        object_id=project.id,
        actor_id=ctx.actor_id,
        detail={"deleted": deleted},
    )
    return {"projectId": project.id, "deleted": deleted}
