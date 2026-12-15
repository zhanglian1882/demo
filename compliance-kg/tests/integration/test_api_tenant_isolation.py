"""两个租户的数据隔离集成用例（Task 1 Step 4 的验收点）。

覆盖：
- 项目列表默认只返回当前租户数据；
- 跨租户查询项目 / 任务详情返回 404，且响应体不含对方标识；
- 不能在他租户的项目下创建任务；
- 缺少或伪造租户上下文时的报错。
"""

from __future__ import annotations

from fastapi.testclient import TestClient

TENANT_A = {"name": "甲公司审计部", "slug": "tenant-a"}
TENANT_B = {"name": "乙公司审计部", "slug": "tenant-b"}


def _create_tenant(client: TestClient, payload: dict) -> dict:
    response = client.post("/v1/tenants", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _create_project(client: TestClient, tenant_id: str, name: str, code: str) -> dict:
    response = client.post(
        "/v1/projects",
        json={"name": name, "code": code, "description": f"{name} 描述"},
        headers={"X-Tenant-Id": tenant_id},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _setup_two_tenants(client: TestClient) -> tuple[dict, dict, dict, dict]:
    tenant_a = _create_tenant(client, TENANT_A)
    tenant_b = _create_tenant(client, TENANT_B)
    project_a = _create_project(client, tenant_a["id"], "A 项目", "PRJ-A-001")
    project_b = _create_project(client, tenant_b["id"], "B 项目", "PRJ-B-001")
    return tenant_a, tenant_b, project_a, project_b


def test_tenants_are_created_independently(client: TestClient):
    tenant_a, tenant_b, _, _ = _setup_two_tenants(client)
    assert tenant_a["id"] != tenant_b["id"]
    assert tenant_a["slug"] == "tenant-a"

    listed = client.get("/v1/tenants").json()
    slugs = {t["slug"] for t in listed}
    assert slugs == {"tenant-a", "tenant-b"}


def test_duplicate_tenant_slug_is_rejected(client: TestClient):
    _create_tenant(client, TENANT_A)
    response = client.post("/v1/tenants", json=TENANT_A)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "TENANT_SLUG_EXISTS"


def test_project_list_is_scoped_by_tenant(client: TestClient):
    tenant_a, tenant_b, project_a, project_b = _setup_two_tenants(client)

    list_a = client.get("/v1/projects", headers={"X-Tenant-Id": tenant_a["id"]}).json()
    list_b = client.get("/v1/projects", headers={"X-Tenant-Id": tenant_b["id"]}).json()

    assert [p["id"] for p in list_a] == [project_a["id"]]
    assert [p["id"] for p in list_b] == [project_b["id"]]
    assert project_a["tenantId"] == tenant_a["id"]
    assert project_b["tenantId"] == tenant_b["id"]
    # 隔离不仅是列表过滤：A 的响应里不能出现 B 的任何业务字段
    assert project_b["id"] not in str(list_a)


def test_cross_tenant_project_detail_returns_404(client: TestClient):
    tenant_a, tenant_b, project_a, _ = _setup_two_tenants(client)

    own = client.get(f"/v1/projects/{project_a['id']}", headers={"X-Tenant-Id": tenant_a["id"]})
    assert own.status_code == 200

    other = client.get(
        f"/v1/projects/{project_a['id']}", headers={"X-Tenant-Id": tenant_b["id"]}
    )
    assert other.status_code == 404
    body = other.json()
    assert body["error"]["code"] == "PROJECT_NOT_FOUND"
    assert project_a["id"] not in str(body)


def test_job_isolation_between_tenants(client: TestClient):
    tenant_a, tenant_b, project_a, _ = _setup_two_tenants(client)

    created = client.post(
        f"/v1/projects/{project_a['id']}/jobs",
        json={"jobType": "system.noop", "payload": {"note": "A 的任务"}},
        headers={"X-Tenant-Id": tenant_a["id"]},
    )
    assert created.status_code == 202, created.text
    job_id = created.json()["jobId"]

    own = client.get(f"/v1/jobs/{job_id}", headers={"X-Tenant-Id": tenant_a["id"]})
    assert own.status_code == 200
    assert own.json()["tenantId"] == tenant_a["id"]

    other = client.get(f"/v1/jobs/{job_id}", headers={"X-Tenant-Id": tenant_b["id"]})
    assert other.status_code == 404
    assert other.json()["error"]["code"] == "JOB_NOT_FOUND"
    assert job_id not in str(other.json())

    # B 的任务列表里看不到 A 的任务
    list_b = client.get("/v1/jobs", headers={"X-Tenant-Id": tenant_b["id"]}).json()
    assert list_b == []

    # B 也不能取消 A 的任务
    cancel = client.post(
        f"/v1/jobs/{job_id}/cancel", headers={"X-Tenant-Id": tenant_b["id"]}
    )
    assert cancel.status_code == 404


def test_cannot_create_job_under_other_tenant_project(client: TestClient):
    tenant_a, tenant_b, _, project_b = _setup_two_tenants(client)

    response = client.post(
        f"/v1/projects/{project_b['id']}/jobs",
        json={"jobType": "system.noop", "payload": {}},
        headers={"X-Tenant-Id": tenant_a["id"]},
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "PROJECT_NOT_FOUND"


def test_missing_tenant_header_is_rejected(client: TestClient):
    response = client.get("/v1/projects")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "TENANT_CONTEXT_REQUIRED"


def test_unknown_tenant_header_is_rejected(client: TestClient):
    response = client.get(
        "/v1/projects", headers={"X-Tenant-Id": "00000000-0000-0000-0000-000000000000"}
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "TENANT_NOT_FOUND"


def test_project_code_conflict_within_tenant(client: TestClient):
    tenant_a, _, project_a, _ = _setup_two_tenants(client)
    response = client.post(
        "/v1/projects",
        json={"name": "重复编号项目", "code": project_a["code"]},
        headers={"X-Tenant-Id": tenant_a["id"]},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "PROJECT_CODE_EXISTS"


def test_same_project_code_allowed_in_different_tenants(client: TestClient):
    tenant_a = _create_tenant(client, {"name": "丙公司", "slug": "tenant-c"})
    tenant_b = _create_tenant(client, {"name": "丁公司", "slug": "tenant-d"})
    p1 = _create_project(client, tenant_a["id"], "同编号项目", "SAME-001")
    p2 = _create_project(client, tenant_b["id"], "同编号项目", "SAME-001")
    assert p1["id"] != p2["id"]
    assert p1["code"] == p2["code"] == "SAME-001"
