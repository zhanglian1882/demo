"""第七阶段单元测试：复核状态流转、报告快照/版本对比、导出、统计口径。"""

from __future__ import annotations

from pathlib import Path

import pytest

from compliance_core.config import REPO_ROOT
from compliance_core.models import (
    Finding,
    FusedFinding,
    Project,
    ScreeningRun,
    Tenant,
)
from compliance_core.repositories import (
    FindingRepository,
    FusedFindingRepository,
    ScreeningRunRepository,
)
from compliance_operations.exporters import (
    PdfFontUnavailable,
    export_document,
    register_pdf_font,
)
from compliance_operations.reports import (
    ReportError,
    compare_versions,
    ensure_exportable,
    generate_report,
    regenerate_report,
    transition_report,
)
from compliance_operations.review import (
    ReviewError,
    apply_action,
    batch_action,
    decision_of,
    detail,
    list_items,
)
from compliance_operations.stats import project_stats
from compliance_operations.templates import (
    ReportTemplateError,
    get_template,
    load_report_templates,
    parse_template,
)

PACK_ROOT = REPO_ROOT / "domain-packs"


def _tenant(session, slug: str = "stage7") -> Tenant:
    tenant = Tenant(name=f"{slug} 租户", slug=slug)
    session.add(tenant)
    session.flush()
    return tenant


def _project(session, tenant_id: str, name: str = "第七阶段项目") -> Project:
    project = Project(tenant_id=tenant_id, name=name, code="PRJ-S7-001")
    session.add(project)
    session.flush()
    return project


def _run(session, tenant_id: str, project_id: str, *, status: str = "COMPLETED") -> ScreeningRun:
    row = ScreeningRun(
        tenant_id=tenant_id,
        project_id=project_id,
        status=status,
        provider="heuristic",
        provider_name="本地启发式",
        is_model=False,
        engines={"rule": {"status": "SUCCEEDED"}, "model": {"status": "SUCCEEDED"}},
        stats={"ruleFindings": 1, "modelFindings": 1, "fusedFindings": 1},
        fusion_summary={"aligned": 1, "conflicts": 0, "requiresReview": 0},
    )
    session.add(row)
    session.flush()
    return row


def _fused(
    session,
    tenant_id: str,
    project_id: str,
    run_id: str,
    *,
    key: str = "BID-001",
    finding_type: str = "投标保证金超限",
    risk: str = "high",
    status: str = "ALIGNED",
    requires_review: bool = True,
    decision: str = "PENDING",
    stage: str = "投标",
    rule_finding_ids: list[str] | None = None,
) -> FusedFinding:
    row = FusedFinding(
        tenant_id=tenant_id,
        project_id=project_id,
        screening_run_id=run_id,
        stage=stage,
        object_type="Bid",
        object_key=key,
        finding_type=finding_type,
        risk_level=risk,
        description=f"{key} 存在 {finding_type}",
        confidence=0.9,
        status=status,
        incomplete=False,
        requires_review=requires_review,
        review_status="PENDING" if requires_review else "NOT_REQUIRED",
        review_decision=decision,
        conflict_level="NONE",
        engine_status={"rule": {"status": "SUCCEEDED"}},
        citation_status="PARTIAL",
        citation_summary={"status": "PARTIAL", "total": 2, "accepted": 1, "rejected": 1},
        rule_finding_ids=rule_finding_ids or [],
        model_finding_ids=[],
        evidence=[],
        conflict={},
    )
    session.add(row)
    session.flush()
    return row


def _finding(
    session,
    tenant_id: str,
    project_id: str,
    *,
    rule_id: str = "AUDIT-BID-BOND-001",
    rule_version: str = "1.0.0",
    finding_type: str = "投标保证金超限",
    risk: str = "high",
) -> Finding:
    row = Finding(
        tenant_id=tenant_id,
        project_id=project_id,
        screening_job_id=None,
        object_type="Bid",
        object_key="BID-001",
        finding_type=finding_type,
        risk_level=risk,
        description="样例疑点",
        rule_definition_id="definition-1",
        rule_version_id="version-1",
        rule_id=rule_id,
        rule_version=rule_version,
        rule_checksum="checksum-1",
        priority=100,
        status="OPEN",
        rule_snapshot={
            "ruleId": rule_id,
            "version": rule_version,
            "name": "投标保证金超限",
            "legalBasis": {"clauseRefs": ["工程采购管理办法#第五条"]},
            "status": "active",
        },
        evidence=[],
    )
    session.add(row)
    session.flush()
    return row


def test_review_state_flow_and_history(session):
    tenant = _tenant(session, "review-flow")
    project = _project(session, tenant.id)
    run = _run(session, tenant.id, project.id)
    fused = _fused(session, tenant.id, project.id, run.id)

    record = apply_action(
        session,
        tenant_id=tenant.id,
        finding=fused,
        action="CONFIRM",
        opinion="核对合同与凭证，疑点成立",
        actor_id="user-auditor",
    )
    assert record["fromStatus"] == "PENDING"
    assert record["toStatus"] == "CONFIRMED"
    assert decision_of(fused) == "CONFIRMED"
    assert fused.review_status == "APPROVED"
    assert fused.reviewed_by == "user-auditor"

    apply_action(
        session,
        tenant_id=tenant.id,
        finding=fused,
        action="SUPPLEMENT",
        opinion="补充：已取得供应商说明",
        actor_id="user-auditor",
    )
    assert decision_of(fused) == "CONFIRMED"
    assert "补充" in (fused.review_note or "")

    apply_action(
        session,
        tenant_id=tenant.id,
        finding=fused,
        action="FALSE_POSITIVE",
        opinion="金额口径理解错误，属于误报",
        actor_id="user-lead",
    )
    assert decision_of(fused) == "FALSE_POSITIVE"
    assert fused.review_status == "REJECTED"

    apply_action(
        session,
        tenant_id=tenant.id,
        finding=fused,
        action="REOPEN",
        opinion="复核人要求重新核对",
        actor_id="user-lead",
    )
    assert decision_of(fused) == "PENDING"
    assert fused.review_status == "PENDING"

    data = detail(session, tenant_id=tenant.id, finding=fused)
    assert len(data["history"]) == 4
    assert data["item"]["reviewDecision"] == "PENDING"
    assert data["item"]["reviewDecisionLabel"] == "待复核"


def test_false_positive_requires_opinion_and_reopen_guard(session):
    tenant = _tenant(session, "review-guard")
    project = _project(session, tenant.id)
    run = _run(session, tenant.id, project.id)
    fused = _fused(session, tenant.id, project.id, run.id, decision="NOT_REQUIRED")

    with pytest.raises(ReviewError, match="复核意见"):
        apply_action(
            session,
            tenant_id=tenant.id,
            finding=fused,
            action="FALSE_POSITIVE",
            opinion="",
            actor_id=None,
        )
    with pytest.raises(ReviewError, match="重新打开"):
        apply_action(
            session,
            tenant_id=tenant.id,
            finding=fused,
            action="REOPEN",
            opinion="重新打开",
            actor_id=None,
        )


def test_batch_review_and_cross_tenant_skip(session):
    tenant = _tenant(session, "review-batch")
    other = _tenant(session, "review-batch-other")
    project = _project(session, tenant.id)
    other_project = _project(session, other.id, name="其他项目")
    run = _run(session, tenant.id, project.id)
    first = _fused(session, tenant.id, project.id, run.id, key="BID-001")
    second = _fused(session, tenant.id, project.id, run.id, key="BID-002")
    foreign = _fused(session, other.id, other_project.id, run.id, key="BID-999")

    result = batch_action(
        session,
        tenant_id=tenant.id,
        project_id=project.id,
        target_ids=[first.id, second.id, foreign.id, "missing-id"],
        action="CONFIRM",
        opinion="批量确认：证据齐全",
        actor_id="batch-user",
    )
    assert result["targetCount"] == 4
    assert result["succeededCount"] == 2
    assert result["skippedCount"] == 2
    assert len(result["recordIds"]) == 2
    assert decision_of(first) == "CONFIRMED"
    assert decision_of(second) == "CONFIRMED"
    assert decision_of(foreign) == "PENDING"
    assert FusedFindingRepository(session, other.id).get(first.id) is None
    assert list_items(
        session, tenant_id=other.id, project_id=other_project.id
    )[0]["reviewDecision"] == "PENDING"


def test_report_templates_are_declarative_and_validated():
    templates = load_report_templates(PACK_ROOT)
    assert {item.report_type for item in templates} == {
        "FINDING_LIST",
        "AUDIT_WORKING_PAPER",
        "RISK_LIST",
    }
    for template in templates:
        assert template.variables
        assert template.export_policy["requireApproval"] is True
        assert any(section["type"] == "table" for section in template.sections)
    with pytest.raises(ReportTemplateError):
        parse_template({"templateId": "broken", "version": "1"})
    with pytest.raises(ReportTemplateError):
        parse_template(
            {
                "templateId": "broken",
                "version": "1",
                "name": "坏模板",
                "reportType": "FINDING_LIST",
                "variables": [{"name": "a"}],
                "sections": [{"id": "t", "type": "table", "columns": []}],
            }
        )


def test_report_generation_snapshot_and_version_compare(session):
    tenant = _tenant(session, "report-flow")
    project = _project(session, tenant.id)
    run = _run(session, tenant.id, project.id)
    rule = _finding(session, tenant.id, project.id)
    fused = _fused(
        session,
        tenant.id,
        project.id,
        run.id,
        rule_finding_ids=[rule.id],
    )
    template = get_template(PACK_ROOT, "audit.finding-list")
    report, version = generate_report(
        session,
        tenant_id=tenant.id,
        project=project,
        template=template,
        run_id=run.id,
        title="2026 年度疑点清单",
        actor_id="report-user",
    )
    assert report.status == "DRAFT"
    assert version.version_no == 1
    assert version.digest
    assert version.findings_snapshot[0]["findingId"] == fused.id
    assert version.findings_snapshot[0]["clauseSource"] == ""
    content = version.content
    table = next(section for section in content["sections"] if section["type"] == "table")
    assert table["rows"][0]["index"] == "1"
    assert table["rows"][0]["reviewConclusion"] == "待复核"
    assert "rulePackageVersion" in version.context["variables"]

    # 复核结论变化后重新生成 v2，版本对比应识别结论变化
    apply_action(
        session,
        tenant_id=tenant.id,
        finding=fused,
        action="CONFIRM",
        opinion="确认成立",
        actor_id="reviewer",
    )
    report, version2 = regenerate_report(
        session,
        tenant_id=tenant.id,
        report=report,
        project=project,
        actor_id="report-user",
    )
    assert version2.version_no == 2
    assert report.status == "DRAFT"
    diff = compare_versions(version, version2)
    assert diff["summary"]["changed"] == 1
    assert diff["conclusionChanges"][0]["changes"]["reviewDecision"]["to"] == "CONFIRMED"
    assert diff["contentChanged"] is True


def test_report_status_machine_and_export_guard(session):
    tenant = _tenant(session, "report-export")
    project = _project(session, tenant.id)
    run = _run(session, tenant.id, project.id)
    fused = _fused(session, tenant.id, project.id, run.id)
    template = get_template(PACK_ROOT, "audit.risk-list")
    report, version = generate_report(
        session,
        tenant_id=tenant.id,
        project=project,
        template=template,
        run_id=run.id,
        title="风险清单",
        actor_id="report-user",
    )

    with pytest.raises(ReportError, match="未完成复核与审批"):
        ensure_exportable(report, version)

    transition_report(
        session,
        tenant_id=tenant.id,
        report=report,
        action="SUBMIT",
        opinion=None,
        actor_id="report-user",
    )
    assert report.status == "PENDING_REVIEW"
    transition_report(
        session,
        tenant_id=tenant.id,
        report=report,
        action="REVIEW_APPROVE",
        opinion="复核通过",
        actor_id="reviewer",
    )
    assert report.status == "REVIEWED"
    transition_report(
        session,
        tenant_id=tenant.id,
        report=report,
        action="APPROVE",
        opinion="审批通过",
        actor_id="approver",
    )
    assert report.status == "APPROVED"

    # 疑点仍待复核：即使报告已审批也不能正式导出（快照冻结在生成时）
    with pytest.raises(ReportError, match="疑点未复核"):
        ensure_exportable(report, version)

    # 复核后重新生成 v2，再走复核/审批，才能正式导出
    apply_action(
        session,
        tenant_id=tenant.id,
        finding=fused,
        action="CONFIRM",
        opinion="确认成立",
        actor_id="reviewer",
    )
    report, version = regenerate_report(
        session,
        tenant_id=tenant.id,
        report=report,
        project=project,
        actor_id="report-user",
    )
    assert report.status == "DRAFT"
    transition_report(
        session,
        tenant_id=tenant.id,
        report=report,
        action="SUBMIT",
        opinion=None,
        actor_id="report-user",
    )
    transition_report(
        session,
        tenant_id=tenant.id,
        report=report,
        action="REVIEW_APPROVE",
        opinion="复核通过",
        actor_id="reviewer",
    )
    transition_report(
        session,
        tenant_id=tenant.id,
        report=report,
        action="APPROVE",
        opinion="审批通过",
        actor_id="approver",
    )
    ensure_exportable(report, version)

    for fmt, media in [
        ("docx", "application/vnd.openxmlformats"),
        ("xlsx", "application/vnd.openxmlformats"),
        ("pdf", "application/pdf"),
    ]:
        artifact = export_document(
            fmt, version.content, watermark="内部资料 · 水印测试", title=report.title
        )
        assert artifact.content
        assert artifact.sha256
        assert len(artifact.sha256) == 64
        assert media in artifact.media_type
        assert artifact.watermark
    assert project.id == report.project_id


def test_pdf_font_mode_is_reported_honestly():
    try:
        font_name, mode, embedded, note = register_pdf_font()
    except PdfFontUnavailable as exc:
        assert "不可用" in str(exc)
        return
    assert font_name
    assert mode
    if not embedded:
        assert mode.startswith("cid:")
        assert note and "未嵌入" in note


def test_operations_stats_false_positive_feedback(session):
    tenant = _tenant(session, "stats")
    project = _project(session, tenant.id)
    run = _run(session, tenant.id, project.id)
    rule = _finding(session, tenant.id, project.id)
    _fused(
        session,
        tenant.id,
        project.id,
        run.id,
        key="BID-001",
        decision="FALSE_POSITIVE",
        rule_finding_ids=[rule.id],
    )
    _fused(
        session,
        tenant.id,
        project.id,
        run.id,
        key="BID-002",
        finding_type="投标有效期不足",
        decision="CONFIRMED",
        rule_finding_ids=[rule.id],
    )
    _fused(
        session,
        tenant.id,
        project.id,
        run.id,
        key="BID-001",
        finding_type="投标保证金比例接近上限",
        decision="PENDING",
        rule_finding_ids=[rule.id],
    )

    stats = project_stats(
        session, tenant_id=tenant.id, project_id=project.id, run_id=run.id
    )
    assert stats["definitions"]["falsePositiveRate"]
    assert stats["totals"]["findings"] == 3
    assert stats["totals"]["reviewed"] == 2
    assert stats["totals"]["falsePositives"] == 1
    assert stats["totals"]["falsePositiveRate"] == 0.5
    assert stats["distribution"]["byRisk"]["high"] == 3
    assert stats["distribution"]["byStage"]["投标"] == 3
    assert stats["highFrequencyEntities"][0]["objectKey"] == "BID-001"
    assert stats["highFrequencyEntities"][0]["count"] == 2
    feedback = stats["ruleFeedback"][0]
    assert feedback["ruleId"] == rule.rule_id
    assert feedback["hits"] == 1
    assert feedback["falsePositives"] == 1
    assert feedback["confirmed"] == 1
    assert stats["engineConsistency"]["aligned"] == 3
    assert stats["engineConsistency"]["consistencyRate"] == 1.0
    assert stats["citation"]["byStatus"]["PARTIAL"] == 3
