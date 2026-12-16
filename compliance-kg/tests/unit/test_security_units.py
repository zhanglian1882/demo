"""安全基础单元测试：角色映射、JWT、Mock IdP PKCE、RLS 语句。"""

from __future__ import annotations

import base64
import hashlib
import time

import pytest

from compliance_security import (
    JwtError,
    MockIdP,
    OidcConfig,
    OidcError,
    Permission,
    Role,
    TokenVerifier,
    normalize_role,
    permissions_for_roles,
    roles_from_claims,
    sign_hs256,
    tenant_policy_statements,
)
from compliance_security.rls import ensure_safe_tenant_id


def _challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def _config(**overrides) -> OidcConfig:
    base = dict(
        issuer="http://mock-issuer",
        client_id="compliance-kg-web",
        redirect_uri="http://127.0.0.1:5173/auth/callback",
        audience="compliance-kg-api",
        local_secret="unit-test-secret",
        token_ttl=600,
        code_ttl=60,
    )
    base.update(overrides)
    return OidcConfig(**base)


def _claims(**overrides) -> dict:
    now = int(time.time())
    claims = {
        "iss": "http://mock-issuer",
        "sub": "u-1",
        "aud": "compliance-kg-api",
        "iat": now,
        "exp": now + 300,
        "tenant_id": "tenant-a",
        "roles": ["AUDITOR"],
    }
    claims.update(overrides)
    return claims


# ---------------------------------------------------------------- 角色映射
def test_roles_from_claim_variants():
    assert roles_from_claims({"roles": ["AUDITOR"]}) == (Role.AUDITOR,)
    assert roles_from_claims({"roles": ["role_admin"]}) == (Role.ADMIN,)
    assert roles_from_claims({"realm_access": {"roles": ["reviewer"]}}) == (Role.OPERATOR,)
    # 未识别的 group 不授予权限
    assert roles_from_claims({"groups": ["/auditors"]}) == (Role.VIEWER,)
    # 无角色按最小权限 VIEWER
    assert roles_from_claims({}) == (Role.VIEWER,)
    # 未知角色不授予权限
    assert roles_from_claims({"roles": ["SPACE_ALIEN"]}) == (Role.VIEWER,)


def test_role_permissions_boundaries():
    operator = permissions_for_roles([Role.OPERATOR])
    assert Permission.REVIEW.value in operator
    assert Permission.REPORT_GENERATE.value in operator
    assert Permission.REPORT_APPROVE.value not in operator
    assert Permission.RULE_MANAGE.value not in operator
    assert Permission.SYSTEM_MANAGE.value not in operator

    auditor = permissions_for_roles([Role.AUDITOR])
    assert Permission.REPORT_APPROVE.value in auditor
    assert Permission.RULE_MANAGE.value not in auditor

    assert permissions_for_roles([Role.VIEWER]) == frozenset({Permission.VIEW.value})
    assert Permission.SYSTEM_MANAGE.value in permissions_for_roles([Role.ADMIN])


def test_normalize_role_aliases():
    assert normalize_role("ROLE_ADMIN") == Role.ADMIN
    assert normalize_role("reviewer") == Role.OPERATOR
    assert normalize_role("readonly") == Role.VIEWER
    assert normalize_role("nobody") is None


# ---------------------------------------------------------------- JWT
def test_jwt_roundtrip_and_verifier():
    token = sign_hs256(_claims(), "unit-test-secret")
    verifier = TokenVerifier(
        issuer="http://mock-issuer", audience="compliance-kg-api", local_secret="unit-test-secret"
    )
    principal = verifier.verify(token)
    assert principal.subject == "u-1"
    assert principal.tenant_id == "tenant-a"
    assert principal.role_names == ("AUDITOR",)
    assert principal.has(Permission.REPORT_APPROVE)


def test_jwt_rejects_bad_signature_and_claims():
    token = sign_hs256(_claims(), "unit-test-secret")
    verifier = TokenVerifier(
        issuer="http://mock-issuer", audience="compliance-kg-api", local_secret="unit-test-secret"
    )
    with pytest.raises(JwtError) as exc:
        verifier.verify(token[:-2] + "xx")
    assert exc.value.code == "JWT_SIGNATURE_INVALID"

    other = TokenVerifier(
        issuer="http://mock-issuer", audience="compliance-kg-api", local_secret="another-secret"
    )
    with pytest.raises(JwtError) as exc:
        other.verify(token)
    assert exc.value.code == "JWT_SIGNATURE_INVALID"

    with pytest.raises(JwtError) as exc:
        TokenVerifier(
            issuer="http://wrong", audience="compliance-kg-api", local_secret="unit-test-secret"
        ).verify(token)
    assert exc.value.code == "JWT_ISSUER_MISMATCH"

    with pytest.raises(JwtError) as exc:
        TokenVerifier(
            issuer="http://mock-issuer", audience="wrong-aud", local_secret="unit-test-secret"
        ).verify(token)
    assert exc.value.code == "JWT_AUDIENCE_MISMATCH"


def test_jwt_rejects_expired_and_missing_tenant():
    expired = _claims(exp=int(time.time()) - 120, iat=int(time.time()) - 600)
    token = sign_hs256(expired, "unit-test-secret")
    verifier = TokenVerifier(
        issuer="http://mock-issuer", audience="compliance-kg-api", local_secret="unit-test-secret"
    )
    with pytest.raises(JwtError) as exc:
        verifier.verify(token)
    assert exc.value.code == "JWT_EXPIRED"

    no_tenant = _claims()
    no_tenant.pop("tenant_id")
    with pytest.raises(JwtError) as exc:
        verifier.verify(sign_hs256(no_tenant, "unit-test-secret"))
    assert exc.value.code == "JWT_TENANT_MISSING"


def test_jwt_rs256_without_jwks_is_explicit_error():
    verifier = TokenVerifier(
        issuer="http://mock-issuer", audience="compliance-kg-api", local_secret="unit-test-secret"
    )
    header = {"alg": "RS256", "typ": "JWT"}
    with pytest.raises(JwtError) as exc:
        verifier._resolver(header)  # noqa: SLF001 - 直接验证分支行为
    assert exc.value.code == "JWKS_NOT_CONFIGURED"


def test_malformed_token_rejected():
    verifier = TokenVerifier(
        issuer="http://mock-issuer", audience="compliance-kg-api", local_secret="unit-test-secret"
    )
    for bad in ("", "abc", "a.b.c"):
        with pytest.raises(JwtError):
            verifier.verify(bad)


# ---------------------------------------------------------------- Mock IdP / PKCE
def test_pkce_authorization_code_flow():
    idp = MockIdP(_config())
    verifier = "verifier-" + "x" * 43
    result = idp.authorize(
        client_id="compliance-kg-web",
        redirect_uri="http://127.0.0.1:5173/auth/callback",
        code_challenge=_challenge(verifier),
        code_challenge_method="S256",
        tenant_id="tenant-a",
        subject="u-auditor",
        roles=["AUDITOR"],
        state="state-1",
    )
    assert result["state"] == "state-1"
    code = str(result["code"])

    with pytest.raises(OidcError) as exc:
        idp.exchange(
            code=code,
            code_verifier="wrong-verifier",
            client_id="compliance-kg-web",
            redirect_uri="http://127.0.0.1:5173/auth/callback",
        )
    assert exc.value.code == "INVALID_GRANT"

    token = idp.exchange(
        code=code,
        code_verifier=verifier,
        client_id="compliance-kg-web",
        redirect_uri="http://127.0.0.1:5173/auth/callback",
    )
    principal = TokenVerifier(
        issuer="http://mock-issuer", audience="compliance-kg-api", local_secret="unit-test-secret"
    ).verify(str(token["access_token"]))
    assert principal.tenant_id == "tenant-a"
    assert principal.role_names == ("AUDITOR",)

    # 授权码一次性
    with pytest.raises(OidcError) as exc:
        idp.exchange(
            code=code,
            code_verifier=verifier,
            client_id="compliance-kg-web",
            redirect_uri="http://127.0.0.1:5173/auth/callback",
        )
    assert exc.value.code == "INVALID_GRANT"


def test_pkce_rejects_wrong_client_redirect_and_missing_challenge():
    idp = MockIdP(_config())
    verifier = "verifier-" + "y" * 43
    common = dict(
        redirect_uri="http://127.0.0.1:5173/auth/callback",
        code_challenge=_challenge(verifier),
        tenant_id="tenant-a",
        subject="u",
        roles=["AUDITOR"],
    )
    with pytest.raises(OidcError) as exc:
        idp.authorize(client_id="evil-client", **common)
    assert exc.value.code == "INVALID_CLIENT"

    with pytest.raises(OidcError) as exc:
        idp.authorize(
            client_id="compliance-kg-web",
            redirect_uri="http://evil.example/callback",
            code_challenge=_challenge(verifier),
            tenant_id="tenant-a",
            subject="u",
            roles=["AUDITOR"],
        )
    assert exc.value.code == "INVALID_REDIRECT_URI"

    with pytest.raises(OidcError) as exc:
        idp.authorize(
            client_id="compliance-kg-web",
            redirect_uri="http://127.0.0.1:5173/auth/callback",
            code_challenge="",
            tenant_id="tenant-a",
            subject="u",
            roles=["AUDITOR"],
        )
    assert exc.value.code == "INVALID_REQUEST"


# ---------------------------------------------------------------- RLS 语句
def test_tenant_policy_statements_shape():
    statements = tenant_policy_statements("findings")
    joined = "\n".join(statements)
    assert "ENABLE ROW LEVEL SECURITY" in joined
    assert "FORCE ROW LEVEL SECURITY" in joined
    assert "CREATE POLICY tenant_isolation ON findings" in joined
    assert "current_setting('app.tenant_id', true)" in joined
    assert "WITH CHECK" in joined

    statements = tenant_policy_statements("tenants", column="id")
    assert "id = current_setting('app.tenant_id', true)" in "\n".join(statements)


def test_tenant_id_whitelist_blocks_injection():
    assert ensure_safe_tenant_id("tenant-a") == "tenant-a"
    for bad in ("tenant'; DROP TABLE users; --", "tenant a", "", "t" * 65):
        with pytest.raises(ValueError):
            ensure_safe_tenant_id(bad)
