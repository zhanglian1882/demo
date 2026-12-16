"""认证接口：OIDC 授权码 + PKCE（本地 Mock IdP）、令牌交换与当前主体。

本环境没有公网 IdP：默认启用本地 Mock IdP（`MOCK_IDP_ENABLED=true`），
它严格实现 PKCE 校验流程，但会自动批准授权（开发/验收用途）。
生产应关闭 Mock IdP，改为 `OIDC_ISSUER` + `OIDC_JWKS_URI` 指向真实 IdP。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.deps import TenantContext, get_session, require_tenant
from app.errors import ApiError
from app.schemas import (
    AuthConfigOut,
    AuthorizeIn,
    AuthorizeOut,
    MeOut,
    MockLoginIn,
    TokenIn,
    TokenOut,
)
from compliance_core.enums import TenantStatus
from compliance_core.logging import get_trace_id, log_event
from compliance_core.repositories import AuditLogRepository, TenantRepository
from compliance_security import AuditAction, MockIdP, OidcError, Role, normalize_role
from compliance_security.rls import apply_tenant_setting

logger = logging.getLogger("app.auth")

router = APIRouter(prefix="/v1/auth", tags=["auth"])

DEMO_USERS = [
    {"subject": "u-admin", "name": "系统管理员", "email": "admin@example.com", "roles": ["ADMIN"]},
    {"subject": "u-auditor", "name": "审计复核人", "email": "auditor@example.com", "roles": ["AUDITOR"]},
    {"subject": "u-operator", "name": "业务操作员", "email": "operator@example.com", "roles": ["OPERATOR"]},
    {"subject": "u-viewer", "name": "只读访客", "email": "viewer@example.com", "roles": ["VIEWER"]},
]


def _motor(request: Request) -> MockIdP | None:
    return request.app.state.mock_idp


def _require_mock(request: Request) -> MockIdP:
    idp = _motor(request)
    if idp is None:
        raise ApiError(404, "MOCK_IDP_DISABLED", "本地 Mock IdP 已关闭；请通过真实 IdP 获取令牌")
    return idp


def _validate_tenant(session: Session, tenant_id: str):
    tenant = TenantRepository(session).get(tenant_id)
    if tenant is None:
        raise ApiError(404, "TENANT_NOT_FOUND", "租户不存在")
    if tenant.status != TenantStatus.ACTIVE.value:
        raise ApiError(403, "TENANT_INACTIVE", f"租户状态为 {tenant.status}，禁止登录")
    return tenant


def _normalize_roles(raw: list[str]) -> list[str]:
    resolved: list[str] = []
    for value in raw:
        role = normalize_role(value)
        if role is None:
            raise ApiError(422, "INVALID_ROLE", f"未知角色：{value}")
        resolved.append(role.value)
    if not resolved:
        resolved = [Role.VIEWER.value]
    return sorted(set(resolved))


def _audit(
    session: Session,
    *,
    tenant_id: str,
    action: str,
    subject: str,
    detail: dict,
) -> None:
    # 审计写入前设置 RLS 上下文：登录接口还没有经过 require_tenant
    apply_tenant_setting(session, tenant_id)
    AuditLogRepository(session, tenant_id).record(
        action=action,
        object_type="User",
        object_id=subject[:36],
        actor_id=subject[:36],
        detail={**detail, "traceId": get_trace_id()},
    )


def _issue(
    idp: MockIdP,
    session: Session,
    *,
    tenant_id: str,
    subject: str,
    roles: list[str],
    email: str | None,
    name: str | None,
    method: str,
) -> dict:
    _validate_tenant(session, tenant_id)
    token = idp.issue_token(
        tenant_id=tenant_id, subject=subject, roles=roles, email=email, name=name
    )
    detail = {"method": method, "roles": roles, "authMode": "mock-idp"}
    _audit(
        session,
        tenant_id=tenant_id,
        action=AuditAction.LOGIN_SUCCEEDED,
        subject=subject,
        detail=detail,
    )
    _audit(
        session,
        tenant_id=tenant_id,
        action=AuditAction.TOKEN_ISSUED,
        subject=subject,
        detail={"method": method, "roles": roles},
    )
    return token


@router.get("/config", response_model=AuthConfigOut, summary="认证配置（前端登录页使用）")
def auth_config(request: Request) -> AuthConfigOut:
    settings = request.app.state.settings
    return AuthConfigOut(
        auth_mode=settings.auth_mode,
        issuer=settings.oidc_issuer,
        client_id=settings.oidc_client_id,
        redirect_uri=settings.oidc_redirect_uri,
        audience=settings.oidc_audience,
        mock_idp_enabled=settings.mock_idp_enabled and request.app.state.mock_idp is not None,
        jwks_enabled=bool(settings.oidc_jwks_uri),
        token_ttl=settings.oidc_token_ttl,
        demo_users=DEMO_USERS if request.app.state.mock_idp is not None else [],
    )


@router.post("/mock-login", response_model=TokenOut, summary="本地 Mock IdP 直接签发令牌（开发/验收）")
def mock_login(
    payload: MockLoginIn,
    request: Request,
    session: Session = Depends(get_session),
) -> TokenOut:
    _require_mock(request)
    tenant = _validate_tenant(session, payload.tenant_id)
    roles = _normalize_roles(payload.roles)
    token = _issue(
        request.app.state.mock_idp,
        session,
        tenant_id=tenant.id,
        subject=payload.subject,
        roles=roles,
        email=payload.email,
        name=payload.name,
        method="mock-login",
    )
    log_event(
        logger,
        "auth.login.succeeded",
        "Mock IdP 登录成功",
        tenantId=tenant.id,
        actorId=payload.subject,
    )
    return TokenOut.model_validate(token)


def _authorize(
    request: Request, payload: AuthorizeIn
) -> AuthorizeOut:
    idp = _require_mock(request)
    settings = request.app.state.settings
    try:
        result = idp.authorize(
            client_id=payload.client_id or settings.oidc_client_id,
            redirect_uri=payload.redirect_uri or settings.oidc_redirect_uri,
            code_challenge=payload.code_challenge,
            code_challenge_method=payload.code_challenge_method,
            tenant_id=payload.tenant_id,
            subject=payload.subject,
            roles=tuple(_normalize_roles(payload.roles)),
            email=payload.email,
            name=payload.name,
            state=payload.state,
        )
    except OidcError as exc:
        log_event(
            logger,
            "auth.token.rejected",
            "授权请求被拒绝",
            level=logging.WARNING,
            errorCode=exc.code,
        )
        raise ApiError(400, exc.code, exc.message) from exc
    return AuthorizeOut.model_validate(result)


@router.get(
    "/authorize",
    response_model=AuthorizeOut,
    summary="OIDC 授权端点（Mock IdP）：校验 client/redirect/PKCE 后返回授权码",
)
def authorize_get(
    request: Request,
    tenant_id: str = Query(alias="tenantId"),
    subject: str = Query(),
    roles: str = Query(default="AUDITOR"),
    code_challenge: str = Query(alias="codeChallenge"),
    code_challenge_method: str = Query(default="S256", alias="codeChallengeMethod"),
    client_id: str | None = Query(default=None, alias="clientId"),
    redirect_uri: str | None = Query(default=None, alias="redirectUri"),
    state: str | None = Query(default=None),
    email: str | None = Query(default=None),
    name: str | None = Query(default=None),
) -> AuthorizeOut:
    payload = AuthorizeIn(
        tenantId=tenant_id,
        subject=subject,
        roles=[item for item in roles.split(",") if item.strip()],
        code_challenge=code_challenge,
        code_challenge_method=code_challenge_method,
        client_id=client_id,
        redirect_uri=redirect_uri,
        state=state,
        email=email,
        name=name,
    )
    return _authorize(request, payload)


@router.post("/authorize", response_model=AuthorizeOut, summary="OIDC 授权端点（JSON 形式，便于自动化测试）")
def authorize_post(payload: AuthorizeIn, request: Request) -> AuthorizeOut:
    return _authorize(request, payload)


@router.get(
    "/authorize-redirect",
    summary="OIDC 授权端点（302 形状）：按真实浏览器流程跳回 redirect_uri?code=...",
)
def authorize_redirect(
    request: Request,
    tenant_id: str = Query(alias="tenantId"),
    subject: str = Query(),
    roles: str = Query(default="AUDITOR"),
    code_challenge: str = Query(alias="codeChallenge"),
    code_challenge_method: str = Query(default="S256", alias="codeChallengeMethod"),
    client_id: str | None = Query(default=None, alias="clientId"),
    redirect_uri: str | None = Query(default=None, alias="redirectUri"),
    state: str | None = Query(default=None),
):
    payload = AuthorizeIn(
        tenantId=tenant_id,
        subject=subject,
        roles=[item for item in roles.split(",") if item.strip()],
        code_challenge=code_challenge,
        code_challenge_method=code_challenge_method,
        client_id=client_id,
        redirect_uri=redirect_uri,
        state=state,
    )
    result = _authorize(request, payload)
    separator = "&" if "?" in result.redirect_uri else "?"
    location = f"{result.redirect_uri}{separator}code={result.code}"
    if result.state:
        location += f"&state={result.state}"
    return RedirectResponse(location, status_code=status.HTTP_302_FOUND)


@router.post("/token", response_model=TokenOut, summary="OIDC 令牌端点（Mock IdP）：授权码 + PKCE 换取令牌")
def token(
    payload: TokenIn,
    request: Request,
    session: Session = Depends(get_session),
) -> TokenOut:
    idp = _require_mock(request)
    try:
        result = idp.exchange(
            code=payload.code,
            code_verifier=payload.code_verifier,
            client_id=payload.client_id or request.app.state.settings.oidc_client_id,
            redirect_uri=payload.redirect_uri or request.app.state.settings.oidc_redirect_uri,
        )
    except OidcError as exc:
        log_event(
            logger,
            "auth.login.failed",
            "授权码换取令牌失败",
            level=logging.WARNING,
            errorCode=exc.code,
        )
        raise ApiError(400, exc.code, exc.message) from exc
    claims = result.get("claims") or {}
    tenant_id = str(claims.get("tenant_id"))
    subject = str(claims.get("sub"))
    _validate_tenant(session, tenant_id)
    _audit(
        session,
        tenant_id=tenant_id,
        action=AuditAction.LOGIN_SUCCEEDED,
        subject=subject,
        detail={"method": "authorization_code", "roles": claims.get("roles")},
    )
    _audit(
        session,
        tenant_id=tenant_id,
        action=AuditAction.TOKEN_ISSUED,
        subject=subject,
        detail={"method": "authorization_code"},
    )
    log_event(
        logger,
        "auth.login.succeeded",
        "授权码换取令牌成功",
        tenantId=tenant_id,
        actorId=subject,
    )
    return TokenOut.model_validate(result)


@router.get("/me", response_model=MeOut, summary="当前认证主体、角色与权限点")
def me(
    ctx: TenantContext = Depends(require_tenant),
) -> MeOut:
    return MeOut(
        subject=ctx.subject or ctx.actor_id or "dev",
        tenant_id=ctx.tenant_id,
        roles=list(ctx.roles),
        permissions=sorted(ctx.permissions),
        auth_mode=ctx.auth_mode,
        token_expires_at=None,
    )
