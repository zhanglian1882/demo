"""OIDC 授权码 + PKCE（本地 Mock IdP）。

本环境没有公网 IdP，这里实现一个只用于开发/验收的本地 Mock IdP：
- 严格的 authorization code + PKCE(S256) 流程，校验 client_id / redirect_uri / code_verifier；
- 授权码一次性使用、带 TTL；
- 令牌用本地 HS256 测试密钥签发，claims 与真实 OIDC 对齐（iss/sub/aud/exp/iat/tenant_id/roles）。

注意：授权码与令牌状态保存在进程内存，仅适用于单进程演示；生产接入真实 IdP 时
只需保留 `TokenVerifier`（JWKS 校验）并把 `/v1/auth/*` 换成 IdP 的授权端点。
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from dataclasses import dataclass, field

from compliance_security.jwt import sign_hs256


class OidcError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class OidcConfig:
    issuer: str
    client_id: str
    redirect_uri: str
    audience: str
    local_secret: str
    token_ttl: int = 3600
    code_ttl: int = 300
    jwks_uri: str | None = None


@dataclass
class _CodeRecord:
    code: str
    client_id: str
    redirect_uri: str
    code_challenge: str
    code_challenge_method: str
    tenant_id: str
    subject: str
    roles: tuple[str, ...]
    email: str | None
    name: str | None
    scope: str
    expires_at: float
    used: bool = False


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


@dataclass
class MockIdP:
    """本地 Mock IdP：授权码签发与换取令牌。"""

    config: OidcConfig
    _codes: dict[str, _CodeRecord] = field(default_factory=dict)

    # ---- 授权端点 ----
    def authorize(
        self,
        *,
        client_id: str,
        redirect_uri: str,
        code_challenge: str,
        code_challenge_method: str = "S256",
        tenant_id: str,
        subject: str,
        roles: tuple[str, ...] | list[str],
        email: str | None = None,
        name: str | None = None,
        scope: str = "openid profile",
        state: str | None = None,
    ) -> dict[str, object]:
        if client_id != self.config.client_id:
            raise OidcError("INVALID_CLIENT", f"未知 client_id: {client_id}")
        if redirect_uri != self.config.redirect_uri:
            raise OidcError("INVALID_REDIRECT_URI", "redirect_uri 与注册值不一致")
        if not tenant_id or not subject:
            raise OidcError("INVALID_REQUEST", "缺少 tenant_id 或 subject")
        if code_challenge_method not in {"S256", "plain"}:
            raise OidcError("INVALID_REQUEST", "code_challenge_method 仅支持 S256/plain")
        if not code_challenge:
            raise OidcError("INVALID_REQUEST", "授权码流程必须携带 code_challenge（PKCE）")
        if code_challenge_method == "S256" and len(code_challenge) < 43:
            raise OidcError("INVALID_REQUEST", "S256 code_challenge 长度不足")
        normalized_roles = tuple(str(role) for role in roles)
        if not normalized_roles:
            raise OidcError("INVALID_REQUEST", "roles 不能为空")
        code = secrets.token_urlsafe(32)
        self._codes[code] = _CodeRecord(
            code=code,
            client_id=client_id,
            redirect_uri=redirect_uri,
            code_challenge=code_challenge,
            code_challenge_method=code_challenge_method,
            tenant_id=tenant_id,
            subject=subject,
            roles=normalized_roles,
            email=email,
            name=name,
            scope=scope,
            expires_at=time.time() + self.config.code_ttl,
        )
        return {
            "code": code,
            "state": state,
            "redirectUri": redirect_uri,
            "expiresIn": self.config.code_ttl,
        }

    # ---- 令牌端点 ----
    def exchange(
        self,
        *,
        code: str,
        code_verifier: str,
        client_id: str,
        redirect_uri: str,
    ) -> dict[str, object]:
        record = self._codes.get(code)
        if record is None or record.used:
            raise OidcError("INVALID_GRANT", "授权码不存在或已被使用")
        if time.time() > record.expires_at:
            self._codes.pop(code, None)
            raise OidcError("INVALID_GRANT", "授权码已过期")
        if client_id != record.client_id:
            raise OidcError("INVALID_GRANT", "client_id 与授权码不匹配")
        if redirect_uri != record.redirect_uri:
            raise OidcError("INVALID_GRANT", "redirect_uri 与授权码不匹配")
        if not code_verifier:
            raise OidcError("INVALID_GRANT", "缺少 code_verifier")
        if record.code_challenge_method == "S256":
            if _pkce_challenge(code_verifier) != record.code_challenge:
                raise OidcError("INVALID_GRANT", "code_verifier 与 code_challenge 不匹配")
        elif code_verifier != record.code_challenge:
            raise OidcError("INVALID_GRANT", "code_verifier 与 code_challenge 不匹配")
        record.used = True
        self._codes.pop(code, None)
        token = self.issue_token(
            tenant_id=record.tenant_id,
            subject=record.subject,
            roles=record.roles,
            email=record.email,
            name=record.name,
            scope=record.scope,
        )
        return token

    def issue_token(
        self,
        *,
        tenant_id: str,
        subject: str,
        roles: tuple[str, ...] | list[str],
        email: str | None = None,
        name: str | None = None,
        scope: str = "openid profile",
    ) -> dict[str, object]:
        now = int(time.time())
        claims: dict[str, object] = {
            "iss": self.config.issuer,
            "sub": subject,
            "aud": self.config.audience,
            "iat": now,
            "nbf": now,
            "exp": now + self.config.token_ttl,
            "jti": secrets.token_hex(8),
            "tenant_id": tenant_id,
            "roles": list(roles),
            "scope": scope,
            "auth_source": "mock-idp",
        }
        if email:
            claims["email"] = email
        if name:
            claims["name"] = name
        token = sign_hs256(claims, self.config.local_secret)
        return {
            "access_token": token,
            "token_type": "Bearer",
            "expires_in": self.config.token_ttl,
            "scope": scope,
            "claims": claims,
        }
