"""第六阶段正本模型：混合检索、双引擎筛查、引用校验与融合结论。

Revision ID: 0006_retrieval_screening
Revises: 0005_quality_fusion
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_retrieval_screening"
down_revision: str | None = "0005_quality_fusion"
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


def upgrade() -> None:
    # ---- DOCX 段落定位（引用坐标校验）----
    op.add_column(
        "document_versions", sa.Column("paragraph_count", sa.Integer(), nullable=True)
    )
    op.add_column("clauses", sa.Column("paragraph_index", sa.Integer(), nullable=True))

    # ---- 检索审计 ----
    op.create_table(
        "retrieval_runs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _tenant_column(),
        sa.Column(
            "project_id",
            sa.String(length=36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("filters", sa.JSON(), nullable=False),
        sa.Column("top_k", sa.Integer(), nullable=False),
        sa.Column("result_count", sa.Integer(), nullable=False),
        sa.Column("embedding_provider", sa.String(length=64), nullable=False),
        sa.Column("is_model", sa.Boolean(), nullable=False),
        sa.Column("elapsed_ms", sa.Integer(), nullable=False),
        sa.Column("diagnostics", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "mode IN ('bm25', 'vector', 'relation', 'hybrid')",
            name="ck_retrieval_runs_mode",
        ),
    )
    op.create_index(
        "ix_retrieval_runs_tenant_project", "retrieval_runs", ["tenant_id", "project_id"]
    )
    op.create_index(
        "ix_retrieval_runs_tenant_mode", "retrieval_runs", ["tenant_id", "mode"]
    )

    op.create_table(
        "retrieval_hits",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _tenant_column(),
        sa.Column(
            "run_id",
            sa.String(length=36),
            sa.ForeignKey("retrieval_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("clause_id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("version_id", sa.String(length=36), nullable=False),
        sa.Column("clause_no", sa.String(length=64), nullable=False),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("bbox", sa.JSON(), nullable=True),
        sa.Column("paragraph_index", sa.Integer(), nullable=True),
        sa.Column("snippet", sa.Text(), nullable=False),
        sa.Column("channels", sa.JSON(), nullable=False),
        sa.Column("channel_ranks", sa.JSON(), nullable=False),
        sa.Column("scores", sa.JSON(), nullable=False),
        sa.Column("rrf_score", sa.Float(), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        *_timestamps(),
    )
    op.create_index(
        "ix_retrieval_hits_tenant_run", "retrieval_hits", ["tenant_id", "run_id"]
    )
    op.create_index(
        "ix_retrieval_hits_tenant_clause", "retrieval_hits", ["tenant_id", "clause_id"]
    )

    # ---- 双引擎筛查 ----
    op.create_table(
        "screening_runs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _tenant_column(),
        sa.Column(
            "project_id",
            sa.String(length=36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "job_id",
            sa.String(length=36),
            sa.ForeignKey("jobs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("provider_name", sa.String(length=128), nullable=False),
        sa.Column("is_model", sa.Boolean(), nullable=False),
        sa.Column("engines", sa.JSON(), nullable=False),
        sa.Column("stats", sa.JSON(), nullable=False),
        sa.Column("fusion_summary", sa.JSON(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('RUNNING', 'COMPLETED', 'DEGRADED', 'FAILED')",
            name="ck_screening_runs_status",
        ),
    )
    op.create_index(
        "ix_screening_runs_tenant_project", "screening_runs", ["tenant_id", "project_id"]
    )
    op.create_index(
        "ix_screening_runs_tenant_status", "screening_runs", ["tenant_id", "status"]
    )
    op.create_index(
        "ix_screening_runs_tenant_job", "screening_runs", ["tenant_id", "job_id"]
    )

    op.create_table(
        "model_findings",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _tenant_column(),
        sa.Column(
            "project_id",
            sa.String(length=36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "screening_run_id",
            sa.String(length=36),
            sa.ForeignKey("screening_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("job_id", sa.String(length=36), nullable=True),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("provider_name", sa.String(length=128), nullable=False),
        sa.Column("is_model", sa.Boolean(), nullable=False),
        sa.Column("object_type", sa.String(length=64), nullable=False),
        sa.Column("object_key", sa.String(length=128), nullable=False),
        sa.Column("stage", sa.String(length=64), nullable=True),
        sa.Column("finding_type", sa.String(length=128), nullable=False),
        sa.Column("risk_level", sa.String(length=16), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("citation_status", sa.String(length=16), nullable=False),
        sa.Column("citation_summary", sa.JSON(), nullable=False),
        sa.Column("raw", sa.JSON(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "citation_status IN ('ACCEPTED', 'PARTIAL', 'REJECTED', 'UNCHECKED')",
            name="ck_model_findings_citation",
        ),
    )
    op.create_index(
        "ix_model_findings_tenant_run", "model_findings", ["tenant_id", "screening_run_id"]
    )
    op.create_index(
        "ix_model_findings_tenant_project", "model_findings", ["tenant_id", "project_id"]
    )
    op.create_index(
        "ix_model_findings_tenant_object",
        "model_findings",
        ["tenant_id", "object_type", "object_key"],
    )

    op.create_table(
        "fused_findings",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _tenant_column(),
        sa.Column(
            "project_id",
            sa.String(length=36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "screening_run_id",
            sa.String(length=36),
            sa.ForeignKey("screening_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("job_id", sa.String(length=36), nullable=True),
        sa.Column("stage", sa.String(length=64), nullable=True),
        sa.Column("object_type", sa.String(length=64), nullable=False),
        sa.Column("object_key", sa.String(length=128), nullable=False),
        sa.Column("finding_type", sa.String(length=128), nullable=False),
        sa.Column("risk_level", sa.String(length=16), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("incomplete", sa.Boolean(), nullable=False),
        sa.Column("requires_review", sa.Boolean(), nullable=False),
        sa.Column("review_status", sa.String(length=16), nullable=False),
        sa.Column("conflict_level", sa.String(length=16), nullable=False),
        sa.Column("engine_status", sa.JSON(), nullable=False),
        sa.Column("citation_status", sa.String(length=16), nullable=False),
        sa.Column("citation_summary", sa.JSON(), nullable=False),
        sa.Column("rule_finding_ids", sa.JSON(), nullable=False),
        sa.Column("model_finding_ids", sa.JSON(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("conflict", sa.JSON(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('ALIGNED', 'RULE_ONLY', 'MODEL_ONLY', 'CONFLICT')",
            name="ck_fused_findings_status",
        ),
        sa.CheckConstraint(
            "review_status IN ('NOT_REQUIRED', 'PENDING', 'APPROVED', 'REJECTED')",
            name="ck_fused_findings_review",
        ),
        sa.CheckConstraint(
            "citation_status IN ('ACCEPTED', 'PARTIAL', 'REJECTED', 'UNCHECKED')",
            name="ck_fused_findings_citation",
        ),
    )
    op.create_index(
        "ix_fused_findings_tenant_project", "fused_findings", ["tenant_id", "project_id"]
    )
    op.create_index(
        "ix_fused_findings_tenant_run", "fused_findings", ["tenant_id", "screening_run_id"]
    )
    op.create_index(
        "ix_fused_findings_tenant_status", "fused_findings", ["tenant_id", "status"]
    )
    op.create_index(
        "ix_fused_findings_tenant_object",
        "fused_findings",
        ["tenant_id", "object_type", "object_key"],
    )

    op.create_table(
        "citation_checks",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _tenant_column(),
        sa.Column(
            "project_id",
            sa.String(length=36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "screening_run_id",
            sa.String(length=36),
            sa.ForeignKey("screening_runs.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "fused_finding_id",
            sa.String(length=36),
            sa.ForeignKey("fused_findings.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("target_type", sa.String(length=24), nullable=False),
        sa.Column("target_id", sa.String(length=36), nullable=False),
        sa.Column("clause_id", sa.String(length=36), nullable=True),
        sa.Column("clause_no", sa.String(length=64), nullable=True),
        sa.Column("document_id", sa.String(length=36), nullable=True),
        sa.Column("version_no", sa.Integer(), nullable=True),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("bbox", sa.JSON(), nullable=True),
        sa.Column("paragraph_index", sa.Integer(), nullable=True),
        sa.Column("quote", sa.Text(), nullable=True),
        sa.Column("existence_ok", sa.Boolean(), nullable=False),
        sa.Column("consistency_ok", sa.Boolean(), nullable=False),
        sa.Column("coordinate_ok", sa.Boolean(), nullable=False),
        sa.Column("accepted", sa.Boolean(), nullable=False),
        sa.Column("issues", sa.JSON(), nullable=False),
        *_timestamps(),
    )
    op.create_index(
        "ix_citation_checks_tenant_run",
        "citation_checks",
        ["tenant_id", "screening_run_id"],
    )
    op.create_index(
        "ix_citation_checks_tenant_target",
        "citation_checks",
        ["tenant_id", "target_type", "target_id"],
    )
    op.create_index(
        "ix_citation_checks_tenant_fused",
        "citation_checks",
        ["tenant_id", "fused_finding_id"],
    )


def downgrade() -> None:
    op.drop_table("citation_checks")
    op.drop_table("fused_findings")
    op.drop_table("model_findings")
    op.drop_table("screening_runs")
    op.drop_table("retrieval_hits")
    op.drop_table("retrieval_runs")
    op.drop_column("clauses", "paragraph_index")
    op.drop_column("document_versions", "paragraph_count")
