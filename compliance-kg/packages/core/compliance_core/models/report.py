"""人工复核、报告、审批与导出记录（设计文档 Task 6 / 第七阶段）。

边界：
- 复核对象是融合结论 `fused_findings`：`review_records` 逐次留痕（操作人、时间、意见、
  前后状态），`review_batches` 记录一次批量复核；
- 报告生成时冻结模板快照与 Findings 快照：`report_versions` 保存渲染后的正文、
  数据上下文与 sha256，后续规则/条款变化不改写历史版本；
- 报告必须经过复核（REVIEWED）与审批（APPROVED）才允许正式导出；
- `report_exports` 记录每次导出的格式、文件指纹、水印与字体模式（PDF 中文字体）。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from compliance_core.enums import (
    ReportApprovalAction,
    ReportExportFormat,
    ReportExportStatus,
    ReportStatus,
    ReviewAction,
    ReviewDecision,
)
from compliance_core.models.base import Base, TimestampMixin
from compliance_core.models.tenant import new_id

_DECISION_VALUES = ", ".join(f"'{item.value}'" for item in ReviewDecision)
_ACTION_VALUES = ", ".join(f"'{item.value}'" for item in ReviewAction)
_REPORT_STATUS_VALUES = ", ".join(f"'{item.value}'" for item in ReportStatus)
_APPROVAL_ACTION_VALUES = ", ".join(f"'{item.value}'" for item in ReportApprovalAction)
_EXPORT_FORMAT_VALUES = ", ".join(f"'{item.value}'" for item in ReportExportFormat)
_EXPORT_STATUS_VALUES = ", ".join(f"'{item.value}'" for item in ReportExportStatus)


class ReviewBatch(Base, TimestampMixin):
    """一次批量复核：动作、目标数、成功/跳过数、操作人与意见。"""

    __tablename__ = "review_batches"
    __table_args__ = (
        CheckConstraint(f"action IN ({_ACTION_VALUES})", name="ck_review_batches_action"),
        Index("ix_review_batches_tenant_project", "tenant_id", "project_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    target_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    succeeded_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    opinion: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class ReviewRecord(Base, TimestampMixin):
    """单条复核留痕：目标、动作、前后状态、意见、操作人。"""

    __tablename__ = "review_records"
    __table_args__ = (
        CheckConstraint(f"action IN ({_ACTION_VALUES})", name="ck_review_records_action"),
        CheckConstraint(
            f"from_status IN ({_DECISION_VALUES})", name="ck_review_records_from"
        ),
        CheckConstraint(f"to_status IN ({_DECISION_VALUES})", name="ck_review_records_to"),
        Index("ix_review_records_tenant_target", "tenant_id", "target_type", "target_id"),
        Index("ix_review_records_tenant_project", "tenant_id", "project_id"),
        Index("ix_review_records_tenant_batch", "tenant_id", "batch_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    target_type: Mapped[str] = mapped_column(String(24), nullable=False, default="FUSED_FINDING")
    target_id: Mapped[str] = mapped_column(String(36), nullable=False)
    batch_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("review_batches.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    from_status: Mapped[str] = mapped_column(String(24), nullable=False)
    to_status: Mapped[str] = mapped_column(String(24), nullable=False)
    opinion: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class Report(Base, TimestampMixin):
    """报告正本：模板版本、数据范围、状态机与复核/审批信息。"""

    __tablename__ = "reports"
    __table_args__ = (
        CheckConstraint(f"status IN ({_REPORT_STATUS_VALUES})", name="ck_reports_status"),
        Index("ix_reports_tenant_project", "tenant_id", "project_id"),
        Index("ix_reports_tenant_status", "tenant_id", "status"),
        Index("ix_reports_tenant_template", "tenant_id", "template_id"),
        Index("ix_reports_tenant_run", "tenant_id", "screening_run_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    template_id: Mapped[str] = mapped_column(String(64), nullable=False)
    template_version: Mapped[str] = mapped_column(String(32), nullable=False)
    template_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    template_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    report_type: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    screening_run_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("screening_runs.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=ReportStatus.DRAFT.value
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    current_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    filters: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    context: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    summary: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    rule_version_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_opinion: Mapped[str | None] = mapped_column(Text, nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approval_opinion: Mapped[str | None] = mapped_column(Text, nullable=True)


class ReportVersion(Base, TimestampMixin):
    """报告版本快照：渲染正文 + Findings 快照 + 数据上下文 + 指纹。"""

    __tablename__ = "report_versions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "report_id", "version_no", name="uq_report_versions_report_ver"
        ),
        Index("ix_report_versions_tenant_report", "tenant_id", "report_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    report_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("reports.id", ondelete="CASCADE"), nullable=False
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    findings_snapshot: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    context: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    summary: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    digest: Mapped[str] = mapped_column(String(64), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class ReportApproval(Base, TimestampMixin):
    """报告流转记录：提交复核、复核通过/驳回、审批通过/驳回。"""

    __tablename__ = "report_approvals"
    __table_args__ = (
        CheckConstraint(
            f"action IN ({_APPROVAL_ACTION_VALUES})", name="ck_report_approvals_action"
        ),
        Index("ix_report_approvals_tenant_report", "tenant_id", "report_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    report_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("reports.id", ondelete="CASCADE"), nullable=False
    )
    report_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    from_status: Mapped[str] = mapped_column(String(20), nullable=False)
    to_status: Mapped[str] = mapped_column(String(20), nullable=False)
    opinion: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class ReportExport(Base, TimestampMixin):
    """导出记录：格式、文件指纹、水印、字体模式与失败原因。"""

    __tablename__ = "report_exports"
    __table_args__ = (
        CheckConstraint(
            f"format IN ({_EXPORT_FORMAT_VALUES})", name="ck_report_exports_format"
        ),
        CheckConstraint(
            f"status IN ({_EXPORT_STATUS_VALUES})", name="ck_report_exports_status"
        ),
        Index("ix_report_exports_tenant_report", "tenant_id", "report_id"),
        Index("ix_report_exports_tenant_project", "tenant_id", "project_id"),
        Index("ix_report_exports_tenant_format", "tenant_id", "format"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    report_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("reports.id", ondelete="CASCADE"), nullable=False
    )
    report_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    format: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    file_name: Mapped[str] = mapped_column(String(300), nullable=False)
    relative_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    watermark: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    font_mode: Mapped[str | None] = mapped_column(String(64), nullable=True)
    font_embedded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_official: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    generated_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
