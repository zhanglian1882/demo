"""文档接入 → 解析 → 条款树 → 规则抽取 → 图谱投影 的端到端集成测试。

覆盖：上传 202、重复检测、版本链与 SUPERSEDES、条款树与坐标、实体/三元组、
子图接口、跨租户隔离、解析失败进入异常队列并可重试。
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from worker.main import process_one


def _tenant(client: TestClient, slug: str) -> dict:
    response = client.post("/v1/tenants", json={"name": f"{slug} 租户", "slug": slug})
    assert response.status_code == 201, response.text
    return response.json()


def _project(client: TestClient, tenant_id: str, code: str = "PRJ-DOC-001") -> dict:
    response = client.post(
        "/v1/projects",
        json={"name": "文档测试项目", "code": code},
        headers={"X-Tenant-Id": tenant_id},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _upload(
    client: TestClient,
    tenant_id: str,
    project_id: str,
    path: Path,
    *,
    document_id: str | None = None,
    doc_type: str = "REGULATION",
):
    data = {"docType": doc_type}
    if document_id:
        data["documentId"] = document_id
    mime = "application/pdf" if path.suffix.lower() == ".pdf" else "application/vnd.ms-word"
    return client.post(
        f"/v1/projects/{project_id}/documents",
        files={"file": (path.name, path.read_bytes(), mime)},
        data=data,
        headers={"X-Tenant-Id": tenant_id},
    )


def _run_worker(client: TestClient) -> bool:
    return process_one(
        client.app.state.session_factory,
        client.app.state.graph,
        client.app.state.object_store,
    )


def _setup(client: TestClient, slug: str = "tenant-doc") -> tuple[dict, dict]:
    tenant = _tenant(client, slug)
    project = _project(client, tenant["id"])
    return tenant, project


def test_upload_parse_clauses_graph_end_to_end(client: TestClient, sample_pdf: Path):
    tenant, project = _setup(client)
    headers = {"X-Tenant-Id": tenant["id"]}

    uploaded = _upload(client, tenant["id"], project["id"], sample_pdf)
    assert uploaded.status_code == 202, uploaded.text
    body = uploaded.json()
    assert body["duplicate"] is False
    assert body["jobId"]
    assert body["parseStatus"] == "QUEUED"
    document_id = body["documentId"]
    version_id = body["versionId"]

    # 解析前查条款树：明确 409，而不是空数组
    early = client.get(f"/v1/documents/{document_id}/clauses", headers=headers)
    assert early.status_code == 409
    assert early.json()["error"]["code"] == "DOCUMENT_NOT_PARSED"

    assert _run_worker(client) is True

    detail = client.get(f"/v1/documents/{document_id}", headers=headers).json()
    assert detail["currentVersion"]["parseStatus"] == "SUCCEEDED"
    assert detail["currentVersion"]["pageCount"] == 2
    assert detail["currentVersion"]["clauseCount"] >= 15
    assert detail["currentVersion"]["parser"] == "pymupdf"
    assert detail["versions"][0]["id"] == version_id

    tree = client.get(f"/v1/documents/{document_id}/clauses", headers=headers).json()
    assert tree, "条款树不能为空"
    assert tree[0]["clauseNo"] == "第一章"
    assert tree[0]["page"] == 1
    assert tree[0]["bbox"] is not None
    children = tree[0]["children"]
    assert children and children[0]["level"] == 2

    article = next(node for node in children if node["clauseNo"] == "第一条")
    clause_detail = client.get(f"/v1/clauses/{article['id']}", headers=headers).json()
    assert clause_detail["content"].startswith("第一条")
    assert clause_detail["page"] in (1, 2)
    entity_types = {entity["entityType"] for entity in clause_detail["entities"]}
    assert {"REGULATION", "SUBJECT", "OBLIGATION"} & entity_types
    assert clause_detail["candidateTriples"], "应产出候选三元组"
    assert clause_detail["fusedTriples"], "应产出融合三元组"
    assert clause_detail["fusedTriples"][0]["evidence"], "融合结果必须带证据"

    job = client.get(f"/v1/jobs/{body['jobId']}", headers=headers).json()
    assert job["status"] == "SUCCEEDED"
    assert job["result"]["clauseCount"] >= 15
    assert job["result"]["graph"]["nodes"] >= 15
    assert job["result"]["graph"]["graphBackend"] == "memory"

    subgraph = client.get(f"/v1/graph/documents/{document_id}/subgraph", headers=headers).json()
    labels = {node["label"] for node in subgraph["nodes"]}
    assert {"Document", "Clause", "Entity"} <= labels
    rel_types = {edge["type"] for edge in subgraph["edges"]}
    assert "CONTAINS" in rel_types
    assert "MENTIONS" in rel_types
    assert subgraph["backend"] == "memory"
    document_nodes = [n for n in subgraph["nodes"] if n["label"] == "Document"]
    assert document_nodes[0]["properties"]["title"] == sample_pdf.name


def test_duplicate_upload_is_deduplicated(client: TestClient, sample_pdf: Path):
    tenant, project = _setup(client, slug="tenant-dup")
    headers = {"X-Tenant-Id": tenant["id"]}

    first = _upload(client, tenant["id"], project["id"], sample_pdf)
    assert first.status_code == 202
    second = _upload(client, tenant["id"], project["id"], sample_pdf)

    assert second.status_code == 200, second.text
    body = second.json()
    assert body["duplicate"] is True
    assert body["documentId"] == first.json()["documentId"]
    assert body["versionId"] == first.json()["versionId"]
    assert body["jobId"] is None

    jobs = client.get("/v1/jobs", headers=headers).json()
    assert len(jobs) == 1, "重复上传不应产生新任务"
    documents = client.get("/v1/documents", headers=headers).json()
    assert len(documents) == 1


def test_new_version_chain_and_supersedes_edge(client: TestClient, sample_pdf: Path, sample_docx: Path):
    tenant, project = _setup(client, slug="tenant-version")
    headers = {"X-Tenant-Id": tenant["id"]}

    v1 = _upload(client, tenant["id"], project["id"], sample_pdf).json()
    _run_worker(client)

    v2 = _upload(
        client, tenant["id"], project["id"], sample_docx, document_id=v1["documentId"]
    )
    assert v2.status_code == 202, v2.text
    v2_body = v2.json()
    assert v2_body["versionNo"] == 2
    assert v2_body["documentId"] == v1["documentId"]
    _run_worker(client)

    detail = client.get(f"/v1/documents/{v1['documentId']}", headers=headers).json()
    assert [v["versionNo"] for v in detail["versions"]] == [1, 2]
    assert detail["versions"][1]["supersedesVersionId"] == v1["versionId"]
    assert detail["currentVersion"]["id"] == v2_body["versionId"]

    subgraph = client.get(
        f"/v1/graph/documents/{v1['documentId']}/subgraph", headers=headers
    ).json()
    doc_nodes = [n for n in subgraph["nodes"] if n["label"] == "Document"]
    assert len(doc_nodes) >= 1
    assert any(edge["type"] == "SUPERSEDES" for edge in subgraph["edges"]), (
        "第二版投影后应存在 SUPERSEDES 关系"
    )


def test_documents_and_clauses_are_tenant_isolated(client: TestClient, sample_pdf: Path):
    tenant_a, project_a = _setup(client, slug="tenant-doc-a")
    tenant_b = _tenant(client, "tenant-doc-b")
    project_b = _project(client, tenant_b["id"], code="PRJ-B-DOC")

    uploaded = _upload(client, tenant_a["id"], project_a["id"], sample_pdf).json()
    _run_worker(client)
    document_id = uploaded["documentId"]
    tree = client.get(
        f"/v1/documents/{document_id}/clauses", headers={"X-Tenant-Id": tenant_a["id"]}
    ).json()
    clause_id = tree[0]["id"]

    headers_b = {"X-Tenant-Id": tenant_b["id"]}
    assert client.get("/v1/documents", headers=headers_b).json() == []
    assert client.get(f"/v1/documents/{document_id}", headers=headers_b).status_code == 404
    assert (
        client.get(f"/v1/documents/{document_id}/clauses", headers=headers_b).status_code == 404
    )
    assert client.get(f"/v1/clauses/{clause_id}", headers=headers_b).status_code == 404
    assert (
        client.get(f"/v1/graph/documents/{document_id}/subgraph", headers=headers_b).status_code
        == 404
    )
    assert client.get("/v1/graph/nodes?limit=100", headers=headers_b).json() == []

    # 也不能把文件挂到别人的项目上
    cross = _upload(client, tenant_a["id"], project_b["id"], sample_pdf)
    assert cross.status_code == 404


def test_unsupported_file_type_is_rejected(client: TestClient, tmp_path: Path):
    tenant, project = _setup(client, slug="tenant-type")
    bad = tmp_path / "notes.txt"
    bad.write_text("hello", encoding="utf-8")
    response = _upload(client, tenant["id"], project["id"], bad)
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"


def test_failed_parse_enters_retry_queue(client: TestClient, tmp_path: Path):
    tenant, project = _setup(client, slug="tenant-broken")
    headers = {"X-Tenant-Id": tenant["id"]}

    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4 not a real pdf")
    uploaded = _upload(client, tenant["id"], project["id"], broken)
    assert uploaded.status_code == 202, uploaded.text
    body = uploaded.json()

    assert _run_worker(client) is True

    job = client.get(f"/v1/jobs/{body['jobId']}", headers=headers).json()
    assert job["status"] == "FAILED"
    assert job["errorMessage"]

    detail = client.get(f"/v1/documents/{body['documentId']}", headers=headers).json()
    current = detail["currentVersion"]
    assert current["parseStatus"] == "FAILED"
    assert "ParseError" in current["errorMessage"]

    retried = client.post(
        f"/v1/documents/{body['documentId']}/versions/{body['versionId']}/retry", headers=headers
    )
    assert retried.status_code == 202, retried.text
    assert retried.json()["parseStatus"] == "QUEUED"
    assert retried.json()["jobId"] != body["jobId"]

    assert _run_worker(client) is True
    again = client.get(f"/v1/documents/{body['documentId']}", headers=headers).json()
    assert again["currentVersion"]["parseStatus"] == "FAILED", "同一坏文件重试仍应失败并留痕"
    jobs = client.get("/v1/jobs", headers=headers).json()
    assert len(jobs) == 2
