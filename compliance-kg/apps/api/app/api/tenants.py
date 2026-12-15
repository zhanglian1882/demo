"""租户接口（平台级，不需要 X-Tenant-Id）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.deps import get_session
from app.errors import ApiError
from app.schemas import TenantCreate, TenantOut
from compliance_core.models import Tenant
from compliance_core.repositories import AuditLogRepository, TenantRepository

router = APIRouter(prefix="/v1/tenants", tags=["tenants"])


def _to_out(tenant: Tenant) -> TenantOut:
    return TenantOut.model_validate(tenant)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=TenantOut,
    summary="创建租户",
)
def create_tenant(payload: TenantCreate, session: Session = Depends(get_session)) -> TenantOut:
    repo = TenantRepository(session)
    if repo.get_by_slug(payload.slug) is not None:
        raise ApiError(409, "TENANT_SLUG_EXISTS", f"租户 slug 已存在: {payload.slug}")
    tenant = repo.create(name=payload.name, slug=payload.slug, settings=payload.settings)
    AuditLogRepository(session, tenant.id).record(
        action="tenant.created",
        object_type="Tenant",
        object_id=tenant.id,
        detail={"slug": tenant.slug, "name": tenant.name},
    )
    return _to_out(tenant)


@router.get("", response_model=list[TenantOut], summary="租户列表")
def list_tenants(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_session),
) -> list[TenantOut]:
    return [_to_out(t) for t in TenantRepository(session).list(limit=limit, offset=offset)]


@router.get("/{tenant_id}", response_model=TenantOut, summary="租户详情")
def get_tenant(tenant_id: str, session: Session = Depends(get_session)) -> TenantOut:
    tenant = TenantRepository(session).get(tenant_id)
    if tenant is None:
        raise ApiError(404, "TENANT_NOT_FOUND", "租户不存在")
    return _to_out(tenant)
