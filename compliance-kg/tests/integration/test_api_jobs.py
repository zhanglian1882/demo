"""任务接口与 Worker 集成用例：202 语义、状态机、审计留痕。"""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select

from compliance_core.graph import MemoryGraphStore
from compliance_core.models import AuditLog, Job
from worker.main import process_one


def _tenant(client: TestClient, slug: str = "tenant-job") -> dict:
    response = client.post("/v1/tenants", json={"name": f"{slug} 名称", "slug": slug})
    assert response.status_code == 201, response.text
    return response.json()


def _project(client: TestClient, tenant_id: str, code: str = "PRJ-JOB-001") -> dict:
    response = client.post(
        "/v1/projects",
        json={"name": "任务测试项目", "code": code},
        headers={"X-Tenant-Id": tenant_id},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_create_job_returns_202_with_job_id(client: TestClient):
    tenant = _tenant(client)
    project = _project(client, tenant["id"])

    response = client.post(
        f"/v1/projects/{project['id']}/jobs",
        json={"jobType": "system.noop", "payload": {"hello": "world"}},
        headers={"X-Tenant-Id": tenant["id"], "X-Actor-Id": "user-1"},
    )
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "QUEUED"
    assert body["jobType"] == "system.noop"
    assert body["links"]["self"] == f"/v1/jobs/{body['jobId']}"

    detail = client.get(f"/v1/jobs/{body['jobId']}", headers={"X-Tenant-Id": tenant["id"]})
    assert detail.status_code == 200
    payload = detail.json()
    assert payload["status"] == "QUEUED"
    assert payload["payload"] == {"hello": "world"}
    assert payload["attempts"] == 0
    assert payload["startedAt"] is None


def test_invalid_job_type_is_rejected(client: TestClient):
    tenant = _tenant(client)
    project = _project(client, tenant["id"])
    response = client.post(
        f"/v1/projects/{project['id']}/jobs",
        json={"jobType": "invalid job type!", "payload": {}},
        headers={"X-Tenant-Id": tenant["id"]},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_worker_processes_noop_job_to_succeeded(client: TestClient, session_factory):
    tenant = _tenant(client)
    project = _project(client, tenant["id"])
    job_id = client.post(
        f"/v1/projects/{project['id']}/jobs",
        json={"jobType": "system.noop", "payload": {"k": "v"}},
        headers={"X-Tenant-Id": tenant["id"]},
    ).json()["jobId"]

    graph = MemoryGraphStore()
    assert process_one(session_factory, graph) is True

    detail = client.get(f"/v1/jobs/{job_id}", headers={"X-Tenant-Id": tenant["id"]}).json()
    assert detail["status"] == "SUCCEEDED"
    assert detail["attempts"] == 1
    assert detail["startedAt"] is not None and detail["finishedAt"] is not None
    assert detail["result"]["handled"] == "noop"
    assert detail["result"]["echo"] == {"k": "v"}

    with session_factory() as session:
        logs = list(
            session.scalars(select(AuditLog).order_by(AuditLog.created_at))
        )
    actions = [log.action for log in logs]
    assert actions.count("job.started") == 1
    assert actions.count("job.finished") == 1
    assert all(log.tenant_id == tenant["id"] for log in logs)


def test_worker_graph_smoke_job_writes_and_reads_node(client: TestClient, session_factory):
    tenant = _tenant(client, slug="tenant-graph-job")
    project = _project(client, tenant["id"], code="PRJ-GRAPH-001")
    job_id = client.post(
        f"/v1/projects/{project['id']}/jobs",
        json={
            "jobType": "graph.smoke",
            "payload": {"label": "AuditClause", "key": "clause-001", "properties": {"title": "示例条款"}},
        },
        headers={"X-Tenant-Id": tenant["id"]},
    ).json()["jobId"]

    graph = MemoryGraphStore()
    assert process_one(session_factory, graph) is True

    detail = client.get(f"/v1/jobs/{job_id}", headers={"X-Tenant-Id": tenant["id"]}).json()
    assert detail["status"] == "SUCCEEDED"
    assert detail["result"]["graphBackend"] == "memory"
    assert detail["result"]["readBackCount"] == 1
    assert detail["result"]["nodes"][0]["key"] == "clause-001"


def test_worker_marks_unknown_job_type_failed(client: TestClient, session_factory):
    tenant = _tenant(client, slug="tenant-unknown-type")
    project = _project(client, tenant["id"], code="PRJ-UNK-001")
    job_id = client.post(
        f"/v1/projects/{project['id']}/jobs",
        json={"jobType": "unknown.action", "payload": {}},
        headers={"X-Tenant-Id": tenant["id"]},
    ).json()["jobId"]

    assert process_one(session_factory, MemoryGraphStore()) is True

    detail = client.get(f"/v1/jobs/{job_id}", headers={"X-Tenant-Id": tenant["id"]}).json()
    assert detail["status"] == "FAILED"
    assert "未注册的任务类型" in detail["errorMessage"]


def test_cancel_queued_job_then_conflict(client: TestClient):
    tenant = _tenant(client, slug="tenant-cancel")
    project = _project(client, tenant["id"], code="PRJ-CANCEL-001")
    job_id = client.post(
        f"/v1/projects/{project['id']}/jobs",
        json={"jobType": "system.noop", "payload": {}},
        headers={"X-Tenant-Id": tenant["id"]},
    ).json()["jobId"]

    cancelled = client.post(f"/v1/jobs/{job_id}/cancel", headers={"X-Tenant-Id": tenant["id"]})
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"

    again = client.post(f"/v1/jobs/{job_id}/cancel", headers={"X-Tenant-Id": tenant["id"]})
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "JOB_NOT_CANCELLABLE"


def test_jobs_list_filters_by_project_and_status(client: TestClient, session_factory):
    tenant = _tenant(client, slug="tenant-filter")
    project1 = _project(client, tenant["id"], code="PRJ-F1")
    project2 = client.post(
        "/v1/projects",
        json={"name": "第二个项目", "code": "PRJ-F2"},
        headers={"X-Tenant-Id": tenant["id"]},
    ).json()

    for project in (project1, project2):
        client.post(
            f"/v1/projects/{project['id']}/jobs",
            json={"jobType": "system.noop", "payload": {}},
            headers={"X-Tenant-Id": tenant["id"]},
        )

    headers = {"X-Tenant-Id": tenant["id"]}
    assert len(client.get("/v1/jobs", headers=headers).json()) == 2
    assert len(client.get(f"/v1/jobs?projectId={project1['id']}", headers=headers).json()) == 1
    assert client.get("/v1/jobs?status=SUCCEEDED", headers=headers).json() == []
    assert len(client.get("/v1/jobs?status=QUEUED", headers=headers).json()) == 2

    with session_factory() as session:
        stored = list(session.scalars(select(Job)))
    assert {j.project_id for j in stored} == {project1["id"], project2["id"]}
