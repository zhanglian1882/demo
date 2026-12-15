"""第四阶段端到端：版本比对、影响分析、变更集应用/幂等/失败回滚/回退、历史结论冻结、租户隔离。"""

from __future__ import annotations

import json
from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from compliance_core.repositories import (
    ClauseValidityRepository,
    IndexOutboxRepository,
)
from worker.main import process_one

RULE_FILES = [
    "bid-bond.yaml",
    "bid-validity.yaml",
    "bid-qualification.yaml",
    "contract-sign-deadline.yaml",
    "invoice-amount-consistency.yaml",
    "bidder-qualification-existence.yaml",
]


def _jsonable(data):
    return json.loads(json.dumps(data, ensure_ascii=False, default=str))


def _tenant(client: TestClient, slug: str) -> dict:
    response = client.post("/v1/tenants", json={"name": f"{slug} 租户", "slug": slug})
    assert response.status_code == 201, response.text
    return response.json()


def _project(client: TestClient, tenant_id: str, code: str) -> dict:
    response = client.post(
        "/v1/projects", json={"name": "版本变更项目", "code": code}, headers={"X-Tenant-Id": tenant_id}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _upload(
    client: TestClient,
    tenant_id: str,
    project_id: str,
    path: Path,
    *,
    title: str | None = None,
    document_id: str | None = None,
):
    data = {"docType": "REGULATION"}
    if title:
        data["title"] = title
    if document_id:
        data["documentId"] = document_id
    response = client.post(
        f"/v1/projects/{project_id}/documents",
        files={"file": (path.name, path.read_bytes(), "application/pdf")},
        data=data,
        headers={"X-Tenant-Id": tenant_id},
    )
    assert response.status_code == 202, response.text
    return response.json()


def _drain(client: TestClient, limit: int = 10) -> int:
    processed = 0
    while processed < limit and process_one(
        client.app.state.session_factory,
        client.app.state.graph,
        client.app.state.object_store,
    ):
        processed += 1
    return processed


def _prepare_versions(client: TestClient, slug: str, sample_pdf: Path, sample_v2_pdf: Path) -> dict:
    tenant = _tenant(client, slug)
    project = _project(client, tenant["id"], code=f"PRJ-{slug}")
    headers = {"X-Tenant-Id": tenant["id"]}
    first = _upload(
        client,
        tenant["id"],
        project["id"],
        sample_pdf,
        title="工程采购管理办法（样例）",
    )
    second = _upload(
        client,
        tenant["id"],
        project["id"],
        sample_v2_pdf,
        document_id=first["documentId"],
    )
    _drain(client)
    document = client.get(f"/v1/documents/{first['documentId']}", headers=headers).json()
    assert document["versionCount"] == 2
    assert all(item["parseStatus"] == "SUCCEEDED" for item in document["versions"])
    return {
        "tenant": tenant,
        "project": project,
        "headers": headers,
        "document_id": first["documentId"],
        "from_version_id": first["versionId"],
        "to_version_id": second["versionId"],
    }


def _create_rules(client: TestClient, tenant_id: str, pack_dir: Path) -> None:
    for name in RULE_FILES:
        data = _jsonable(yaml.safe_load((pack_dir / "rule-templates" / name).read_text(encoding="utf-8")))
        response = client.post("/v1/rules/versions", json=data, headers={"X-Tenant-Id": tenant_id})
        assert response.status_code == 201, response.text


def _import_facts(client: TestClient, tenant_id: str, project_id: str) -> None:
    path = Path(__file__).resolve().parents[2] / "samples" / "project-facts.sample.json"
    facts = json.loads(path.read_text(encoding="utf-8"))["facts"]
    response = client.post(
        f"/v1/projects/{project_id}/facts",
        json={"facts": facts},
        headers={"X-Tenant-Id": tenant_id},
    )
    assert response.status_code == 201, response.text


def _screen(client: TestClient, tenant_id: str, project_id: str) -> str:
    response = client.post(
        f"/v1/projects/{project_id}/screenings", json={}, headers={"X-Tenant-Id": tenant_id}
    )
    assert response.status_code == 202, response.text
    return response.json()["jobId"]


def _flatten(nodes):
    result = []
    for node in nodes:
        result.append(node)
        result.extend(_flatten(node.get("children") or []))
    return result


def _clause_id(client: TestClient, tenant_id: str, document_id: str, version_id: str, clause_no: str) -> str:
    tree = client.get(
        f"/v1/documents/{document_id}/clauses?versionId={version_id}",
        headers={"X-Tenant-Id": tenant_id},
    ).json()
    for node in _flatten(tree):
        if node["clauseNo"] == clause_no:
            return node["id"]
    raise AssertionError(f"未找到条款 {clause_no}")


def _graph_clause_props(client: TestClient, tenant_id: str, clause_id: str) -> dict:
    nodes = client.app.state.graph.list_nodes(tenant_id=tenant_id, label="Clause", limit=500)
    for node in nodes:
        if node.key == clause_id:
            return dict(node.properties)
    return {}


def _validity_rows(client: TestClient, tenant_id: str, document_id: str):
    session = client.app.state.session_factory()
    try:
        return ClauseValidityRepository(session, tenant_id).list_for_document(document_id)
    finally:
        session.close()


def _index_rows(client: TestClient, tenant_id: str, change_set_id: str):
    session = client.app.state.session_factory()
    try:
        return IndexOutboxRepository(session, tenant_id).list_for_set(change_set_id)
    finally:
        session.close()


def _diff_ids(client: TestClient, headers: dict, change_set_id: str, review_status: str = "pending"):
    return client.get(
        f"/v1/clause-diffs?changeSetId={change_set_id}&needsReview=true&reviewStatus={review_status}",
        headers=headers,
    ).json()


def _create_change_set(client: TestClient, ctx: dict) -> dict:
    response = client.post(
        f"/v1/documents/{ctx['document_id']}/change-sets",
        json={
            "fromVersionId": ctx["from_version_id"],
            "toVersionId": ctx["to_version_id"],
            "title": "样例制度 v1 → v2",
        },
        headers=ctx["headers"],
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_version_compare_impact_changeset_apply_rollback_and_freeze(
    client: TestClient,
    audit_pack_dir: Path,
    sample_pdf: Path,
    sample_v2_pdf: Path,
):
    ctx = _prepare_versions(client, "tenant-change-a", sample_pdf, sample_v2_pdf)
    headers = ctx["headers"]

    # 先跑规则筛查，制造引用旧版本条款的历史 Finding
    _create_rules(client, ctx["tenant"]["id"], audit_pack_dir)
    _import_facts(client, ctx["tenant"]["id"], ctx["project"]["id"])
    job_id = _screen(client, ctx["tenant"]["id"], ctx["project"]["id"])
    _drain(client)
    job = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert job["status"] == "SUCCEEDED", job
    findings = client.get(f"/v1/findings?jobId={job_id}", headers=headers).json()
    assert len(findings) == 6
    frozen = next(item for item in findings if item["objectKey"] == "BID-2026-001")
    frozen_before = {
        "id": frozen["id"],
        "ruleVersion": frozen["ruleVersion"],
        "ruleChecksum": frozen["ruleChecksum"],
        "status": frozen["status"],
    }

    # 1) 版本比对：五种差异全部命中，拆分/合并进入人工确认
    compare = client.get(
        f"/v1/documents/{ctx['document_id']}/versions/compare"
        f"?fromVersionId={ctx['from_version_id']}&toVersionId={ctx['to_version_id']}",
        headers=headers,
    )
    assert compare.status_code == 200, compare.text
    body = compare.json()
    summary = body["summary"]
    assert summary["added"] == 1
    assert summary["modified"] == 1
    assert summary["repealed"] == 1
    assert summary["split"] == 1
    assert summary["merged"] == 1
    assert summary["needsReview"] == 2
    types = {item["changeType"] for item in body["diffs"]}
    assert types == {"ADDED", "MODIFIED", "REPEALED", "SPLIT", "MERGED"}
    assert {item["clauseNo"] for item in body["needsReview"]} == {"第七条", "第十一条"}

    # 2) 影响分析：条款 → 规则 → 历史 Finding → 索引，Finding 受保护
    impact = client.get(
        f"/v1/documents/{ctx['document_id']}/impact-preview"
        f"?fromVersionId={ctx['from_version_id']}&toVersionId={ctx['to_version_id']}",
        headers=headers,
    ).json()
    assert impact["summary"]["rules"] >= 2  # 保证金规则引用第五条；发票规则引用第十二条
    assert impact["summary"]["findings"] >= 1
    assert impact["summary"]["findingsProtected"] == impact["summary"]["findings"]
    items = impact["items"]
    rule_refs = {
        ref
        for item in items
        if item["itemType"] == "RULE"
        for ref in item["detail"]["matchedClauseRefs"]
    }
    assert "工程采购管理办法#第五条" in rule_refs
    protected = [item for item in items if item["itemType"] == "FINDING"]
    assert protected and all(item["protected"] for item in protected)
    assert all(item["detail"]["referencesOldVersion"] for item in protected)
    assert any(item["itemType"] == "INDEX" for item in items)

    # 3) 创建变更集：差异 + 影响清单 + 图谱快照（draft）
    change_set = _create_change_set(client, ctx)
    change_set_id = change_set["id"]
    assert change_set["status"] == "draft"
    assert change_set["summary"]["diff"]["needsReview"] == 2
    assert len(change_set["diffs"]) == 5
    assert len(change_set["snapshots"]) == 1
    snapshot = change_set["snapshots"][0]
    assert snapshot["status"] == "captured"
    assert len(snapshot["digest"]) == 64
    assert snapshot["nodeCount"] > 0

    # 4) 存在待确认差异时应用被拒绝
    blocked = client.post(f"/v1/change-sets/{change_set_id}/apply", json={}, headers=headers)
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["error"]["code"] == "NEEDS_REVIEW"
    assert len(blocked.json()["error"]["details"]["pending"]) == 2

    # 5) 人工锚定确认
    pending = _diff_ids(client, headers, change_set_id)
    assert len(pending) == 2
    for diff in pending:
        reviewed = client.post(
            f"/v1/clause-diffs/{diff['id']}/review",
            json={"decision": "CONFIRMED", "note": "人工确认拆分/合并锚定"},
            headers=headers,
        )
        assert reviewed.status_code == 200, reviewed.text
        assert reviewed.json()["reviewStatus"] == "confirmed"
    again = client.post(
        f"/v1/clause-diffs/{pending[0]['id']}/review",
        json={"decision": "CONFIRMED"},
        headers=headers,
    )
    assert again.status_code == 409
    assert _diff_ids(client, headers, change_set_id) == []

    # 6) 应用（幂等）
    applied = client.post(f"/v1/change-sets/{change_set_id}/apply", json={}, headers=headers)
    assert applied.status_code == 200, applied.text
    applied_body = applied.json()
    assert applied_body["alreadyApplied"] is False
    assert applied_body["status"] == "applied"
    stats = applied_body["stats"]
    assert stats["clausesActivated"] == 5  # 修改1 + 拆分2 + 合并1 + 新增1
    assert stats["clausesRepealed"] == 5  # 修改1 + 拆分1 + 废止1 + 合并2
    assert stats["indexPlaceholders"] == 10

    duplicate = client.post(f"/v1/change-sets/{change_set_id}/apply", json={}, headers=headers)
    assert duplicate.status_code == 200
    assert duplicate.json()["alreadyApplied"] is True

    validity = _validity_rows(client, ctx["tenant"]["id"], ctx["document_id"])
    assert len(validity) == 10
    assert {row.status for row in validity} == {"ACTIVE", "REPEALED"}
    indexes = _index_rows(client, ctx["tenant"]["id"], change_set_id)
    assert len(indexes) == 10
    assert {row.status for row in indexes} == {"PENDING"}

    # 条款效力同时写入图谱投影
    v2_clause = _clause_id(
        client,
        ctx["tenant"]["id"],
        ctx["document_id"],
        ctx["to_version_id"],
        "第五条",
    )
    props = _graph_clause_props(client, ctx["tenant"]["id"], v2_clause)
    assert props.get("validity_status") == "ACTIVE"
    assert props.get("change_set_id") == change_set_id

    # 7) 快照列表
    snapshots = client.get(f"/v1/change-sets/{change_set_id}/snapshots", headers=headers).json()
    assert len(snapshots) == 1
    assert snapshots[0]["status"] == "captured"

    # 8) 历史 Finding 冻结：应用与回退都不改变规则版本与 checksum
    after_apply = client.get(f"/v1/findings/{frozen_before['id']}", headers=headers).json()
    assert after_apply["ruleVersion"] == frozen_before["ruleVersion"]
    assert after_apply["ruleChecksum"] == frozen_before["ruleChecksum"]
    assert after_apply["status"] == frozen_before["status"]

    # 9) 回退（幂等）
    rolled = client.post(f"/v1/change-sets/{change_set_id}/rollback", headers=headers)
    assert rolled.status_code == 200, rolled.text
    rolled_body = rolled.json()
    assert rolled_body["alreadyRolledBack"] is False
    assert rolled_body["status"] == "rolled_back"
    assert rolled_body["indexesReverted"] == 10
    assert rolled_body["findingsChanged"] == 0

    duplicate_rollback = client.post(f"/v1/change-sets/{change_set_id}/rollback", headers=headers)
    assert duplicate_rollback.status_code == 200
    assert duplicate_rollback.json()["alreadyRolledBack"] is True

    assert _validity_rows(client, ctx["tenant"]["id"], ctx["document_id"]) == []
    assert {row.status for row in _index_rows(client, ctx["tenant"]["id"], change_set_id)} == {
        "REVERTED"
    }
    props_after = _graph_clause_props(client, ctx["tenant"]["id"], v2_clause)
    assert "validity_status" not in props_after
    assert "change_set_id" not in props_after

    detail = client.get(f"/v1/change-sets/{change_set_id}", headers=headers).json()
    assert detail["status"] == "rolled_back"
    assert detail["snapshots"][0]["status"] == "restored"

    after_rollback = client.get(f"/v1/findings/{frozen_before['id']}", headers=headers).json()
    assert after_rollback["ruleVersion"] == frozen_before["ruleVersion"]
    assert after_rollback["ruleChecksum"] == frozen_before["ruleChecksum"]
    assert after_rollback["status"] == frozen_before["status"]
    assert len(client.get(f"/v1/findings?jobId={job_id}", headers=headers).json()) == 6

    # 10) 跨租户隔离
    other = _tenant(client, "tenant-change-b")
    other_headers = {"X-Tenant-Id": other["id"]}
    not_found = client.get(
        f"/v1/documents/{ctx['document_id']}/versions/compare"
        f"?fromVersionId={ctx['from_version_id']}&toVersionId={ctx['to_version_id']}",
        headers=other_headers,
    )
    assert not_found.status_code == 404
    assert client.get("/v1/change-sets", headers=other_headers).json() == []
    assert (
        client.get(f"/v1/change-sets/{change_set_id}", headers=other_headers).status_code == 404
    )
    assert (
        client.post(f"/v1/change-sets/{change_set_id}/apply", json={}, headers=other_headers).status_code
        == 404
    )
    assert client.get(f"/v1/clause-diffs?documentId={ctx['document_id']}", headers=other_headers).json() == []


def test_apply_failure_rolls_back_whole_change_set(
    client: TestClient,
    sample_pdf: Path,
    sample_v2_pdf: Path,
    monkeypatch,
):
    import compliance_changes.changeset as changeset_module

    ctx = _prepare_versions(client, "tenant-change-fail", sample_pdf, sample_v2_pdf)
    change_set = _create_change_set(client, ctx)
    change_set_id = change_set["id"]
    v2_clause = _clause_id(
        client, ctx["tenant"]["id"], ctx["document_id"], ctx["to_version_id"], "第五条"
    )

    def boom(*args, **kwargs):
        raise RuntimeError("索引写入模拟失败")

    monkeypatch.setattr(changeset_module, "_write_index_placeholders", boom)
    failed = client.post(
        f"/v1/change-sets/{change_set_id}/apply", json={"force": True}, headers=ctx["headers"]
    )
    assert failed.status_code == 500, failed.text
    error = failed.json()["error"]
    assert error["code"] == "CHANGE_SET_APPLY_FAILED"
    assert "整体回滚" in error["message"]

    # 数据库侧：变更集仍为 draft，条款效力/索引占位均未落库
    detail = client.get(f"/v1/change-sets/{change_set_id}", headers=ctx["headers"]).json()
    assert detail["status"] == "draft"
    assert _validity_rows(client, ctx["tenant"]["id"], ctx["document_id"]) == []
    assert _index_rows(client, ctx["tenant"]["id"], change_set_id) == []

    # 图库侧：应用阶段写入的效力属性已按快照恢复
    props = _graph_clause_props(client, ctx["tenant"]["id"], v2_clause)
    assert "validity_status" not in props
    assert "change_set_id" not in props

    # 失败后修复（monkeypatch 复原）可正常应用，证明整体回滚没有留下脏状态
    monkeypatch.undo()
    retried = client.post(
        f"/v1/change-sets/{change_set_id}/apply", json={"force": True}, headers=ctx["headers"]
    )
    assert retried.status_code == 200, retried.text
    assert retried.json()["alreadyApplied"] is False
    assert len(_validity_rows(client, ctx["tenant"]["id"], ctx["document_id"])) == 10
