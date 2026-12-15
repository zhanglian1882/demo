"""规则筛查端到端：事实导入 → 规则执行 → Finding/推理链 → 优先级裁决与版本冻结。"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import yaml
from fastapi.testclient import TestClient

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


def _project(client: TestClient, tenant_id: str, code: str = "PRJ-SCREEN-001") -> dict:
    response = client.post(
        "/v1/projects",
        json={"name": "规则筛查项目", "code": code},
        headers={"X-Tenant-Id": tenant_id},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _rule(pack_dir: Path, name: str) -> dict:
    return _jsonable(
        yaml.safe_load((pack_dir / "rule-templates" / name).read_text(encoding="utf-8"))
    )


def _create_rule(client: TestClient, tenant_id: str, data: dict) -> dict:
    response = client.post(
        "/v1/rules/versions", json=data, headers={"X-Tenant-Id": tenant_id}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _sample_facts() -> list[dict]:
    path = Path(__file__).resolve().parents[2] / "samples" / "project-facts.sample.json"
    return json.loads(path.read_text(encoding="utf-8"))["facts"]


def _import_facts(client: TestClient, tenant_id: str, project_id: str, facts=None):
    response = client.post(
        f"/v1/projects/{project_id}/facts",
        json={"facts": facts or _sample_facts()},
        headers={"X-Tenant-Id": tenant_id},
    )
    assert response.status_code == 201, response.text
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


def _screen(client: TestClient, tenant_id: str, project_id: str, payload: dict | None = None) -> str:
    response = client.post(
        f"/v1/projects/{project_id}/screenings",
        json=payload or {},
        headers={"X-Tenant-Id": tenant_id},
    )
    assert response.status_code == 202, response.text
    return response.json()["jobId"]


def _upload_pdf(client: TestClient, tenant_id: str, project_id: str, path: Path):
    response = client.post(
        f"/v1/projects/{project_id}/documents",
        files={"file": (path.name, path.read_bytes(), "application/pdf")},
        data={"docType": "REGULATION", "title": "工程采购管理办法（样例）"},
        headers={"X-Tenant-Id": tenant_id},
    )
    assert response.status_code == 202, response.text


def test_rule_screening_end_to_end_with_clause_coordinates(
    client: TestClient, audit_pack_dir: Path, sample_pdf: Path
):
    tenant = _tenant(client, "tenant-screen-a")
    project = _project(client, tenant["id"])
    headers = {"X-Tenant-Id": tenant["id"]}

    # 先上传样例文档并解析，用于验证法律依据能解析到页码/坐标
    _upload_pdf(client, tenant["id"], project["id"], sample_pdf)
    for name in RULE_FILES:
        _create_rule(client, tenant["id"], _rule(audit_pack_dir, name))
    imported = _import_facts(client, tenant["id"], project["id"])
    assert imported["imported"] == 9

    job_id = _screen(client, tenant["id"], project["id"])
    assert _drain(client) >= 2

    job = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert job["status"] == "SUCCEEDED", job
    result = job["result"]
    assert result["summary"]["evaluatedRules"] == 6
    assert result["summary"]["findings"] == 6
    assert result["summary"]["suppressed"] == 0
    assert result["skippedRules"] == []

    findings = client.get(f"/v1/findings?jobId={job_id}", headers=headers).json()
    assert len(findings) == 6
    by_type = {(item["objectKey"], item["findingType"]): item for item in findings}
    assert ("BID-2026-001", "投标保证金超限") in by_type
    assert ("BID-2026-002", "投标有效期不足") in by_type
    assert ("BID-2026-002", "资质有效期异常") in by_type
    assert ("CON-2026-001", "合同签订超期") in by_type
    assert ("INV-2026-001", "发票金额与合同不一致") in by_type
    assert ("AWD-2026-001", "中标人资质证书缺失") in by_type

    bond = by_type[("BID-2026-001", "投标保证金超限")]
    assert bond["ruleVersion"] == "1.0.0"
    assert len(bond["ruleChecksum"]) == 64
    assert bond["ruleSnapshot"]["ruleId"] == "AUDIT-BID-BOND-001"

    detail = client.get(f"/v1/findings/{bond['id']}", headers=headers).json()
    assert len(detail["traces"]) == 1
    assert detail["traces"][0]["decision"] == "SELECTED"

    trace = client.get(f"/v1/findings/{bond['id']}/trace", headers=headers).json()
    assert trace["selectedTraceId"] == detail["traces"][0]["id"]
    steps = trace["traces"][0]["steps"]
    assert steps[0]["action"] == "applicability"
    assert any(step["action"] == "numeric_compare" for step in steps)
    # 已上传样例制度文档 → 「工程采购管理办法#第五条」可解析到页码与 bbox
    resolved = [
        item
        for item in trace["traces"][0]["legalBasis"]
        if item.get("resolved") and item.get("page") is not None
    ]
    assert resolved, trace["traces"][0]["legalBasis"]
    assert resolved[0]["bbox"]

    # 跨租户：另一租户看不到该疑点与推理链
    other = _tenant(client, "tenant-screen-b")
    other_headers = {"X-Tenant-Id": other["id"]}
    assert client.get(f"/v1/findings?projectId={project['id']}", headers=other_headers).json() == []
    assert (
        client.get(f"/v1/findings/{bond['id']}", headers=other_headers).status_code == 404
    )
    assert (
        client.get(f"/v1/findings/{bond['id']}/trace", headers=other_headers).status_code
        == 404
    )


def test_priority_arbitration_and_version_freeze(client: TestClient, audit_pack_dir: Path):
    tenant = _tenant(client, "tenant-screen-priority")
    project = _project(client, tenant["id"], code="PRJ-SCREEN-002")
    headers = {"X-Tenant-Id": tenant["id"]}
    _import_facts(client, tenant["id"], project["id"])

    base = _rule(audit_pack_dir, "bid-bond.yaml")
    _create_rule(client, tenant["id"], base)

    tighter = copy.deepcopy(base)
    tighter["ruleId"] = "AUDIT-BID-BOND-CTRL-007"
    tighter["name"] = "投标保证金内控加严"
    tighter["priority"] = 200
    tighter["judgementLogic"]["parameters"]["multiplier"] = 0.015
    _create_rule(client, tenant["id"], tighter)

    job_id = _screen(client, tenant["id"], project["id"])
    _drain(client)

    job = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert job["status"] == "SUCCEEDED", job
    # BID-2026-001 两条规则同时命中并裁决；BID-2026-003 只被加严规则命中
    assert job["result"]["summary"]["findings"] == 2, job["result"]
    assert job["result"]["summary"]["suppressed"] == 1
    arbitration = next(
        item for item in job["result"]["arbitration"] if item["objectKey"] == "BID-2026-001"
    )
    assert arbitration["selected"]["ruleId"] == "AUDIT-BID-BOND-CTRL-007"
    assert arbitration["suppressed"][0]["ruleId"] == "AUDIT-BID-BOND-001"

    findings = client.get(f"/v1/findings?jobId={job_id}", headers=headers).json()
    assert len(findings) == 2
    finding = next(item for item in findings if item["objectKey"] == "BID-2026-001")
    assert finding["ruleId"] == "AUDIT-BID-BOND-CTRL-007"
    old_checksum = finding["ruleChecksum"]

    trace = client.get(f"/v1/findings/{finding['id']}/trace", headers=headers).json()
    assert len(trace["traces"]) == 2
    decisions = {item["decision"] for item in trace["traces"]}
    assert decisions == {"SELECTED", "SUPPRESSED"}
    suppressed = next(item for item in trace["traces"] if item["decision"] == "SUPPRESSED")
    assert suppressed["suppressedByTraceId"] == trace["selectedTraceId"]
    assert suppressed["steps"][-1]["action"] == "priority_arbitration"

    # 新建 BOND 版本后，历史 Finding 仍冻结在 1.0.0
    newer = copy.deepcopy(base)
    newer["version"] = "1.1.0"
    newer["judgementLogic"]["parameters"]["multiplier"] = 0.01
    _create_rule(client, tenant["id"], newer)

    frozen = client.get(f"/v1/findings/{finding['id']}", headers=headers).json()
    assert frozen["ruleVersion"] == "1.0.0"
    assert frozen["ruleChecksum"] == old_checksum
    assert frozen["ruleSnapshot"]["version"] == "1.0.0"
    old_trace = client.get(f"/v1/findings/{finding['id']}/trace", headers=headers).json()
    assert old_trace["traces"][0]["ruleVersion"] == "1.0.0"

    definition = client.get("/v1/rules/AUDIT-BID-BOND-001", headers=headers).json()
    assert definition["latestVersion"] == "1.1.0"
    assert len(definition["versions"]) == 2

    # 新一次筛查按最新版本执行（1% 阈值使 BID-2026-002 也命中，共 3 条疑点）
    job2 = _screen(client, tenant["id"], project["id"])
    _drain(client)
    result2 = client.get(f"/v1/jobs/{job2}", headers=headers).json()["result"]
    assert result2["summary"]["findings"] == 3
    used_versions = {
        item["version"]
        for item in result2["ruleVersions"]
        if item["ruleId"] == "AUDIT-BID-BOND-001"
    }
    assert used_versions == {"1.1.0"}


def test_disabled_expired_draft_and_condition_mismatch_are_skipped(
    client: TestClient, audit_pack_dir: Path
):
    tenant = _tenant(client, "tenant-screen-skip")
    project = _project(client, tenant["id"], code="PRJ-SCREEN-003")
    headers = {"X-Tenant-Id": tenant["id"]}
    _import_facts(client, tenant["id"], project["id"])

    expired = _rule(audit_pack_dir, "bid-validity.yaml")
    expired["ruleId"] = "AUDIT-BID-VALIDITY-EXPIRED"
    expired["effectiveFrom"] = "2025-01-01T00:00:00+08:00"
    expired["effectiveTo"] = "2025-12-31T00:00:00+08:00"
    _create_rule(client, tenant["id"], expired)

    disabled = _rule(audit_pack_dir, "bid-validity.yaml")
    disabled["ruleId"] = "AUDIT-BID-VALIDITY-DISABLED"
    disabled["status"] = "disabled"
    _create_rule(client, tenant["id"], disabled)

    draft = _rule(audit_pack_dir, "bid-validity.yaml")
    draft["ruleId"] = "AUDIT-BID-VALIDITY-DRAFT"
    draft["status"] = "draft"
    _create_rule(client, tenant["id"], draft)

    mismatch = _rule(audit_pack_dir, "bid-validity.yaml")
    mismatch["ruleId"] = "AUDIT-BID-VALIDITY-STAGE"
    mismatch["applicableCondition"]["stages"] = ["验收"]
    _create_rule(client, tenant["id"], mismatch)

    job_id = _screen(client, tenant["id"], project["id"])
    _drain(client)
    job = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert job["status"] == "SUCCEEDED", job
    result = job["result"]
    assert result["summary"]["findings"] == 0
    assert result["summary"]["evaluatedRules"] == 1  # 仅阶段不匹配那条进入执行，但无对象命中
    reasons = {item["reason"] for item in result["skippedRules"]}
    assert {"RULE_EXPIRED", "RULE_DISABLED", "RULE_DRAFT"}.issubset(reasons)
    assert client.get(f"/v1/findings?jobId={job_id}", headers=headers).json() == []
