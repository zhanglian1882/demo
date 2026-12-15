"""规则管理 API：创建版本、校验、列表/详情、启停与跨租户隔离。"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import yaml
from fastapi.testclient import TestClient


def _jsonable(data):
    return json.loads(json.dumps(data, ensure_ascii=False, default=str))


def _tenant(client: TestClient, slug: str) -> dict:
    response = client.post("/v1/tenants", json={"name": f"{slug} 租户", "slug": slug})
    assert response.status_code == 201, response.text
    return response.json()


def _rule(pack_dir: Path, name: str = "bid-bond.yaml", **overrides) -> dict:
    data = yaml.safe_load((pack_dir / "rule-templates" / name).read_text(encoding="utf-8"))
    data.update(overrides)
    return _jsonable(data)


def _create_rule(client: TestClient, tenant_id: str, data: dict):
    return client.post(
        "/v1/rules/versions",
        json=data,
        headers={"X-Tenant-Id": tenant_id},
    )


def test_create_validate_list_detail_and_status(client: TestClient, audit_pack_dir: Path):
    tenant = _tenant(client, "tenant-rule-a")
    headers = {"X-Tenant-Id": tenant["id"]}
    data = _rule(audit_pack_dir)

    created = _create_rule(client, tenant["id"], data)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["ruleId"] == "AUDIT-BID-BOND-001"
    assert body["latestVersion"] == "1.0.0"
    assert len(body["versions"]) == 1
    version = body["versions"][0]
    assert version["status"] == "active"
    assert len(version["checksum"]) == 64
    assert version["validation"]["valid"] is True

    duplicate = _create_rule(client, tenant["id"], data)
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "RULE_VERSION_EXISTS"

    listed = client.get("/v1/rules", headers=headers)
    assert listed.status_code == 200
    items = listed.json()
    assert len(items) == 1
    assert items[0]["findingType"] == "投标保证金超限"
    assert items[0]["priority"] == 100
    assert items[0]["versionCount"] == 1

    detail = client.get("/v1/rules/AUDIT-BID-BOND-001", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["versions"][0]["ruleId"] == "AUDIT-BID-BOND-001"

    validated = client.post(
        "/v1/rules/AUDIT-BID-BOND-001/validate",
        json={},
        headers=headers,
    )
    assert validated.status_code == 200, validated.text
    report = validated.json()
    assert report["valid"] is True, report
    assert report["dryRun"]["hitCount"] == 1
    assert "project-facts.sample.json" in report["dryRun"]["source"]

    disabled = client.post(
        "/v1/rules/AUDIT-BID-BOND-001/versions/1.0.0/status",
        json={"status": "disabled"},
        headers=headers,
    )
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["status"] == "disabled"
    assert disabled.json()["versions"][0]["status"] == "disabled"


def test_invalid_rule_is_rejected_and_not_persisted(client: TestClient, audit_pack_dir: Path):
    tenant = _tenant(client, "tenant-rule-invalid")
    headers = {"X-Tenant-Id": tenant["id"]}
    data = _rule(audit_pack_dir)
    data["judgementLogic"]["operator"] = "run_shell"
    data["judgementLogic"]["parameters"] = {"command": "rm -rf /"}

    response = _create_rule(client, tenant["id"], data)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "RULE_INVALID"
    assert error["details"]["errors"]

    listed = client.get("/v1/rules", headers=headers)
    assert listed.json() == []


def test_validate_body_rule_and_field_whitelist(client: TestClient, audit_pack_dir: Path):
    tenant = _tenant(client, "tenant-rule-validate")
    headers = {"X-Tenant-Id": tenant["id"]}
    data = _rule(audit_pack_dir)
    data["ruleId"] = "AUDIT-BID-BOND-VALIDATE"
    data["judgementLogic"]["parameters"]["left"] = "bid.secretAmount"

    response = client.post(
        "/v1/rules/AUDIT-BID-BOND-VALIDATE/validate",
        json={"rule": data},
        headers=headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["valid"] is False
    assert any(item["code"] == "INVALID_FIELD" for item in body["errors"])


def test_conflict_precheck_via_api(client: TestClient, audit_pack_dir: Path):
    tenant = _tenant(client, "tenant-rule-conflict")
    headers = {"X-Tenant-Id": tenant["id"]}
    base = _rule(audit_pack_dir)
    assert _create_rule(client, tenant["id"], base).status_code == 201

    tighter = copy.deepcopy(base)
    tighter["ruleId"] = "AUDIT-BID-BOND-CTRL-999"
    tighter["version"] = "1.0.0"
    tighter["priority"] = 60
    tighter["judgementLogic"]["parameters"]["multiplier"] = 0.015

    response = client.post(
        "/v1/rules/AUDIT-BID-BOND-CTRL-999/validate",
        json={"rule": tighter},
        headers=headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["valid"] is True
    assert body["conflicts"]
    assert body["conflicts"][0]["existingRuleId"] == "AUDIT-BID-BOND-001"


def test_cross_tenant_rule_isolation(client: TestClient, audit_pack_dir: Path):
    tenant_a = _tenant(client, "tenant-rule-iso-a")
    tenant_b = _tenant(client, "tenant-rule-iso-b")
    data = _rule(audit_pack_dir)
    created = _create_rule(client, tenant_a["id"], data)
    assert created.status_code == 201
    version_id = created.json()["versions"][0]["id"]

    assert client.get("/v1/rules", headers={"X-Tenant-Id": tenant_b["id"]}).json() == []
    not_found = client.get(
        "/v1/rules/AUDIT-BID-BOND-001", headers={"X-Tenant-Id": tenant_b["id"]}
    )
    assert not_found.status_code == 404

    validate_other = client.post(
        "/v1/rules/AUDIT-BID-BOND-001/validate",
        json={"versionId": version_id},
        headers={"X-Tenant-Id": tenant_b["id"]},
    )
    assert validate_other.status_code == 404

    # 同一 ruleId 在另一个租户可以独立创建
    own = _create_rule(client, tenant_b["id"], data)
    assert own.status_code == 201
