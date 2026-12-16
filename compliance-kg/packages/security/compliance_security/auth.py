"""令牌校验与认证主体。

`TokenVerifier` 只做两件事：
1. 校验签名与标准声明（iss/aud/exp/nbf/iat）；
2. 把 claims 映射为平台角色与权限点。

业务代码只接触 `AuthPrincipal`，不关心令牌来自本地 Mock IdP 还是真实 IdP。
"""

from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from compliance_security.jwt import (
    HmacKeyResolver,
    JwksKeyResolver,
    JwtError,
    decode_jwt,
)
from compliance_security.roles import (
    Permission,
    Role,
    permissions_for_roles,
    roles_from_claims,
)


@dataclass(frozen=True)
class AuthPrincipal:
    subject: str
    tenant_id: str
    roles: tuple[Role, ...]
    permissions: frozenset[str]
    claims: dict[str, Any] = field(default_factory=dict)
    email: str | None = None
    display_name: str | None = None

    @property
    def role_names(self) -> tuple[str, ...]:
        return tuple(role.value for role in self.roles)

    def has(self, permission: Permission | str) -> bool:
        target = permission.value if isinstance(permission, Permission) else permission
        return target in self.permissions


class JwksFetchError(RuntimeError):
    pass


def _fetch_json(uri: str) -> dict[str, Any]:
    try:  # pragma: no cover - 需要外部 IdP 网络
        with urllib.request.urlopen(uri, timeout=3) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise JwksFetchError(f"拉取 JWKS 失败：{type(exc).__name__}: {exc}") from exc


class TokenVerifier:
    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        local_secret: str,
        jwks_uri: str | None = None,
        jwks: dict[str, Any] | None = None,
        leeway: int = 30,
        fetch=_fetch_json,
    ) -> None:
        self.issuer = issuer
        self.audience = audience
        self.leeway = leeway
        self._local = HmacKeyResolver(local_secret)
        self._jwks: JwksKeyResolver | None = None
        if jwks_uri or jwks:
            self._jwks = JwksKeyResolver(
                jwks=dict(jwks or {}),
                jwks_uri=jwks_uri,
                fetch=fetch,
            )

    def _resolver(self, header: dict[str, Any]):
        alg = str(header.get("alg") or "")
        if alg == "HS256":
            return self._local(header)
        if alg in {"RS256", "RS384", "RS512"}:
            if self._jwks is None:
                raise JwtError("JWKS_NOT_CONFIGURED", "未配置 OIDC_JWKS_URI，无法校验非对称签名令牌")
            return self._jwks(header)
        raise JwtError("JWT_ALG_NOT_ALLOWED", f"不支持的签名算法: {alg or '空'}")

    def verify(self, token: str) -> AuthPrincipal:
        claims = decode_jwt(
            token,
            key_resolver=self._resolver,
            issuer=self.issuer,
            audience=self.audience,
            leeway=self.leeway,
        )
        subject = claims.get("sub")
        tenant_id = claims.get("tenant_id") or claims.get("tid")
        if not isinstance(subject, str) or not subject:
            raise JwtError("JWT_SUBJECT_MISSING", "令牌缺少 sub")
        if not isinstance(tenant_id, str) or not tenant_id:
            raise JwtError("JWT_TENANT_MISSING", "令牌缺少 tenant_id 声明")
        roles = roles_from_claims(claims)
        return AuthPrincipal(
            subject=subject,
            tenant_id=tenant_id,
            roles=roles,
            permissions=permissions_for_roles(roles),
            claims=claims,
            email=claims.get("email") if isinstance(claims.get("email"), str) else None,
            display_name=claims.get("name") if isinstance(claims.get("name"), str) else None,
        )
