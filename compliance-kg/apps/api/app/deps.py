"""FastAPI 依赖：会话、租户上下文、认证主体、权限校验、图存储。

认证模式（`AUTH_MODE`）：
- `header`（默认，开发/测试）：沿用 `X-Tenant-Id` + `X-Actor-Id`，角色按 ADMIN 处理，
  保证既有测试与本地联调不被打断；
- `token`：必须携带 `Authorization: Bearer <JWT>`，租户与操作人来自令牌 claims，
  角色 → 权限点按 `compliance_security.roles` 映射，越权返回 403。

两种模式共用同一套 `TenantContext` 与仓储层，业务代码无感知。
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import dataclass, field

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from app.errors import ApiError
from compliance_core.config import Settings, get_settings
from compliance_core.enums import TenantStatus
from compliance_core.graph import GraphStore
from compliance_core.logging import get_trace_id, log_event
from compliance_core.repositories import TenantRepository
from compliance_security.auth import AuthPrincipal, TokenVerifier
from compliance_security.jwt import JwtError
from compliance_security.roles import Role, all_permissions, permissions_for_roles
from compliance_security.rls import apply_tenant_setting

logger = logging.getLogger("app.auth")


@dataclass(frozen=True)
class TenantContext:
    tenant_id: str
    actor_id: str | None = None
    subject: str | None = None
    roles: tuple[str, ...] = ()
    permissions: frozenset[str] = field(default_factory=frozenset)
    auth_mode: str = "header"
    trace_id: str | None = None

    def has(self, permission: str) -> bool:
        return permission in self.permissions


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


def get_settings_dep(request: Request) -> Settings:
    """优先使用应用装配时的 Settings（测试可注入），否则读环境变量。"""
    settings = getattr(request.app.state, "settings", None)
    return settings or get_settings()


def get_verifier(request: Request) -> TokenVerifier:
    return request.app.state.token_verifier


def extract_bearer(authorization: str | None) -> str | None:
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise ApiError(
            401,
            "UNAUTHENTICATED",
            "Authorization 头必须是 Bearer <token>",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return token.strip()


def _verify_token(verifier: TokenVerifier, token: str) -> AuthPrincipal:
    try:
        return verifier.verify(token)
    except JwtError as exc:
        log_event(
            logger,
            "auth.token.rejected",
            "令牌校验失败",
            level=logging.WARNING,
            errorCode=exc.code,
        )
        raise ApiError(
            401,
            exc.code,
            exc.message,
            headers={"WWW-Authenticate": f'Bearer error="{exc.code}"'},
        ) from exc


def resolve_principal(
    request: Request,
    session: Session,
    authorization: str | None,
) -> AuthPrincipal | None:
    """解析认证主体；header 模式下无令牌时返回 None（由调用方降级为开发主体）。"""
    token = extract_bearer(authorization)
    if token is not None:
        return _verify_token(request.app.state.token_verifier, token)
    if request.app.state.settings.auth_mode == "token":
        raise ApiError(
            401,
            "UNAUTHENTICATED",
            "缺少 Bearer 令牌：当前为 token 认证模式",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return None


def require_tenant(
    request: Request,
    session: Session = Depends(get_session),
    authorization: str | None = Header(default=None, alias="Authorization"),
    tenant_id: str | None = Header(
        default=None, alias="X-Tenant-Id", description="租户 ID；token 模式下可省略（来自令牌）"
    ),
    actor_id: str | None = Header(
        default=None, alias="X-Actor-Id", description="操作人 ID；token 模式下由 sub 覆盖"
    ),
) -> TenantContext:
    """解析并校验租户上下文，同时注入 PostgreSQL RLS 的 app.tenant_id。"""
    settings = request.app.state.settings
    principal = resolve_principal(request, session, authorization)

    if principal is not None:
        if tenant_id and tenant_id != principal.tenant_id:
            log_event(
                logger,
                "authz.tenant_mismatch",
                "令牌租户与请求头租户不一致",
                level=logging.WARNING,
                tenantId=principal.tenant_id,
            )
            raise ApiError(
                403,
                "TENANT_MISMATCH",
                "请求头租户与令牌租户不一致",
                {"tokenTenantId": principal.tenant_id},
            )
        tenant_id = principal.tenant_id
        actor_id = principal.subject
        roles = principal.role_names
        permissions = principal.permissions
        auth_mode = "token"
        subject = principal.subject
    else:
        roles = (Role.ADMIN.value,)
        permissions = frozenset(all_permissions())
        auth_mode = "header"
        subject = actor_id

    if not tenant_id:
        raise ApiError(
            400,
            "TENANT_CONTEXT_REQUIRED",
            "缺少租户上下文：请携带 X-Tenant-Id 请求头或有效的 Bearer 令牌",
        )
    tenant = TenantRepository(session).get(tenant_id)
    if tenant is None:
        raise ApiError(404, "TENANT_NOT_FOUND", "租户不存在")
    if tenant.status != TenantStatus.ACTIVE.value:
        raise ApiError(403, "TENANT_INACTIVE", f"租户状态为 {tenant.status}，禁止访问")
    # PostgreSQL：把租户写入事务级 GUC，RLS 策略依赖它；SQLite 返回 False（不适用）
    apply_tenant_setting(session, tenant.id)
    context = TenantContext(
        tenant_id=tenant.id,
        actor_id=actor_id,
        subject=subject,
        roles=roles,
        permissions=permissions,
        auth_mode=auth_mode,
        trace_id=get_trace_id(),
    )
    request.state.tenant_context = context
    request.state.principal = principal
    return context


def get_principal(
    request: Request,
    session: Session = Depends(get_session),
    authorization: str | None = Header(default=None, alias="Authorization"),
    tenant_id: str | None = Header(default=None, alias="X-Tenant-Id"),
    actor_id: str | None = Header(default=None, alias="X-Actor-Id"),
) -> AuthPrincipal:
    """/v1/auth/me：返回当前令牌主体（header 模式下降级为开发主体）。"""
    principal = resolve_principal(request, session, authorization)
    if principal is not None:
        return principal
    roles = (Role.ADMIN,)
    return AuthPrincipal(
        subject=actor_id or "dev",
        tenant_id=tenant_id or "",
        roles=roles,
        permissions=permissions_for_roles(roles),
        claims={"auth_source": "header-dev"},
    )


def require_permission(permission: str):
    """权限依赖工厂：在租户上下文基础上校验权限点，失败返回 403。"""

    def dependency(ctx: TenantContext = Depends(require_tenant)) -> TenantContext:
        if permission not in ctx.permissions:
            log_event(
                logger,
                "authz.denied",
                "权限不足",
                level=logging.WARNING,
                tenantId=ctx.tenant_id,
                actorId=ctx.actor_id,
                permission=permission,
            )
            raise ApiError(
                403,
                "FORBIDDEN",
                f"缺少权限 {permission}",
                {"requiredPermission": permission, "roles": list(ctx.roles)},
            )
        return ctx

    return dependency
