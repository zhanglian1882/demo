"""角色与权限点定义（RBAC）。

权限点覆盖需求要求的七类能力：查看、复核、报告生成、报告审批、报告导出、
规则管理、系统管理；额外提供文档接入权限，避免把"上传/解析"绑到只读角色上。

角色映射规则：
- 支持 OIDC claims 中的 `roles`、`realm_access.roles`、`groups` 三类声明；
- 角色名大小写不敏感，允许 `ROLE_` 前缀与常见别名（REVIEWER → OPERATOR）；
- 未知角色忽略，不授予任何权限；无角色时按 VIEWER 处理（最小权限）。
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Iterable


class Permission(str, Enum):
    """权限点（对外的稳定字符串，前后端共用）。"""

    VIEW = "view"
    REVIEW = "review"
    REPORT_GENERATE = "report.generate"
    REPORT_APPROVE = "report.approve"
    REPORT_EXPORT = "report.export"
    RULE_MANAGE = "rule.manage"
    SYSTEM_MANAGE = "system.manage"
    DOCUMENT_MANAGE = "document.manage"


class Role(str, Enum):
    """平台内置角色。"""

    ADMIN = "ADMIN"
    AUDITOR = "AUDITOR"
    OPERATOR = "OPERATOR"
    VIEWER = "VIEWER"


ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.ADMIN: frozenset(Permission),
    Role.AUDITOR: frozenset(
        {
            Permission.VIEW,
            Permission.REVIEW,
            Permission.REPORT_GENERATE,
            Permission.REPORT_APPROVE,
            Permission.REPORT_EXPORT,
        }
    ),
    # 操作员：可上传、复核、生成与导出报告，但不能审批报告、改规则或做系统管理
    Role.OPERATOR: frozenset(
        {
            Permission.VIEW,
            Permission.REVIEW,
            Permission.REPORT_GENERATE,
            Permission.REPORT_EXPORT,
            Permission.DOCUMENT_MANAGE,
        }
    ),
    Role.VIEWER: frozenset({Permission.VIEW}),
}

ROLE_ALIASES: dict[str, Role] = {
    "ADMIN": Role.ADMIN,
    "OWNER": Role.ADMIN,
    "SUPERADMIN": Role.ADMIN,
    "SYSADMIN": Role.ADMIN,
    "AUDITOR": Role.AUDITOR,
    "AUDIT": Role.AUDITOR,
    "OPERATOR": Role.OPERATOR,
    "REVIEWER": Role.OPERATOR,
    "EDITOR": Role.OPERATOR,
    "VIEWER": Role.VIEWER,
    "READONLY": Role.VIEWER,
    "GUEST": Role.VIEWER,
}

DEFAULT_ROLE = Role.VIEWER


def normalize_role(value: str) -> Role | None:
    name = value.strip().upper()
    if name.startswith("ROLE_"):
        name = name[len("ROLE_") :]
    return ROLE_ALIASES.get(name)


def _iter_claim_roles(claims: dict[str, Any]) -> Iterable[str]:
    raw = claims.get("roles")
    if isinstance(raw, str):
        yield raw
    elif isinstance(raw, (list, tuple, set)):
        for item in raw:
            if isinstance(item, str):
                yield item
    realm = claims.get("realm_access")
    if isinstance(realm, dict):
        values = realm.get("roles")
        if isinstance(values, (list, tuple, set)):
            for item in values:
                if isinstance(item, str):
                    yield item
    groups = claims.get("groups")
    if isinstance(groups, (list, tuple, set)):
        for item in groups:
            if isinstance(item, str):
                yield item


def roles_from_claims(claims: dict[str, Any]) -> tuple[Role, ...]:
    """把 OIDC claims 映射为平台角色（去重、稳定排序）。"""
    found: set[Role] = set()
    for value in _iter_claim_roles(claims):
        role = normalize_role(value)
        if role is not None:
            found.add(role)
    if not found:
        return (DEFAULT_ROLE,)
    return tuple(sorted(found, key=lambda item: item.value))


def permissions_for_roles(roles: Iterable[Role | str]) -> frozenset[str]:
    merged: set[str] = set()
    for role in roles:
        resolved = role if isinstance(role, Role) else normalize_role(str(role))
        if resolved is None:
            continue
        merged.update(permission.value for permission in ROLE_PERMISSIONS[resolved])
    return frozenset(merged)


def has_permission(permissions: Iterable[str], permission: Permission | str) -> bool:
    target = permission.value if isinstance(permission, Permission) else permission
    return target in set(permissions)


def all_permissions() -> tuple[str, ...]:
    return tuple(permission.value for permission in Permission)
