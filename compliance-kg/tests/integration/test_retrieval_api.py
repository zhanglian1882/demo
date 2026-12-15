"""混合检索 API 集成测试：三路召回、RRF、过滤、租户隔离。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from worker.main import process_one


def _tenant(client: TestClient, slug: str) -> dict:
    response = client.post("/v1/tenants", json={"name": f"{slug} 租户", "slug": slug})
    assert response.status_code == 201, response.text
    return response.json()


def _project(client: TestClient, tenant_id: str, code: str = "PRJ-RET-001") -> dict:
    response = client.post(
        "/v1/projects",
        json={"name": "混合检索项目", "code": code},
        headers={"X-Tenant-Id": tenant_id},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _drain(client: TestClient, limit: int = 5) -> int:
    processed = 0
    while processed < limit and process_one(
        client.app.state.session_factory,
        client.app.state.graph,
        client.app.state.object_store,
    ):
        processed += 1
    return processed


def _upload_pdf(client: TestClient, tenant_id: str, project_id: str, path: Path) -> dict:
    response = client.post(
        f"/v1/projects/{project_id}/documents",
        files={"file": (path.name, path.read_bytes(), "application/pdf")},
        data={"docType": "REGULATION", "title": "工程采购管理办法（样例）"},
        headers={"X-Tenant-Id": tenant_id},
    )
    assert response.status_code == 202, response.text
    return response.json()


def _search(client: TestClient, tenant_id: str, project_id: str, payload: dict):
    return client.post(
        f"/v1/projects/{project_id}/retrieval/search",
        json=payload,
        headers={"X-Tenant-Id": tenant_id},
    )


def test_three_channels_hybrid_rrf_and_filters(
    client: TestClient, sample_pdf: Path
):
    tenant = _tenant(client, "tenant-retrieval-a")
    project = _project(client, tenant["id"])
    headers = {"X-Tenant-Id": tenant["id"]}
    upload = _upload_pdf(client, tenant["id"], project["id"], sample_pdf)
    _drain(client)

    bm25 = _search(
        client, tenant["id"], project["id"],
        {"query": "投标保证金", "mode": "bm25", "topK": 5},
    )
    assert bm25.status_code == 200, bm25.text
    bm25_body = bm25.json()
    assert bm25_body["hits"], bm25_body
    assert bm25_body["hits"][0]["channels"] == ["BM25"]
    assert "保证金" in bm25_body["hits"][0]["content"]
    assert bm25_body["hits"][0]["rank"] == 1
    assert bm25_body["diagnostics"]["embedding"]["isModel"] is False

    vector = _search(
        client, tenant["id"], project["id"],
        {"query": "投标保证金比例", "mode": "vector", "topK": 5},
    )
    assert vector.status_code == 200, vector.text
    vector_body = vector.json()
    assert vector_body["hits"]
    assert vector_body["diagnostics"]["embedding"]["provider"] == "local-hashing-tfidf-v1"
    assert vector_body["hits"][0]["channels"] == ["VECTOR"]

    relation = _search(
        client, tenant["id"], project["id"],
        {"query": "投标保证金", "mode": "relation", "topK": 5},
    )
    assert relation.status_code == 200, relation.text
    relation_body = relation.json()
    assert relation_body["hits"], relation_body["diagnostics"]
    assert relation_body["diagnostics"]["relation"]["backend"] == "memory"
    assert relation_body["diagnostics"]["relation"]["entityHits"] >= 1

    hybrid = _search(
        client, tenant["id"], project["id"],
        {"query": "投标保证金不得超过控制价", "mode": "hybrid", "topK": 5},
    )
    assert hybrid.status_code == 200, hybrid.text
    hybrid_body = hybrid.json()
    assert hybrid_body["hits"]
    clause_ids = [hit["clauseId"] for hit in hybrid_body["hits"]]
    assert len(clause_ids) == len(set(clause_ids))
    assert hybrid_body["hits"][0]["rrfScore"] is not None
    assert any(len(hit["channels"]) >= 2 for hit in hybrid_body["hits"])
    assert [hit["rank"] for hit in hybrid_body["hits"]] == list(
        range(1, len(hybrid_body["hits"]) + 1)
    )

    restricted = _search(
        client, tenant["id"], project["id"],
        {
            "query": "投标保证金",
            "mode": "hybrid",
            "filters": {"documentIds": ["not-exists"]},
        },
    )
    assert restricted.status_code == 200
    assert restricted.json()["hits"] == []

    repealed = _search(
        client, tenant["id"], project["id"],
        {"query": "投标保证金", "mode": "hybrid", "filters": {"validityStatus": "REPEALED"}},
    )
    assert repealed.status_code == 200
    assert repealed.json()["hits"] == []

    runs = client.get(
        f"/v1/projects/{project['id']}/retrieval/runs", headers=headers
    )
    assert runs.status_code == 200
    assert len(runs.json()) >= 4
    assert runs.json()[0]["embeddingProvider"] == "local-hashing-tfidf-v1"
    assert runs.json()[0]["isModel"] is False

    other = _tenant(client, "tenant-retrieval-b")
    cross = _search(
        client, other["id"], project["id"], {"query": "投标保证金", "mode": "bm25"}
    )
    assert cross.status_code == 404
    assert client.get(
        f"/v1/projects/{project['id']}/retrieval/runs",
        headers={"X-Tenant-Id": other["id"]},
    ).status_code == 404
