"""第七阶段正本模型：人工复核、报告、审批与导出记录。

Revision ID: 0007_review_reports
Revises: 0006_retrieval_screening
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_review_reports"
down_revision: str | None = "0006_retrieval_screening"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _tenant_column() -> sa.Column:
    return sa.Column(
        "tenant_id",
        sa.String(length=36),
        sa.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
    )


def _project_column() -> sa.Column:
    return sa.Column(
        "project_id",
        sa.String(length=36),
        sa.ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )


def upgrade() -> None:
    # ---- 融合结论的人工复核字段 ----
    op.add_column(
        "fused_findings",
        sa.Column(
            "review_decision",
            sa.String(length=24),
            nullable=False,
            server_default="PENDING",
        ),
    )
    op.add_column("fused_findings", sa.Column("review_note", sa.Text(), nullable=True))
    op.add_column(
        "fused_findings", sa.Column("reviewed_by", sa.String(length=36), nullable=True)
    )
    op.add_column(
        "fused_findings",
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "fused_findings", sa.Column("review_batch_id", sa.String(length=36), nullable=True)
    )
    # 兼容第六阶段已有数据：APPROVED/REJECTED 映射为 CONFIRMED/FALSE_POSITIVE
    op.execute(
        "UPDATE fused_findings SET review_decision = CASE review_status "
        "WHEN 'APPROVED' THEN 'CONFIRMED' "
        "WHEN 'REJECTED' THEN 'FALSE_POSITIVE' "
        "WHEN 'NOT_REQUIRED' THEN 'NOT_REQUIRED' "
        "ELSE 'PENDING' END"
    )

    # ---- 批量复核 ----
    op.create_table(
        "review_batches",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _tenant_column(),
        _project_column(),
        sa.Column("action", sa.String(length=24), nullable=False),
        sa.Column("target_count", sa.Integer(), nullable=False),
        sa.Column("succeeded_count", sa.Integer(), nullable=False),
        sa.Column("skipped_count", sa.Integer(), nullable=False),
        sa.Column("opinion", sa.Text(), nullable=True),
        sa.Column("actor_id", sa.String(length=36), nullable=True),
        sa.Column("detail", sa.JSON(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "action IN ('CONFIRM', 'FALSE_POSITIVE', 'SUPPLEMENT', 'REOPEN')",
            name="ck_review_batches_action",
        ),
    )
    op.create_index(
        "ix_review_batches_tenant_project", "review_batches", ["tenant_id", "project_id"]
    )

    # ---- 复核留痕 ----
    op.create_table(
        "review_records",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _tenant_column(),
        _project_column(),
        sa.Column("target_type", sa.String(length=24), nullable=False),
        sa.Column("target_id", sa.String(length=36), nullable=False),
        sa.Column(
            "batch_id",
            sa.String(length=36),
            sa.ForeignKey("review_batches.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("action", sa.String(length=24), nullable=False),
        sa.Column("from_status", sa.String(length=24), nullable=False),
        sa.Column("to_status", sa.String(length=24), nullable=False),
        sa.Column("opinion", sa.Text(), nullable=True),
        sa.Column("actor_id", sa.String(length=36), nullable=True),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "action IN ('CONFIRM', 'FALSE_POSITIVE', 'SUPPLEMENT', 'REOPEN')",
            name="ck_review_records_action",
        ),
        sa.CheckConstraint(
            "from_status IN ('NOT_REQUIRED', 'PENDING', 'CONFIRMED', 'FALSE_POSITIVE')",
            name="ck_review_records_from",
        ),
        sa.CheckConstraint(
            "to_status IN ('NOT_REQUIRED', 'PENDING', 'CONFIRMED', 'FALSE_POSITIVE')",
            name="ck_review_records_to",
        ),
    )
    op.create_index(
        "ix_review_records_tenant_target",
        "review_records",
        ["tenant_id", "target_type", "target_id"],
    )
    op.create_index(
        "ix_review_records_tenant_project", "review_records", ["tenant_id", "project_id"]
    )
    op.create_index(
        "ix_review_records_tenant_batch", "review_records", ["tenant_id", "batch_id"]
    )

    # ---- 报告 ----
    op.create_table(
        "reports",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _tenant_column(),
        _project_column(),
        sa.Column("template_id", sa.String(length=64), nullable=False),
        sa.Column("template_version", sa.String(length=32), nullable=False),
        sa.Column("template_digest", sa.String(length=64), nullable=False),
        sa.Column("template_snapshot", sa.JSON(), nullable=False),
        sa.Column("report_type", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column(
            "screening_run_id",
            sa.String(length=36),
            sa.ForeignKey("screening_runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("current_version_id", sa.String(length=36), nullable=True),
        sa.Column("filters", sa.JSON(), nullable=False),
        sa.Column("context", sa.JSON(), nullable=False),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.Column("rule_version_ids", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("reviewed_by", sa.String(length=36), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_opinion", sa.Text(), nullable=True),
        sa.Column("approved_by", sa.String(length=36), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approval_opinion", sa.Text(), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'PENDING_REVIEW', 'REVIEWED', 'APPROVED', 'REJECTED')",
            name="ck_reports_status",
        ),
    )
    op.create_index("ix_reports_tenant_project", "reports", ["tenant_id", "project_id"])
    op.create_index("ix_reports_tenant_status", "reports", ["tenant_id", "status"])
    op.create_index("ix_reports_tenant_template", "reports", ["tenant_id", "template_id"])
    op.create_index(
        "ix_reports_tenant_run", "reports", ["tenant_id", "screening_run_id"]
    )

    op.create_table(
        "report_versions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _tenant_column(),
        sa.Column(
            "report_id",
            sa.String(length=36),
            sa.ForeignKey("reports.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("findings_snapshot", sa.JSON(), nullable=False),
        sa.Column("context", sa.JSON(), nullable=False),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.Column("digest", sa.String(length=64), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint(
            "tenant_id", "report_id", "version_no", name="uq_report_versions_report_ver"
        ),
    )
    op.create_index(
        "ix_report_versions_tenant_report", "report_versions", ["tenant_id", "report_id"]
    )

    op.create_table(
        "report_approvals",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _tenant_column(),
        sa.Column(
            "report_id",
            sa.String(length=36),
            sa.ForeignKey("reports.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("report_version_id", sa.String(length=36), nullable=True),
        sa.Column("action", sa.String(length=24), nullable=False),
        sa.Column("from_status", sa.String(length=20), nullable=False),
        sa.Column("to_status", sa.String(length=20), nullable=False),
        sa.Column("opinion", sa.Text(), nullable=True),
        sa.Column("actor_id", sa.String(length=36), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "action IN ('SUBMIT', 'REVIEW_APPROVE', 'REVIEW_REJECT', 'APPROVE', 'REJECT')",
            name="ck_report_approvals_action",
        ),
    )
    op.create_index(
        "ix_report_approvals_tenant_report", "report_approvals", ["tenant_id", "report_id"]
    )

    op.create_table(
        "report_exports",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _tenant_column(),
        _project_column(),
        sa.Column(
            "report_id",
            sa.String(length=36),
            sa.ForeignKey("reports.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("report_version_id", sa.String(length=36), nullable=True),
        sa.Column("format", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("file_name", sa.String(length=300), nullable=False),
        sa.Column("relative_path", sa.String(length=500), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("watermark", sa.String(length=200), nullable=False),
        sa.Column("font_mode", sa.String(length=64), nullable=True),
        sa.Column("font_embedded", sa.Boolean(), nullable=False),
        sa.Column("is_official", sa.Boolean(), nullable=False),
        sa.Column("generated_by", sa.String(length=36), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "format IN ('docx', 'xlsx', 'pdf')", name="ck_report_exports_format"
        ),
        sa.CheckConstraint(
            "status IN ('SUCCEEDED', 'FAILED', 'UNAVAILABLE')",
            name="ck_report_exports_status",
        ),
    )
    op.create_index(
        "ix_report_exports_tenant_report", "report_exports", ["tenant_id", "report_id"]
    )
    op.create_index(
        "ix_report_exports_tenant_project", "report_exports", ["tenant_id", "project_id"]
    )
    op.create_index(
        "ix_report_exports_tenant_format", "report_exports", ["tenant_id", "format"]
    )


def downgrade() -> None:
    op.drop_table("report_exports")
    op.drop_table("report_approvals")
    op.drop_table("report_versions")
    op.drop_table("reports")
    op.drop_table("review_records")
    op.drop_table("review_batches")
    op.drop_column("fused_findings", "review_batch_id")
    op.drop_column("fused_findings", "reviewed_at")
    op.drop_column("fused_findings", "reviewed_by")
    op.drop_column("fused_findings", "review_note")
    op.drop_column("fused_findings", "review_decision")
