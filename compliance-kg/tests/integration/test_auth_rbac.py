"""认证与 RBAC 集成测试（token 模式，本地 Mock IdP）。

覆盖：
- 无令牌 401、错误签名/过期令牌 401；
- 角色 → 权限点映射后的 403（viewer 不能复核、operator 不能审批/系统管理）；
- 跨租户 404、令牌租户与请求头租户冲突 403；
- 授权码 + PKCE 端到端（含错误 verifier 与授权码重放）；
- 登录审计落库。
"""

from __future__ import annotations

import base64
import hashlib
import time
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from compliance_core.config import get_settings
from compliance_security import sign_hs256

TENANT_HEADERS = {"X-Tenant-Id": ""}  # 占位，测试内替换


def _token_settings():
    return replace(
        get_settings(),
        auth_mode="token",
        mock_idp_enabled=True,
        oidc_issuer="http://mock-issuer",
        oidc_audience="compliance-kg-api",
        oidc_local_secret="integration-secret",
        oidc_token_ttl=600,
        oidc_clock_skew=5,
    )


@pytest.fixture()
def token_client(session_factory):
    from app.main import create_app

    with TestClient(create_app(_token_settings())) as client:
        yield client


def _create_tenant(client: TestClient, slug: str = "tenant-a") -> str:
    response = client.post("/v1/tenants", json={"name": f"租户 {slug}", "slug": slug})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _login(client: TestClient, tenant_id: str, roles: list[str], subject: str = "u-test") -> str:
    response = client.post(
        "/v1/auth/mock-login",
        json={"tenantId": tenant_id, "subject": subject, "roles": roles},
    )
    assert response.status_code == 200, response.text
    return response.json()["accessToken"]


def _auth(token: str, tenant_id: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {token}"}
    if tenant_id:
        headers["X-Tenant-Id"] = tenant_id
    return headers


def _create_project(client: TestClient, token: str, tenant_id: str, name: str = "项目A") -> str:
    response = client.post(
        "/v1/projects", json={"name": name}, headers=_auth(token, tenant_id)
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _pkce() -> tuple[str, str]:
    verifier = "verifier-" + "z" * 43
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    return verifier, challenge


def test_auth_config_reports_token_mode(token_client: TestClient):
    response = token_client.get("/v1/auth/config")
    assert response.status_code == 200
    body = response.json()
    assert body["authMode"] == "token"
    assert body["mockIdpEnabled"] is True
    assert {user["subject"] for user in body["demoUsers"]} >= {"u-admin", "u-auditor"}


def test_missing_token_is_401(token_client: TestClient):
    tenant_id = _create_tenant(token_client)
    response = token_client.get("/v1/projects", headers={"X-Tenant-Id": tenant_id})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"
    assert response.headers["WWW-Authenticate"].startswith("Bearer")
    # traceId 透传
    assert response.headers.get("X-Trace-Id")


def test_bad_signature_and_expired_token_are_401(token_client: TestClient):
    tenant_id = _create_tenant(token_client)
    now = int(time.time())
    claims = {
        "iss": "http://mock-issuer",
        "sub": "u",
        "aud": "compliance-kg-api",
        "iat": now - 600,
        "exp": now - 120,
        "tenant_id": tenant_id,
        "roles": ["AUDITOR"],
    }
    expired = sign_hs256(claims, "integration-secret")
    response = token_client.get("/v1/projects", headers=_auth(expired))
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "JWT_EXPIRED"

    fresh = sign_hs256({**claims, "exp": now + 600}, "wrong-secret")
    response = token_client.get("/v1/projects", headers=_auth(fresh))
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "JWT_SIGNATURE_INVALID"


def test_viewer_can_read_but_not_review(token_client: TestClient):
    tenant_id = _create_tenant(token_client)
    admin = _login(token_client, tenant_id, ["ADMIN"], "u-admin")
    project_id = _create_project(token_client, admin, tenant_id)
    viewer = _login(token_client, tenant_id, ["VIEWER"], "u-viewer")

    response = token_client.get(
        f"/v1/projects/{project_id}/review/items", headers=_auth(viewer, tenant_id)
    )
    assert response.status_code == 200, response.text
    assert response.json() == []

    response = token_client.post(
        "/v1/review/items/any-id/actions",
        json={"action": "CONFIRM"},
        headers=_auth(viewer, tenant_id),
    )
    assert response.status_code == 403
    body = response.json()["error"]
    assert body["code"] == "FORBIDDEN"
    assert body["details"]["requiredPermission"] == "review"


def test_operator_cannot_approve_report_or_manage_system(token_client: TestClient):
    tenant_id = _create_tenant(token_client)
    operator = _login(token_client, tenant_id, ["OPERATOR"], "u-operator")

    response = token_client.post(
        "/v1/reports/any-id/approve",
        json={"decision": "APPROVE"},
        headers=_auth(operator, tenant_id),
    )
    assert response.status_code == 403
    assert response.json()["error"]["details"]["requiredPermission"] == "report.approve"

    response = token_client.get("/v1/admin/users", headers=_auth(operator, tenant_id))
    assert response.status_code == 403
    assert response.json()["error"]["details"]["requiredPermission"] == "system.manage"


def test_auditor_passes_permission_gate_then_hits_not_found(token_client: TestClient):
    tenant_id = _create_tenant(token_client)
    auditor = _login(token_client, tenant_id, ["AUDITOR"], "u-auditor")
    response = token_client.post(
        "/v1/reports/missing/approve",
        json={"decision": "APPROVE"},
        headers=_auth(auditor, tenant_id),
    )
    # 权限通过，业务层按"对象不存在"处理，不泄露存在性
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "REPORT_NOT_FOUND"


def test_tenant_mismatch_and_cross_tenant_isolation(token_client: TestClient):
    tenant_a = _create_tenant(token_client, "tenant-a")
    tenant_b = _create_tenant(token_client, "tenant-b")
    admin_a = _login(token_client, tenant_a, ["ADMIN"], "u-admin-a")
    admin_b = _login(token_client, tenant_b, ["ADMIN"], "u-admin-b")
    project_b = _create_project(token_client, admin_b, tenant_b, "B 项目")

    response = token_client.get(
        "/v1/projects", headers=_auth(admin_a, tenant_b)
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "TENANT_MISMATCH"

    response = token_client.get(f"/v1/projects/{project_b}", headers=_auth(admin_a, tenant_a))
    assert response.status_code == 404


def test_pkce_authorization_code_end_to_end(token_client: TestClient):
    tenant_id = _create_tenant(token_client)
    verifier, challenge = _pkce()
    response = token_client.get(
        "/v1/auth/authorize",
        params={
            "tenantId": tenant_id,
            "subject": "u-pkce",
            "roles": "AUDITOR",
            "codeChallenge": challenge,
            "codeChallengeMethod": "S256",
            "state": "abc",
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["state"] == "abc"
    code = payload["code"]

    # 错误 verifier
    response = token_client.post(
        "/v1/auth/token",
        json={"code": code, "codeVerifier": "wrong-verifier", "redirectUri": payload["redirectUri"]},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_GRANT"

    response = token_client.post(
        "/v1/auth/token",
        json={"code": code, "codeVerifier": verifier, "redirectUri": payload["redirectUri"]},
    )
    assert response.status_code == 200, response.text
    token = response.json()["accessToken"]

    response = token_client.get("/v1/projects", headers=_auth(token))
    assert response.status_code == 200

    # 授权码重放
    response = token_client.post(
        "/v1/auth/token",
        json={"code": code, "codeVerifier": verifier, "redirectUri": payload["redirectUri"]},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_GRANT"


def test_me_and_login_audit(token_client: TestClient):
    tenant_id = _create_tenant(token_client)
    admin = _login(token_client, tenant_id, ["ADMIN"], "u-admin")
    response = token_client.get("/v1/auth/me", headers=_auth(admin))
    assert response.status_code == 200
    body = response.json()
    assert body["subject"] == "u-admin"
    assert body["tenantId"] == tenant_id
    assert "system.manage" in body["permissions"]
    assert body["authMode"] == "token"

    response = token_client.get(
        "/v1/admin/audit-logs",
        params={"action": "auth.login.succeeded"},
        headers=_auth(admin, tenant_id),
    )
    assert response.status_code == 200
    rows = response.json()
    assert rows and rows[0]["action"] == "auth.login.succeeded"
    assert rows[0]["detail"]["traceId"]
