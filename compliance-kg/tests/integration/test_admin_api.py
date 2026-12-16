"""系统管理接口测试：用户、角色、审计日志（header 开发模式 + 审计留痕）。"""

from __future__ import annotations

from fastapi.testclient import TestClient


def _tenant(client: TestClient, slug: str = "tenant-a") -> str:
    response = client.post("/v1/tenants", json={"name": f"租户 {slug}", "slug": slug})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _headers(tenant_id: str) -> dict[str, str]:
    return {"X-Tenant-Id": tenant_id, "X-Actor-Id": "u-admin"}


def test_user_crud_and_role_change_audit(client: TestClient):
    tenant_id = _tenant(client)
    headers = _headers(tenant_id)

    response = client.post(
        "/v1/admin/users",
        json={"email": "auditor@example.com", "displayName": "审计员", "role": "AUDITOR"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    user = response.json()
    assert user["role"] == "AUDITOR"
    user_id = user["id"]

    response = client.post(
        "/v1/admin/users",
        json={"email": "auditor@example.com", "displayName": "重复", "role": "VIEWER"},
        headers=headers,
    )
    assert response.status_code == 409

    response = client.post(
        "/v1/admin/users",
        json={"email": "alien@example.com", "displayName": "外星人", "role": "SPACE_ALIEN"},
        headers=headers,
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_ROLE"

    response = client.patch(f"/v1/admin/users/{user_id}", json={"role": "OPERATOR"}, headers=headers)
    assert response.status_code == 200
    assert response.json()["role"] == "OPERATOR"

    response = client.get("/v1/admin/audit-logs", params={"action": "auth.role.changed"}, headers=headers)
    assert response.status_code == 200
    rows = response.json()
    assert len(rows) == 1
    assert rows[0]["detail"] == {"from": "AUDITOR", "to": "OPERATOR", "email": "auditor@example.com"}

    response = client.get("/v1/admin/audit-logs", params={"action": "auth.user.created"}, headers=headers)
    assert response.status_code == 200
    assert len(response.json()) == 1


def test_roles_endpoint_lists_permissions(client: TestClient):
    tenant_id = _tenant(client)
    response = client.get("/v1/admin/roles", headers=_headers(tenant_id))
    assert response.status_code == 200
    roles = {row["name"]: row for row in response.json()}
    assert set(roles) == {"ADMIN", "AUDITOR", "OPERATOR", "VIEWER"}
    assert "report.approve" in roles["AUDITOR"]["permissions"]
    assert "report.approve" not in roles["OPERATOR"]["permissions"]
    assert "system.manage" in roles["ADMIN"]["permissions"]


def test_admin_resources_are_tenant_isolated(client: TestClient):
    tenant_a = _tenant(client, "tenant-a")
    tenant_b = _tenant(client, "tenant-b")
    response = client.post(
        "/v1/admin/users",
        json={"email": "a@example.com", "displayName": "A 用户", "role": "AUDITOR"},
        headers=_headers(tenant_a),
    )
    assert response.status_code == 201
    user_id = response.json()["id"]

    response = client.get("/v1/admin/users", headers=_headers(tenant_b))
    assert response.status_code == 200
    assert response.json() == []

    response = client.patch(
        f"/v1/admin/users/{user_id}", json={"role": "VIEWER"}, headers=_headers(tenant_b)
    )
    assert response.status_code == 404

    response = client.get(
        "/v1/admin/audit-logs", params={"action": "auth.user.created"}, headers=_headers(tenant_b)
    )
    assert response.status_code == 200
    assert response.json() == []


def test_system_info_requires_tenant_context(client: TestClient):
    tenant_id = _tenant(client)
    response = client.get("/v1/system/info", headers=_headers(tenant_id))
    assert response.status_code == 200
    body = response.json()
    assert body["authMode"] == "header"
    assert body["database"] == "sqlite"
    assert body["tenantId"] == tenant_id
