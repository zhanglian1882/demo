"""FastAPI 依赖：会话、租户上下文、图存储。"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from app.errors import ApiError
from compliance_core.config import Settings, get_settings
from compliance_core.enums import TenantStatus
from compliance_core.graph import GraphStore
from compliance_core.repositories import TenantRepository


@dataclass(frozen=True)
class TenantContext:
    tenant_id: str
    actor_id: str | None = None


def get_session(request: Request) -> Iterator[Session]:
    """请求级会话：成功提交、异常回滚。"""
    factory = request.app.state.session_factory
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_graph(request: Request) -> GraphStore:
    return request.app.state.graph


def get_store(request: Request):
    """对象存储适配器（local 默认 / minio 可配置）。"""
    return request.app.state.object_store


def get_settings_dep() -> Settings:
    return get_settings()


def require_tenant(
    session: Session = Depends(get_session),
    tenant_id: str | None = Header(
        default=None, alias="X-Tenant-Id", description="租户 ID；所有业务接口必填"
    ),
    actor_id: str | None = Header(
        default=None, alias="X-Actor-Id", description="操作人 ID，用于审计日志"
    ),
) -> TenantContext:
    """从请求头解析并校验租户上下文。

    第一阶段尚未接入 OIDC：租户由请求头显式声明，服务端每次都校验租户存在且可用；
    接入认证后此依赖改为从 Token 解析，业务代码无需改动。
    """
    if not tenant_id:
        raise ApiError(
            400,
            "TENANT_CONTEXT_REQUIRED",
            "缺少 X-Tenant-Id 请求头：所有业务接口必须显式声明租户",
        )
    tenant = TenantRepository(session).get(tenant_id)
    if tenant is None:
        raise ApiError(404, "TENANT_NOT_FOUND", "租户不存在")
    if tenant.status != TenantStatus.ACTIVE.value:
        raise ApiError(403, "TENANT_INACTIVE", f"租户状态为 {tenant.status}，禁止访问")
    return TenantContext(tenant_id=tenant.id, actor_id=actor_id)
