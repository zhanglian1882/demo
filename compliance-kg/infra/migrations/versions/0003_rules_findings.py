"""第三阶段正本模型：规则定义/版本、项目事实、疑点、推理链。

Revision ID: 0003_rules_findings
Revises: 0002_documents_clauses
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_rules_findings"
down_revision: str | None = "0002_documents_clauses"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "rule_definitions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(length=36),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rule_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("domain_pack", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("latest_version", sa.String(length=32), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint("tenant_id", "rule_id", name="uq_rule_definitions_tenant_rule"),
    )
    op.create_index(
        "ix_rule_definitions_tenant_pack", "rule_definitions", ["tenant_id", "domain_pack"]
    )
    op.create_index(
        "ix_rule_definitions_tenant_status", "rule_definitions", ["tenant_id", "status"]
    )

    op.create_table(
        "rule_versions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(length=36),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "definition_id",
            sa.String(length=36),
            sa.ForeignKey("rule_definitions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rule_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("domain_pack", sa.String(length=64), nullable=False),
        sa.Column("applicable_condition", sa.JSON(), nullable=False),
        sa.Column("judgement_logic", sa.JSON(), nullable=False),
        sa.Column("conclusion", sa.JSON(), nullable=False),
        sa.Column("legal_basis", sa.JSON(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("effective_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("checksum", sa.String(length=64), nullable=False),
        sa.Column("validation", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint(
            "tenant_id", "rule_id", "version", name="uq_rule_versions_tenant_rule_ver"
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'active', 'disabled')", name="ck_rule_versions_status"
        ),
    )
    op.create_index(
        "ix_rule_versions_tenant_definition", "rule_versions", ["tenant_id", "definition_id"]
    )
    op.create_index(
        "ix_rule_versions_tenant_status", "rule_versions", ["tenant_id", "status"]
    )
    op.create_index("ix_rule_versions_tenant_pack", "rule_versions", ["tenant_id", "domain_pack"])
    op.create_index(
        "ix_rule_versions_effective", "rule_versions", ["tenant_id", "effective_from", "effective_to"]
    )

    op.create_table(
        "project_facts",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(length=36),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            sa.String(length=36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("object_type", sa.String(length=64), nullable=False),
        sa.Column("object_key", sa.String(length=128), nullable=False),
        sa.Column("stage", sa.String(length=64), nullable=True),
        sa.Column("project_type", sa.String(length=64), nullable=True),
        sa.Column("attributes", sa.JSON(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint(
            "tenant_id", "project_id", "object_type", "object_key",
            name="uq_project_facts_object",
        ),
    )
    op.create_index(
        "ix_project_facts_tenant_project", "project_facts", ["tenant_id", "project_id"]
    )
    op.create_index(
        "ix_project_facts_tenant_type", "project_facts", ["tenant_id", "object_type"]
    )

    op.create_table(
        "findings",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(length=36),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            sa.String(length=36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "screening_job_id",
            sa.String(length=36),
            sa.ForeignKey("jobs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("object_type", sa.String(length=64), nullable=False),
        sa.Column("object_key", sa.String(length=128), nullable=False),
        sa.Column("finding_type", sa.String(length=128), nullable=False),
        sa.Column("risk_level", sa.String(length=16), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("rule_definition_id", sa.String(length=36), nullable=False),
        sa.Column("rule_version_id", sa.String(length=36), nullable=False),
        sa.Column("rule_id", sa.String(length=64), nullable=False),
        sa.Column("rule_version", sa.String(length=32), nullable=False),
        sa.Column("rule_checksum", sa.String(length=64), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("rule_snapshot", sa.JSON(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('OPEN', 'CONFIRMED', 'DISMISSED')", name="ck_findings_status"
        ),
    )
    op.create_index("ix_findings_tenant_project", "findings", ["tenant_id", "project_id"])
    op.create_index("ix_findings_tenant_job", "findings", ["tenant_id", "screening_job_id"])
    op.create_index(
        "ix_findings_tenant_object", "findings", ["tenant_id", "object_type", "object_key"]
    )
    op.create_index("ix_findings_tenant_type", "findings", ["tenant_id", "finding_type"])

    op.create_table(
        "inference_traces",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(length=36),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            sa.String(length=36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "screening_job_id",
            sa.String(length=36),
            sa.ForeignKey("jobs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "finding_id",
            sa.String(length=36),
            sa.ForeignKey("findings.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("rule_definition_id", sa.String(length=36), nullable=False),
        sa.Column("rule_version_id", sa.String(length=36), nullable=False),
        sa.Column("rule_id", sa.String(length=64), nullable=False),
        sa.Column("rule_version", sa.String(length=32), nullable=False),
        sa.Column("rule_checksum", sa.String(length=64), nullable=False),
        sa.Column("object_type", sa.String(length=64), nullable=False),
        sa.Column("object_key", sa.String(length=128), nullable=False),
        sa.Column("finding_type", sa.String(length=128), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("suppressed_by_trace_id", sa.String(length=36), nullable=True),
        sa.Column("step_count", sa.Integer(), nullable=False),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("fact_snapshot", sa.JSON(), nullable=False),
        sa.Column("legal_basis", sa.JSON(), nullable=False),
        sa.Column("engine", sa.String(length=64), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "decision IN ('SELECTED', 'SUPPRESSED')", name="ck_traces_decision"
        ),
    )
    op.create_index("ix_traces_tenant_finding", "inference_traces", ["tenant_id", "finding_id"])
    op.create_index("ix_traces_tenant_job", "inference_traces", ["tenant_id", "screening_job_id"])
    op.create_index(
        "ix_traces_tenant_version", "inference_traces", ["tenant_id", "rule_version_id"]
    )
    op.create_index(
        "ix_traces_tenant_object", "inference_traces", ["tenant_id", "object_type", "object_key"]
    )


def downgrade() -> None:
    op.drop_index("ix_traces_tenant_object", table_name="inference_traces")
    op.drop_index("ix_traces_tenant_version", table_name="inference_traces")
    op.drop_index("ix_traces_tenant_job", table_name="inference_traces")
    op.drop_index("ix_traces_tenant_finding", table_name="inference_traces")
    op.drop_table("inference_traces")
    op.drop_index("ix_findings_tenant_type", table_name="findings")
    op.drop_index("ix_findings_tenant_object", table_name="findings")
    op.drop_index("ix_findings_tenant_job", table_name="findings")
    op.drop_index("ix_findings_tenant_project", table_name="findings")
    op.drop_table("findings")
    op.drop_index("ix_project_facts_tenant_type", table_name="project_facts")
    op.drop_index("ix_project_facts_tenant_project", table_name="project_facts")
    op.drop_table("project_facts")
    op.drop_index("ix_rule_versions_effective", table_name="rule_versions")
    op.drop_index("ix_rule_versions_tenant_pack", table_name="rule_versions")
    op.drop_index("ix_rule_versions_tenant_status", table_name="rule_versions")
    op.drop_index("ix_rule_versions_tenant_definition", table_name="rule_versions")
    op.drop_table("rule_versions")
    op.drop_index("ix_rule_definitions_tenant_status", table_name="rule_definitions")
    op.drop_index("ix_rule_definitions_tenant_pack", table_name="rule_definitions")
    op.drop_table("rule_definitions")
