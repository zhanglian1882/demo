"""安全与可观测性支撑包。

- `roles`：权限点、角色与 claims → 角色映射
- `jwt`：HS256 自签与 RS256/JWKS 校验
- `oidc`：本地 Mock IdP（授权码 + PKCE）
- `auth`：`TokenVerifier` 与 `AuthPrincipal`
- `audit`：安全审计动作常量
- `rls`：PostgreSQL 行级安全的请求上下文注入
"""

from compliance_security.audit import AuditAction, SECURITY_AUDIT_ACTIONS
from compliance_security.auth import AuthPrincipal, TokenVerifier
from compliance_security.jwt import JwtError, sign_hs256
from compliance_security.oidc import MockIdP, OidcConfig, OidcError
from compliance_security.roles import (
    DEFAULT_ROLE,
    ROLE_PERMISSIONS,
    Permission,
    Role,
    all_permissions,
    has_permission,
    normalize_role,
    permissions_for_roles,
    roles_from_claims,
)
from compliance_security.rls import apply_tenant_setting, tenant_policy_statements

__all__ = [
    "AuditAction",
    "AuthPrincipal",
    "DEFAULT_ROLE",
    "JwtError",
    "MockIdP",
    "OidcConfig",
    "OidcError",
    "Permission",
    "ROLE_PERMISSIONS",
    "Role",
    "SECURITY_AUDIT_ACTIONS",
    "TokenVerifier",
    "all_permissions",
    "apply_tenant_setting",
    "has_permission",
    "normalize_role",
    "permissions_for_roles",
    "roles_from_claims",
    "sign_hs256",
    "tenant_policy_statements",
]
