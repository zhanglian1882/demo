"""系统管理：用户、角色与审计日志查询（最小实现）。

所有接口都需要 `system.manage` 权限（默认仅 ADMIN）；写操作落审计日志，
角色变更单独记 `auth.role.changed`，便于按动作检索。
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.deps import TenantContext, get_session, require_permission
from app.errors import ApiError
from app.schemas import (
    AuditLogOut,
    RoleOut,
    UserCreateIn,
    UserOut,
    UserUpdateIn,
)
from compliance_core.models import User
from compliance_core.repositories import AuditLogRepository, UserRepository
from compliance_security import AuditAction, ROLE_PERMISSIONS, Role, normalize_role

router = APIRouter(prefix="/v1/admin", tags=["admin"])

ROLE_DISPLAY = {
    Role.ADMIN.value: "系统管理员（全部权限）",
    Role.AUDITOR.value: "审计人员（复核 + 报告生成/审批/导出）",
    Role.OPERATOR.value: "操作员（上传、复核、报告生成/导出）",
    Role.VIEWER.value: "只读访客",
}


def _require_role(value: str) -> Role:
    role = normalize_role(value)
    if role is None:
        raise ApiError(
            422, "INVALID_ROLE", f"未知角色：{value}", {"allowed": [item.value for item in Role]}
        )
    return role


def _user_out(user: User) -> UserOut:
    return UserOut.model_validate(user)


@router.get("/users", response_model=list[UserOut], summary="用户列表（租户隔离）")
def list_users(
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(require_permission("system.manage")),
    session: Session = Depends(get_session),
) -> list[UserOut]:
    rows = UserRepository(session, ctx.tenant_id).list(limit=limit, offset=offset)
    return [_user_out(row) for row in rows]


@router.post(
    "/users",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    summary="创建用户（角色须为内置角色）",
)
def create_user(
    payload: UserCreateIn,
    ctx: TenantContext = Depends(require_permission("system.manage")),
    session: Session = Depends(get_session),
) -> UserOut:
    role = _require_role(payload.role)
    repo = UserRepository(session, ctx.tenant_id)
    if repo.get_by_email(payload.email) is not None:
        raise ApiError(409, "USER_EMAIL_EXISTS", "该邮箱已存在")
    user = repo.create(
        email=payload.email,
        display_name=payload.display_name,
        role=role.value,
        is_active=payload.is_active,
    )
    AuditLogRepository(session, ctx.tenant_id).record(
        action=AuditAction.USER_CREATED,
        object_type="User",
        object_id=user.id,
        actor_id=ctx.actor_id,
        detail={"email": user.email, "role": user.role, "isActive": user.is_active},
    )
    return _user_out(user)


@router.patch(
    "/users/{user_id}",
    response_model=UserOut,
    summary="修改用户角色或启用状态（角色变更单独审计）",
)
def update_user(
    user_id: str,
    payload: UserUpdateIn,
    ctx: TenantContext = Depends(require_permission("system.manage")),
    session: Session = Depends(get_session),
) -> UserOut:
    repo = UserRepository(session, ctx.tenant_id)
    user = repo.get(user_id)
    if user is None:
        raise ApiError(404, "USER_NOT_FOUND", "用户不存在")
    changed: dict[str, object] = {}
    if payload.role is not None:
        role = _require_role(payload.role)
        if role.value != user.role:
            previous = user.role
            repo.set_role(user, role.value)
            changed["role"] = {"from": previous, "to": role.value}
            AuditLogRepository(session, ctx.tenant_id).record(
                action=AuditAction.ROLE_CHANGED,
                object_type="User",
                object_id=user.id,
                actor_id=ctx.actor_id,
                detail={"from": previous, "to": role.value, "email": user.email},
            )
    if payload.is_active is not None and payload.is_active != user.is_active:
        changed["isActive"] = {"from": user.is_active, "to": payload.is_active}
        repo.set_active(user, payload.is_active)
    if changed:
        AuditLogRepository(session, ctx.tenant_id).record(
            action=AuditAction.USER_UPDATED,
            object_type="User",
            object_id=user.id,
            actor_id=ctx.actor_id,
            detail=changed,
        )
    return _user_out(user)


@router.get("/roles", response_model=list[RoleOut], summary="内置角色与权限点")
def list_roles(
    ctx: TenantContext = Depends(require_permission("system.manage")),
) -> list[RoleOut]:
    return [
        RoleOut(
            name=role.value,
            permissions=sorted(permission.value for permission in ROLE_PERMISSIONS[role]),
            display_name=ROLE_DISPLAY[role.value],
        )
        for role in Role
    ]


@router.get("/audit-logs", response_model=list[AuditLogOut], summary="审计日志查询（动作/操作人/对象/时间）")
def list_audit_logs(
    action: str | None = Query(default=None, max_length=64),
    actor_id: str | None = Query(default=None, alias="actorId", max_length=64),
    object_type: str | None = Query(default=None, alias="objectType", max_length=64),
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(require_permission("system.manage")),
    session: Session = Depends(get_session),
) -> list[AuditLogOut]:
    rows = AuditLogRepository(session, ctx.tenant_id).list(
        limit=limit,
        offset=offset,
        action=action,
        actor_id=actor_id,
        object_type=object_type,
        since=since,
        until=until,
    )
    return [AuditLogOut.model_validate(row) for row in rows]
