"""双引擎筛查 API 集成测试：融合、引用校验、故障隔离与跨租户。"""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import yaml
from fastapi.testclient import TestClient

from compliance_core.config import REPO_ROOT
from worker.main import process_one

RULE_FILES = [
    "bid-bond.yaml",
    "bid-validity.yaml",
    "bid-qualification.yaml",
    "contract-sign-deadline.yaml",
    "invoice-amount-consistency.yaml",
    "bidder-qualification-existence.yaml",
]


def _tenant(client: TestClient, slug: str) -> dict:
    response = client.post("/v1/tenants", json={"name": f"{slug} 租户", "slug": slug})
    assert response.status_code == 201, response.text
    return response.json()


def _project(client: TestClient, tenant_id: str, code: str = "PRJ-DUAL-001") -> dict:
    response = client.post(
        "/v1/projects",
        json={"name": "双引擎筛查项目", "code": code},
        headers={"X-Tenant-Id": tenant_id},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _drain(client: TestClient, limit: int = 8) -> int:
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


def _setup(client: TestClient, pack_dir: Path, sample_pdf: Path, slug: str):
    tenant = _tenant(client, slug)
    project = _project(client, tenant["id"], code=f"PRJ-{uuid4().hex[:6]}")
    headers = {"X-Tenant-Id": tenant["id"]}
    _upload_pdf(client, tenant["id"], project["id"], sample_pdf)
    _drain(client)
    for name in RULE_FILES:
        data = yaml.safe_load((pack_dir / "rule-templates" / name).read_text(encoding="utf-8"))
        data = __import__("json").loads(
            __import__("json").dumps(data, ensure_ascii=False, default=str)
        )
        response = client.post(
            "/v1/rules/versions", json=data, headers=headers
        )
        assert response.status_code == 201, response.text
    facts = __import__("json").loads(
        (REPO_ROOT / "samples" / "project-facts.sample.json").read_text(encoding="utf-8")
    )["facts"]
    imported = client.post(
        f"/v1/projects/{project['id']}/facts",
        json={"facts": facts},
        headers=headers,
    )
    assert imported.status_code == 201, imported.text
    return tenant, project, headers


def _start_dual(
    client: TestClient, tenant_id: str, project_id: str, provider: str = "heuristic"
) -> str:
    response = client.post(
        f"/v1/projects/{project_id}/screenings/dual",
        json={"provider": provider},
        headers={"X-Tenant-Id": tenant_id},
    )
    assert response.status_code == 202, response.text
    return response.json()["jobId"]


def test_dual_screening_fuses_and_reports_citations(
    client: TestClient, audit_pack_dir: Path, sample_pdf: Path
):
    tenant, project, headers = _setup(
        client, audit_pack_dir, sample_pdf, f"dual-a-{uuid4().hex[:6]}"
    )
    job_id = _start_dual(client, tenant["id"], project["id"])
    _drain(client)

    job = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert job["status"] == "SUCCEEDED", job
    result = job["result"]
    assert result["status"] == "COMPLETED"
    assert result["engines"]["rule"]["status"] == "SUCCEEDED"
    assert result["engines"]["model"]["status"] == "SUCCEEDED"
    assert result["provider"]["name"] == "heuristic"
    assert result["provider"]["isModel"] is False
    assert result["stats"]["ruleFindings"] == 6
    assert result["stats"]["modelFindings"] >= 6

    run_id = result["screeningRunId"]
    run = client.get(f"/v1/screening-runs/{run_id}", headers=headers)
    assert run.status_code == 200, run.text
    run_body = run.json()
    assert run_body["status"] == "COMPLETED"
    assert len(run_body["modelFindings"]) == result["stats"]["modelFindings"]
    assert len(run_body["fusedFindings"]) == result["stats"]["fusedFindings"]
    assert all(item["isModel"] is False for item in run_body["modelFindings"])

    fused = client.get(
        f"/v1/projects/{project['id']}/fused-findings?runId={run_id}", headers=headers
    )
    assert fused.status_code == 200, fused.text
    fused_items = fused.json()
    statuses = {item["status"] for item in fused_items}
    assert "ALIGNED" in statuses
    assert "CONFLICT" in statuses
    assert "MODEL_ONLY" in statuses
    assert any(item["incomplete"] for item in fused_items)
    assert any(item["requiresReview"] for item in fused_items)

    aligned = next(item for item in fused_items if item["status"] == "ALIGNED")
    detail = client.get(f"/v1/fused-findings/{aligned['id']}", headers=headers)
    assert detail.status_code == 200, detail.text
    detail_body = detail.json()
    assert detail_body["modelFindings"]
    assert detail_body["citationChecks"]
    assert detail_body["engineStatus"]["rule"]["status"] == "SUCCEEDED"

    report = client.get(
        f"/v1/screening-runs/{run_id}/citation-report", headers=headers
    )
    assert report.status_code == 200, report.text
    report_body = report.json()
    assert report_body["total"] > 0
    assert report_body["status"] in {"ACCEPTED", "PARTIAL", "REJECTED"}
    # 招标投标法不在条款库中，规则引用应被拒绝
    assert report_body["rejected"] >= 1
    assert report_body["byCode"]

    fused_report = client.get(
        f"/v1/fused-findings/{aligned['id']}/citation-report", headers=headers
    )
    assert fused_report.status_code == 200
    assert fused_report.json()["scope"] == "FUSED_FINDING"

    other = _tenant(client, f"dual-other-{uuid4().hex[:6]}")
    other_headers = {"X-Tenant-Id": other["id"]}
    assert client.get(
        f"/v1/screening-runs/{run_id}", headers=other_headers
    ).status_code == 404
    assert client.get(
        f"/v1/fused-findings/{aligned['id']}", headers=other_headers
    ).status_code == 404
    assert client.get(
        f"/v1/projects/{project['id']}/fused-findings", headers=other_headers
    ).status_code == 404


def test_model_failure_is_isolated_and_marked_incomplete(
    client: TestClient, audit_pack_dir: Path, sample_pdf: Path
):
    tenant, project, headers = _setup(
        client, audit_pack_dir, sample_pdf, f"dual-null-{uuid4().hex[:6]}"
    )
    job_id = _start_dual(client, tenant["id"], project["id"], provider="null")
    _drain(client)

    job = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert job["status"] == "SUCCEEDED", job
    result = job["result"]
    assert result["status"] == "DEGRADED"
    assert result["engines"]["rule"]["status"] == "SUCCEEDED"
    assert result["engines"]["model"]["status"] == "FAILED"
    assert result["stats"]["ruleFindings"] == 6
    assert result["stats"]["modelFindings"] == 0
    assert result["warnings"]
    assert all(item["status"] == "RULE_ONLY" for item in result["fusedFindings"])
    assert all(item["incomplete"] for item in result["fusedFindings"])


def test_rule_failure_is_isolated_and_model_results_return(
    client: TestClient, audit_pack_dir: Path, sample_pdf: Path, monkeypatch
):
    tenant, project, headers = _setup(
        client, audit_pack_dir, sample_pdf, f"dual-rulefail-{uuid4().hex[:6]}"
    )

    def _boom(*args, **kwargs):
        raise RuntimeError("rule engine simulated failure")

    monkeypatch.setattr("compliance_screening.runner._run_rule_engine", _boom)
    job_id = _start_dual(client, tenant["id"], project["id"], provider="heuristic")
    _drain(client)

    job = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert job["status"] == "SUCCEEDED", job
    result = job["result"]
    assert result["status"] == "DEGRADED"
    assert result["engines"]["rule"]["status"] == "FAILED"
    assert result["engines"]["model"]["status"] == "SUCCEEDED"
    assert result["stats"]["ruleFindings"] == 0
    assert result["stats"]["modelFindings"] >= 1
    assert all(item["status"] == "MODEL_ONLY" for item in result["fusedFindings"])
    assert all(item["incomplete"] for item in result["fusedFindings"])


def test_both_engines_failing_marks_job_failed(
    client: TestClient, audit_pack_dir: Path, sample_pdf: Path, monkeypatch
):
    tenant, project, headers = _setup(
        client, audit_pack_dir, sample_pdf, f"dual-bothfail-{uuid4().hex[:6]}"
    )

    def _boom(*args, **kwargs):
        raise RuntimeError("rule engine simulated failure")

    monkeypatch.setattr("compliance_screening.runner._run_rule_engine", _boom)
    job_id = _start_dual(client, tenant["id"], project["id"], provider="null")
    _drain(client)

    job = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert job["status"] == "FAILED"
    assert "双引擎均失败" in (job["errorMessage"] or "")

    runs = client.get(
        f"/v1/screening-runs?projectId={project['id']}&status=FAILED", headers=headers
    )
    assert runs.status_code == 200
    assert len(runs.json()) == 1
    assert runs.json()[0]["engines"]["rule"]["status"] == "FAILED"
    assert runs.json()[0]["engines"]["model"]["status"] == "FAILED"


class _FixtureProvider:
    name = "fixture"
    provider_name = "测试 fixture provider"
    is_model = True
    available = True
    note = "仅测试使用"

    def screen(self, request):
        from compliance_screening.providers import ModelFindingDraft

        clause = next(
            (item for item in request.clauses if "保证金" in item.get("content", "")),
            request.clauses[0] if request.clauses else None,
        )
        assert clause is not None
        return [
            ModelFindingDraft(
                object_type="Bid",
                object_key="FIX-1",
                stage="投标",
                finding_type="虚构条款引用",
                risk_level="high",
                description="引用一个不存在的条款",
                confidence=0.9,
                evidence=[{"type": "clause", "clauseId": str(uuid4()), "quote": "任意"}],
            ),
            ModelFindingDraft(
                object_type="Bid",
                object_key="FIX-2",
                stage="投标",
                finding_type="引文不一致",
                risk_level="medium",
                description="引文无法匹配正文",
                confidence=0.8,
                evidence=[
                    {
                        "type": "clause",
                        "clauseId": clause["clauseId"],
                        "clauseNo": clause["clauseNo"],
                        "versionNo": clause["versionNo"],
                        "page": clause["page"],
                        "bbox": clause["bbox"],
                        "paragraphIndex": clause["paragraphIndex"],
                        "quote": "这条引文在正文中不存在",
                    }
                ],
            ),
            ModelFindingDraft(
                object_type="Bid",
                object_key="FIX-3",
                stage="投标",
                finding_type="坐标越界",
                risk_level="medium",
                description="bbox 超出页面范围",
                confidence=0.8,
                evidence=[
                    {
                        "type": "clause",
                        "clauseId": clause["clauseId"],
                        "clauseNo": clause["clauseNo"],
                        "versionNo": clause["versionNo"],
                        "page": clause["page"] or 1,
                        "bbox": [0.0, 0.0, 99999.0, 99999.0],
                        "quote": (clause.get("content") or "")[:40],
                    }
                ],
            ),
        ]


def test_fixture_provider_bad_evidence_is_rejected(
    client: TestClient, audit_pack_dir: Path, sample_pdf: Path, monkeypatch
):
    from compliance_screening.providers import PROVIDER_FACTORIES

    monkeypatch.setitem(PROVIDER_FACTORIES, "fixture", _FixtureProvider)
    tenant, project, headers = _setup(
        client, audit_pack_dir, sample_pdf, f"dual-fixture-{uuid4().hex[:6]}"
    )
    job_id = _start_dual(client, tenant["id"], project["id"], provider="fixture")
    _drain(client)

    job = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert job["status"] == "SUCCEEDED", job
    result = job["result"]
    assert result["engines"]["model"]["status"] == "SUCCEEDED"
    assert result["stats"]["modelFindings"] == 3

    run_id = result["screeningRunId"]
    run = client.get(f"/v1/screening-runs/{run_id}", headers=headers).json()
    assert {item["citationStatus"] for item in run["modelFindings"]} == {"REJECTED"}
    model_detail = run["modelFindings"][0]
    codes = set(model_detail["citationSummary"]["byCode"])
    assert "CLAUSE_NOT_FOUND" in codes

    report = client.get(
        f"/v1/screening-runs/{run_id}/citation-report", headers=headers
    ).json()
    assert report["status"] in {"PARTIAL", "REJECTED"}
    assert report["rejected"] >= 3
    assert {
        "CLAUSE_NOT_FOUND",
        "QUOTE_MISMATCH",
        "BBOX_OUT_OF_PAGE",
    }.issubset(set(report["byCode"]))

    fused = client.get(
        f"/v1/projects/{project['id']}/fused-findings?runId={run_id}", headers=headers
    ).json()
    model_fused = [item for item in fused if item["modelFindingIds"]]
    assert model_fused
    assert all(item["requiresReview"] for item in model_fused)
    assert all(item["citationStatus"] == "REJECTED" for item in model_fused)
