"""第七阶段 API 集成测试：复核工作台、报告审批与三格式导出、统计、跨租户。"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from uuid import uuid4

import fitz
import yaml
from docx import Document
from fastapi.testclient import TestClient
from openpyxl import load_workbook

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


def _drain(client: TestClient, limit: int = 10) -> int:
    processed = 0
    while processed < limit and process_one(
        client.app.state.session_factory,
        client.app.state.graph,
        client.app.state.object_store,
    ):
        processed += 1
    return processed


def _setup(client: TestClient, pack_dir: Path, sample_pdf: Path, slug: str):
    tenant = _tenant(client, slug)
    headers = {"X-Tenant-Id": tenant["id"], "X-Actor-Id": "api-test-user"}
    project = client.post(
        "/v1/projects",
        json={"name": "第七阶段复核与报告项目", "code": f"PRJ-S7-{uuid4().hex[:6]}"},
        headers=headers,
    ).json()
    upload = client.post(
        f"/v1/projects/{project['id']}/documents",
        files={"file": (sample_pdf.name, sample_pdf.read_bytes(), "application/pdf")},
        data={"docType": "REGULATION", "title": "工程采购管理办法（样例）"},
        headers=headers,
    )
    assert upload.status_code == 202, upload.text
    _drain(client)
    for name in RULE_FILES:
        data = yaml.safe_load((pack_dir / "rule-templates" / name).read_text(encoding="utf-8"))
        data = json.loads(json.dumps(data, ensure_ascii=False, default=str))
        response = client.post("/v1/rules/versions", json=data, headers=headers)
        assert response.status_code == 201, response.text
    facts = json.loads(
        (REPO_ROOT / "samples" / "project-facts.sample.json").read_text(encoding="utf-8")
    )["facts"]
    imported = client.post(
        f"/v1/projects/{project['id']}/facts",
        json={"facts": facts},
        headers=headers,
    )
    assert imported.status_code == 201, imported.text
    started = client.post(
        f"/v1/projects/{project['id']}/screenings/dual",
        json={"provider": "heuristic"},
        headers=headers,
    )
    assert started.status_code == 202, started.text
    job_id = started.json()["jobId"]
    _drain(client)
    job = client.get(f"/v1/jobs/{job_id}", headers=headers).json()
    assert job["status"] == "SUCCEEDED", job
    run_id = job["result"]["screeningRunId"]
    return tenant, project, headers, run_id


def test_review_report_export_end_to_end(
    client: TestClient, audit_pack_dir: Path, sample_pdf: Path
):
    tenant, project, headers, run_id = _setup(
        client, audit_pack_dir, sample_pdf, f"s7-{uuid4().hex[:6]}"
    )
    base = f"/v1/projects/{project['id']}"

    templates = client.get("/v1/report-templates", headers=headers)
    assert templates.status_code == 200, templates.text
    template_ids = {item["templateId"] for item in templates.json()}
    assert template_ids == {
        "audit.finding-list",
        "audit.working-paper",
        "audit.risk-list",
    }

    items = client.get(f"{base}/review/items", headers=headers)
    assert items.status_code == 200, items.text
    rows = items.json()
    assert len(rows) >= 6
    assert all(item["reviewDecision"] in {"PENDING", "NOT_REQUIRED"} for item in rows)
    assert {item["riskLevel"] for item in rows} >= {"high", "medium"}

    all_pending = [row for row in rows if row["reviewDecision"] == "PENDING"]
    assert all_pending, rows
    pending = [row for row in all_pending if row["ruleFindingIds"]]
    assert pending, rows
    filtered = client.get(
        f"{base}/review/items?riskLevel=high&reviewStatus=PENDING", headers=headers
    )
    assert filtered.status_code == 200
    assert all(
        item["riskLevel"] == "high" and item["reviewDecision"] == "PENDING"
        for item in filtered.json()
    )
    keyword = client.get(f"{base}/review/items?keyword=保证金", headers=headers)
    assert keyword.status_code == 200
    assert keyword.json()

    target = pending[0]
    detail = client.get(f"/v1/review/items/{target['id']}", headers=headers)
    assert detail.status_code == 200, detail.text
    detail_body = detail.json()
    assert detail_body["item"]["id"] == target["id"]
    assert detail_body["clauses"]
    resolved = [item for item in detail_body["clauses"] if item["resolved"]]
    assert resolved
    assert any(item["content"] for item in resolved)
    assert any(item["page"] or item["paragraphIndex"] for item in resolved)
    assert detail_body["ruleFindings"]
    assert detail_body["ruleBasis"]
    assert detail_body["traces"]
    assert detail_body["citationChecks"]

    # ---- 报告生成：三个模板都能产出草稿（此时仍有待复核疑点）----
    reports = {}
    for template_id in [
        "audit.finding-list",
        "audit.working-paper",
        "audit.risk-list",
    ]:
        response = client.post(
            f"{base}/reports",
            json={"templateId": template_id, "screeningRunId": run_id},
            headers=headers,
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["status"] == "DRAFT"
        assert body["versions"][0]["versionNo"] == 1
        assert body["currentVersion"]["findingsSnapshot"]
        reports[template_id] = body

    report = reports["audit.finding-list"]
    report_url = f"/v1/reports/{report['id']}"

    # 未审批禁止导出
    blocked = client.post(
        f"{report_url}/export", json={"format": "docx"}, headers=headers
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "REPORT_NOT_APPROVED"

    submitted = client.post(f"{report_url}/submit-review", json={}, headers=headers)
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "PENDING_REVIEW"
    reviewed = client.post(
        f"{report_url}/review",
        json={"decision": "APPROVE", "opinion": "复核通过"},
        headers=headers,
    )
    assert reviewed.status_code == 200
    approved = client.post(
        f"{report_url}/approve",
        json={"decision": "APPROVE", "opinion": "审批通过"},
        headers=headers,
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "APPROVED"
    assert approved.json()["approvals"]

    # 已审批但快照生成于复核前：仍禁止导出，必须重新生成版本
    stale = client.post(f"{report_url}/export", json={"format": "docx"}, headers=headers)
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "REPORT_FINDINGS_NOT_REVIEWED"

    # ---- 复核：确认 / 误报 / 批量 ----
    confirmed = client.post(
        f"/v1/review/items/{target['id']}/actions",
        json={"action": "CONFIRM", "opinion": "核对合同与凭证，疑点成立"},
        headers=headers,
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["item"]["reviewDecision"] == "CONFIRMED"
    assert confirmed.json()["record"]["actorId"] == "api-test-user"

    false_positive_target = next(row for row in rows if row["id"] != target["id"])
    false_positive = client.post(
        f"/v1/review/items/{false_positive_target['id']}/actions",
        json={"action": "FALSE_POSITIVE", "opinion": "金额口径理解错误，属于误报"},
        headers=headers,
    )
    assert false_positive.status_code == 200, false_positive.text
    assert false_positive.json()["item"]["reviewDecision"] == "FALSE_POSITIVE"

    batch_ids = [
        row["id"]
        for row in rows
        if row["id"] not in {target["id"], false_positive_target["id"]}
    ][:2]
    batch = client.post(
        f"{base}/review/batch",
        json={"targetIds": batch_ids, "action": "CONFIRM", "opinion": "批量确认：证据齐全"},
        headers=headers,
    )
    assert batch.status_code == 200, batch.text
    assert batch.json()["succeededCount"] == len(batch_ids)
    history = client.get(f"{base}/review/history", headers=headers)
    assert history.status_code == 200
    assert len(history.json()) == len(batch_ids) + 2

    regenerated = client.post(f"{report_url}/versions", headers=headers)
    assert regenerated.status_code == 200, regenerated.text
    assert regenerated.json()["versionNo"] == 2
    assert regenerated.json()["status"] == "DRAFT"

    compare = client.get(f"{report_url}/compare", headers=headers)
    assert compare.status_code == 200, compare.text
    diff = compare.json()
    assert diff["summary"]["changed"] >= 1
    assert diff["contentChanged"] is True
    assert {
        item["changes"]["reviewDecision"]["to"] for item in diff["conclusionChanges"]
    } >= {"CONFIRMED", "FALSE_POSITIVE"}

    for decision_path, payload, expected in [
        ("submit-review", {}, "PENDING_REVIEW"),
        ("review", {"decision": "APPROVE", "opinion": "复核通过"}, "REVIEWED"),
        ("approve", {"decision": "APPROVE", "opinion": "审批通过"}, "APPROVED"),
    ]:
        response = client.post(f"{report_url}/{decision_path}", json=payload, headers=headers)
        assert response.status_code == 200, response.text
        assert response.json()["status"] == expected

    exports = []
    for fmt in ["docx", "xlsx", "pdf"]:
        exported = client.post(
            f"{report_url}/export", json={"format": fmt}, headers=headers
        )
        assert exported.status_code == 201, exported.text
        body = exported.json()
        assert body["status"] == "SUCCEEDED"
        assert body["sha256"] and len(body["sha256"]) == 64
        assert body["watermark"]
        assert body["isOfficial"] is True
        assert body["downloadUrl"]
        assert body["metadataJson"]["reportStatus"] == "APPROVED"
        if fmt == "pdf":
            assert body["fontMode"]
            assert "STSong" in body["fontMode"] or body["fontMode"].startswith("ttf:")
        exports.append(body)

    for body in exports:
        download = client.get(body["downloadUrl"], headers=headers)
        assert download.status_code == 200, download.text
        assert hashlib.sha256(download.content).hexdigest() == body["sha256"]
        if body["format"] == "docx":
            document = Document(io.BytesIO(download.content))
            header_text = "".join(
                paragraph.text for paragraph in document.sections[0].header.paragraphs
            )
            assert "内部资料" in header_text
        elif body["format"] == "xlsx":
            workbook = load_workbook(io.BytesIO(download.content))
            sheet = workbook.active
            assert "内部资料" in (sheet.oddHeader.center.text or "")
        else:
            pdf = fitz.open(stream=download.content, filetype="pdf")
            text = "".join(page.get_text() for page in pdf)
            assert "疑点" in text

    export_rows = client.get(
        f"/v1/report-exports?projectId={project['id']}", headers=headers
    )
    assert export_rows.status_code == 200
    assert len(export_rows.json()) == 3

    ledger = client.get(f"{base}/reports", headers=headers)
    assert ledger.status_code == 200
    assert len(ledger.json()) == 3

    stats = client.get(f"{base}/operations/stats?runId={run_id}", headers=headers)
    assert stats.status_code == 200, stats.text
    stats_body = stats.json()
    assert stats_body["totals"]["findings"] >= 6
    assert stats_body["totals"]["ruleHits"] == 6
    assert stats_body["definitions"]["falsePositiveRate"]
    assert stats_body["totals"]["falsePositives"] >= 1
    assert (
        stats_body["totals"]["reviewed"] + stats_body["totals"]["notRequired"]
        == stats_body["totals"]["findings"]
    )
    assert stats_body["totals"]["reviewed"] >= 4
    assert stats_body["distribution"]["byStage"]
    assert stats_body["distribution"]["byType"]
    assert stats_body["distribution"]["byRisk"]
    assert stats_body["highFrequencyEntities"]
    assert stats_body["engineConsistency"]["runs"][0]["runId"] == run_id
    assert stats_body["ruleFeedback"]

    summary = client.get(f"{base}/review/summary?runId={run_id}", headers=headers)
    assert summary.status_code == 200
    assert summary.json()["reviewed"] >= 4
    assert summary.json()["ruleHits"] == 6

    # ---- 跨租户 ----
    other = _tenant(client, f"s7-other-{uuid4().hex[:6]}")
    other_headers = {"X-Tenant-Id": other["id"]}
    assert client.get(f"/v1/review/items/{target['id']}", headers=other_headers).status_code == 404
    assert client.get(report_url, headers=other_headers).status_code == 404
    assert client.get(f"{base}/reports", headers=other_headers).status_code == 404
    assert (
        client.get(f"{base}/operations/stats", headers=other_headers).status_code == 404
    )
    assert (
        client.get(exports[0]["downloadUrl"], headers=other_headers).status_code == 404
    )
