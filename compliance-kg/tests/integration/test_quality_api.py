"""本体发布、质量闸门、构建批次与融合裁决 API 集成测试。

覆盖：
- 故意有问题的候选集整批拒入且不写图；
- 通过后的实体数下降、三元组去重、冲突标记与低置信裁决；
- 修复后重跑同一批次（BLOCKED → PROJECTED）；
- 本体发布兼容检查（新增可选字段通过，删除字段拒绝）；
- 跨租户隔离。
"""

from __future__ import annotations

import copy
import json

from fastapi.testclient import TestClient

from compliance_core.config import REPO_ROOT
from worker.main import process_one

SAMPLES = REPO_ROOT / "samples" / "quality"


def _sample(name: str) -> dict:
    return json.loads((SAMPLES / name).read_text(encoding="utf-8"))


def _tenant(client: TestClient, slug: str) -> dict:
    response = client.post("/v1/tenants", json={"name": f"{slug} 租户", "slug": slug})
    assert response.status_code == 201, response.text
    return response.json()


def _project(client: TestClient, tenant_id: str, code: str = "PRJ-Q-001") -> dict:
    response = client.post(
        "/v1/projects",
        json={"name": "质量闸门测试项目", "code": code},
        headers={"X-Tenant-Id": tenant_id},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _setup(client: TestClient, slug: str = "tenant-quality") -> tuple[dict, dict]:
    tenant = _tenant(client, slug)
    project = _project(client, tenant["id"])
    return tenant, project


def _create_batch(client: TestClient, tenant_id: str, project_id: str, payload: dict):
    return client.post(
        f"/v1/projects/{project_id}/build-batches",
        json=payload,
        headers={"X-Tenant-Id": tenant_id},
    )


def test_prerequisite_ontology_registered(client: TestClient):
    tenant = _tenant(client, "tenant-onto-list")
    versions = client.get(
        "/v1/ontologies?domainPack=audit", headers={"X-Tenant-Id": tenant["id"]}
    )
    assert versions.status_code == 200, versions.text
    items = versions.json()
    assert any(item["version"] == "0.2.0" and item["status"] == "published" for item in items)


def test_bad_batch_is_blocked_and_does_not_write_graph(client: TestClient):
    tenant, project = _setup(client)
    headers = {"X-Tenant-Id": tenant["id"]}

    response = _create_batch(
        client, tenant["id"], project["id"], _sample("candidates.bad.json")
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "BLOCKED"
    assert body["fusedEntityCount"] == 0
    assert body["report"]["status"] == "BLOCKED"
    assert body["report"]["errorCount"] > 0
    categories = {item["category"] for item in body["report"]["issues"]}
    assert categories == {"CONSISTENCY", "COMPLETENESS", "FORMAT"}
    codes = {item["errorCode"] for item in body["report"]["issues"]}
    assert "DANGLING_CLAUSE_REF" in codes
    assert "WRONG_ENDPOINT_TYPE" in codes
    assert "MISSING_REQUIRED_PROPERTY" in codes
    assert "INVALID_DATE" in codes
    assert any(
        item["locator"].get("clauseNo") == "第九十九条"
        for item in body["report"]["issues"]
    )

    graph = client.app.state.graph
    nodes = graph.list_nodes(tenant_id=tenant["id"], label="ProjectEntity", limit=50)
    assert nodes == []

    listed = client.get(
        f"/v1/projects/{project['id']}/build-batches?status=BLOCKED", headers=headers
    )
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    report = client.get(f"/v1/build-batches/{body['id']}/report", headers=headers)
    assert report.status_code == 200
    assert report.json()["status"] == "BLOCKED"


def test_good_batch_fuses_dedupes_and_supports_decisions(client: TestClient):
    tenant, project = _setup(client, "tenant-quality-good")
    headers = {"X-Tenant-Id": tenant["id"]}

    response = _create_batch(
        client, tenant["id"], project["id"], _sample("candidates.good.json")
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "PROJECTED"
    assert body["report"]["status"] == "PASSED"
    fusion = body["summary"]["fusion"]
    assert fusion["entityCountAfter"] < fusion["entityCountBefore"]
    assert fusion["duplicateTriplesRemoved"] >= 2
    assert fusion["conflictCandidates"] >= 1
    assert fusion["pendingReviewCandidates"] >= 1

    graph = client.app.state.graph
    nodes = graph.list_nodes(tenant_id=tenant["id"], label="ProjectEntity", limit=100)
    assert len(nodes) == fusion["entityCountAfter"]

    candidates = client.get(
        f"/v1/projects/{project['id']}/fusion/candidates?status=PENDING", headers=headers
    )
    assert candidates.status_code == 200
    items = candidates.json()
    assert any(item["candidateType"] == "ENTITY_MERGE" for item in items)
    assert any(item["candidateType"] == "TRIPLE_CONFLICT" for item in items)

    merge = next(item for item in items if item["candidateType"] == "ENTITY_MERGE")
    approved = client.post(
        f"/v1/fusion-candidates/{merge['id']}/approve",
        json={"reason": "同名主体人工确认"},
        headers=headers,
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "APPROVED"
    assert approved.json()["mergeRecordCreated"] == 1

    duplicate = client.post(
        f"/v1/fusion-candidates/{merge['id']}/approve", json={}, headers=headers
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "FUSION_CANDIDATE_DECIDED"

    conflict = next(item for item in items if item["candidateType"] == "TRIPLE_CONFLICT")
    rejected = client.post(
        f"/v1/fusion-candidates/{conflict['id']}/reject",
        json={"reason": "保留两条原始关系"},
        headers=headers,
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "REJECTED"

    merges = client.get(f"/v1/projects/{project['id']}/fusion/merges", headers=headers)
    assert merges.status_code == 200
    merge_body = merges.json()
    assert any(item["status"] == "MANUAL" for item in merge_body["merges"])
    assert any(item["source"] == "MANUAL" for item in merge_body["aliases"])


def test_precheck_does_not_persist_and_rerun_after_fix(client: TestClient):
    tenant, project = _setup(client, "tenant-quality-rerun")
    headers = {"X-Tenant-Id": tenant["id"]}

    precheck = client.post(
        f"/v1/projects/{project['id']}/quality/precheck",
        json=_sample("candidates.bad.json"),
        headers=headers,
    )
    assert precheck.status_code == 200, precheck.text
    assert precheck.json()["status"] == "BLOCKED"
    assert client.get(
        f"/v1/projects/{project['id']}/build-batches", headers=headers
    ).json() == []

    blocked = _create_batch(
        client, tenant["id"], project["id"], _sample("candidates.bad.json")
    ).json()
    assert blocked["status"] == "BLOCKED"

    rerun = client.post(
        f"/v1/build-batches/{blocked['id']}/rerun",
        json=_sample("candidates.good.json"),
        headers=headers,
    )
    assert rerun.status_code == 200, rerun.text
    body = rerun.json()
    assert body["status"] == "PROJECTED"
    assert body["report"]["status"] == "PASSED"
    assert [item["attempt"] for item in body["reports"]] == [1, 2]
    assert body["summary"]["fusion"]["entityCountAfter"] < body["entityCount"]

    graph = client.app.state.graph
    assert graph.list_nodes(tenant_id=tenant["id"], label="ProjectEntity", limit=100)

    # 已投影批次不允许再次重跑，避免静默覆盖已写图的结果
    again = client.post(
        f"/v1/build-batches/{blocked['id']}/rerun",
        json=_sample("candidates.good.json"),
        headers=headers,
    )
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "BATCH_NOT_RERUNNABLE"


def test_ontology_publish_compatibility(client: TestClient):
    tenant = _tenant(client, "tenant-onto-publish")
    headers = {"X-Tenant-Id": tenant["id"]}
    versions = client.get("/v1/ontologies?domainPack=audit", headers=headers).json()
    base = next(item for item in versions if item["version"] == "0.2.0")
    detail = client.get(f"/v1/ontologies/{base['id']}", headers=headers).json()
    definition = copy.deepcopy(detail["definition"])

    compatible = copy.deepcopy(definition)
    compatible["ontologyVersion"] = "0.2.1"
    for entity in compatible["entityTypes"]:
        if entity["name"] == "Bid":
            entity["properties"].append(
                {
                    "name": "performanceBond",
                    "displayName": "履约保证金",
                    "dataType": "AMOUNT",
                    "required": False,
                }
            )
    published = client.post(
        "/v1/ontologies",
        json={
            "domainPack": "audit",
            "version": "0.2.1",
            "definition": compatible,
        },
        headers=headers,
    )
    assert published.status_code == 201, published.text
    assert published.json()["compatibility"]["compatible"] is True

    duplicate = client.post(
        "/v1/ontologies",
        json={"domainPack": "audit", "version": "0.2.1", "definition": compatible},
        headers=headers,
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "ONTOLOGY_VERSION_EXISTS"

    breaking = copy.deepcopy(definition)
    breaking["ontologyVersion"] = "0.2.2"
    for entity in breaking["entityTypes"]:
        if entity["name"] == "Bid":
            entity["properties"] = [
                item for item in entity["properties"] if item["name"] != "bondAmount"
            ]
    rejected = client.post(
        "/v1/ontologies",
        json={"domainPack": "audit", "version": "0.2.2", "definition": breaking},
        headers=headers,
    )
    assert rejected.status_code == 409
    error = rejected.json()["error"]
    assert error["code"] == "ONTOLOGY_INCOMPATIBLE"
    assert error["details"]["compatible"] is False
    assert any(
        item["code"] == "PROPERTY_REMOVED" for item in error["details"]["breaking"]
    )


def test_cross_tenant_isolation(client: TestClient):
    tenant_a, project_a = _setup(client, "tenant-quality-a")
    tenant_b = _tenant(client, "tenant-quality-b")
    headers_b = {"X-Tenant-Id": tenant_b["id"]}

    batch = _create_batch(
        client, tenant_a["id"], project_a["id"], _sample("candidates.good.json")
    ).json()
    candidates = client.get(
        f"/v1/projects/{project_a['id']}/fusion/candidates",
        headers={"X-Tenant-Id": tenant_a["id"]},
    ).json()

    assert client.get(
        f"/v1/build-batches/{batch['id']}", headers=headers_b
    ).status_code == 404
    assert client.get(
        f"/v1/build-batches/{batch['id']}/report", headers=headers_b
    ).status_code == 404
    assert client.get(
        f"/v1/projects/{project_a['id']}/build-batches", headers=headers_b
    ).status_code == 404
    assert client.get(
        f"/v1/projects/{project_a['id']}/fusion/candidates", headers=headers_b
    ).status_code == 404
    if candidates:
        assert client.post(
            f"/v1/fusion-candidates/{candidates[0]['id']}/approve",
            json={},
            headers=headers_b,
        ).status_code == 404


def test_pipeline_quality_gate_blocks_document_write(
    client: TestClient, sample_pdf, monkeypatch
):
    """解析流水线在质量闸门失败时：版本 BLOCKED、批次 BLOCKED、且不写实体与图谱。"""
    import compliance_ingestion.pipeline as pipeline

    original = pipeline._build_candidate_payload

    def broken_payload(**kwargs):
        payload = original(**kwargs)
        payload["entities"].append(
            {
                "id": "BROKEN-1",
                "entityType": "Bid",
                "entityKey": "BID-2024-999",
                "properties": {},
                "clauseNo": "第九十九条",
            }
        )
        return payload

    monkeypatch.setattr(pipeline, "_build_candidate_payload", broken_payload)
    tenant, project = _setup(client, "tenant-quality-pipeline")
    headers = {"X-Tenant-Id": tenant["id"]}

    upload = client.post(
        f"/v1/projects/{project['id']}/documents",
        files={"file": (sample_pdf.name, sample_pdf.read_bytes(), "application/pdf")},
        data={"docType": "REGULATION"},
        headers=headers,
    )
    assert upload.status_code == 202, upload.text
    body = upload.json()
    assert process_one(
        client.app.state.session_factory,
        client.app.state.graph,
        client.app.state.object_store,
    )

    detail = client.get(f"/v1/documents/{body['documentId']}", headers=headers).json()
    version = detail["currentVersion"]
    assert version["parseStatus"] == "BLOCKED"
    assert "QUALITY_GATE_BLOCKED" in version["errorMessage"]

    batches = client.get(
        f"/v1/projects/{project['id']}/build-batches?status=BLOCKED", headers=headers
    ).json()
    assert len(batches) == 1
    report = client.get(f"/v1/build-batches/{batches[0]['id']}/report", headers=headers)
    assert report.status_code == 200
    codes = {item["errorCode"] for item in report.json()["issues"]}
    assert "DANGLING_CLAUSE_REF" in codes

    # 整批拒入：实体、三元组与图谱都没有写入
    assert client.app.state.graph.list_nodes(
        tenant_id=tenant["id"], label="Document", limit=10
    ) == []
    clauses = client.get(
        f"/v1/documents/{body['documentId']}/clauses", headers=headers
    )
    assert clauses.status_code == 200
    assert len(clauses.json()) > 0

    job = client.get(f"/v1/jobs/{body['jobId']}", headers=headers).json()
    assert job["status"] == "FAILED"
    assert "QUALITY_GATE_BLOCKED" in (job["errorMessage"] or "")
