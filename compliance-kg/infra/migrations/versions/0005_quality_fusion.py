"""第五阶段正本模型：本体契约、构建批次、质量报告与融合裁决。

Revision ID: 0005_quality_fusion
Revises: 0004_changes_snapshots
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_quality_fusion"
down_revision: str | None = "0004_changes_snapshots"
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
    # ---- 本体契约（全局）----
    op.create_table(
        "ontology_versions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("domain_pack", sa.String(length=64), nullable=False),
        sa.Column("version", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("checksum", sa.String(length=64), nullable=False),
        sa.Column("definition", sa.JSON(), nullable=False),
        sa.Column("compatibility", sa.JSON(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_by", sa.String(length=36), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint(
            "domain_pack", "version", name="uq_ontology_versions_pack_version"
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'published')", name="ck_ontology_versions_status"
        ),
    )
    op.create_index(
        "ix_ontology_versions_pack_status",
        "ontology_versions",
        ["domain_pack", "status"],
    )

    op.create_table(
        "ontology_entity_types",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "ontology_version_id",
            sa.String(length=36),
            sa.ForeignKey("ontology_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=128), nullable=True),
        sa.Column("profile", sa.String(length=16), nullable=False),
        sa.Column("business_key", sa.String(length=64), nullable=True),
        sa.Column("business_key_pattern", sa.String(length=255), nullable=True),
        sa.Column("required_properties", sa.JSON(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint(
            "ontology_version_id", "name", name="uq_ontology_entity_types_version_name"
        ),
    )
    op.create_index(
        "ix_ontology_entity_types_version",
        "ontology_entity_types",
        ["ontology_version_id"],
    )

    op.create_table(
        "ontology_property_definitions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "ontology_version_id",
            sa.String(length=36),
            sa.ForeignKey("ontology_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("entity_type", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=128), nullable=True),
        sa.Column("data_type", sa.String(length=16), nullable=False),
        sa.Column("required", sa.Boolean(), nullable=False),
        sa.Column("enum_values", sa.JSON(), nullable=False),
        sa.Column("pattern", sa.String(length=255), nullable=True),
        sa.Column("min_value", sa.Float(), nullable=True),
        sa.Column("max_value", sa.Float(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint(
            "ontology_version_id",
            "entity_type",
            "name",
            name="uq_ontology_properties_version_type_name",
        ),
    )
    op.create_index(
        "ix_ontology_properties_version",
        "ontology_property_definitions",
        ["ontology_version_id"],
    )

    op.create_table(
        "ontology_relation_types",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "ontology_version_id",
            sa.String(length=36),
            sa.ForeignKey("ontology_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=128), nullable=True),
        sa.Column("source_type", sa.String(length=64), nullable=False),
        sa.Column("target_type", sa.String(length=64), nullable=False),
        sa.Column("cardinality", sa.String(length=16), nullable=False),
        sa.Column("required_properties", sa.JSON(), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint(
            "ontology_version_id", "name", name="uq_ontology_relations_version_name"
        ),
    )
    op.create_index(
        "ix_ontology_relations_version",
        "ontology_relation_types",
        ["ontology_version_id"],
    )

    op.create_table(
        "ontology_constraint_definitions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "ontology_version_id",
            sa.String(length=36),
            sa.ForeignKey("ontology_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("target_type", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("field", sa.String(length=64), nullable=True),
        sa.Column("expression", sa.Text(), nullable=True),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("message", sa.Text(), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint(
            "ontology_version_id", "code", name="uq_ontology_constraints_version_code"
        ),
    )
    op.create_index(
        "ix_ontology_constraints_version",
        "ontology_constraint_definitions",
        ["ontology_version_id"],
    )

    # ---- 批次与报告（租户隔离）----
    op.create_table(
        "build_batches",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _tenant_column(),
        sa.Column(
            "project_id",
            sa.String(length=36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("document_id", sa.String(length=36), nullable=True),
        sa.Column("version_id", sa.String(length=36), nullable=True),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("source_name", sa.String(length=200), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("ontology_version_id", sa.String(length=36), nullable=True),
        sa.Column("validation_report_id", sa.String(length=36), nullable=True),
        sa.Column("job_id", sa.String(length=36), nullable=True),
        sa.Column("candidate_count", sa.Integer(), nullable=False),
        sa.Column("entity_count", sa.Integer(), nullable=False),
        sa.Column("fused_entity_count", sa.Integer(), nullable=False),
        sa.Column("triple_count", sa.Integer(), nullable=False),
        sa.Column("fused_triple_count", sa.Integer(), nullable=False),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('RECEIVED', 'BLOCKED', 'PASSED', 'PROJECTED', 'FAILED')",
            name="ck_build_batches_status",
        ),
    )
    op.create_index(
        "ix_build_batches_tenant_project", "build_batches", ["tenant_id", "project_id"]
    )
    op.create_index(
        "ix_build_batches_tenant_status", "build_batches", ["tenant_id", "status"]
    )
    op.create_index(
        "ix_build_batches_tenant_document", "build_batches", ["tenant_id", "document_id"]
    )

    op.create_table(
        "validation_reports",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _tenant_column(),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column(
            "batch_id",
            sa.String(length=36),
            sa.ForeignKey("build_batches.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("ontology_version_id", sa.String(length=36), nullable=True),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error_count", sa.Integer(), nullable=False),
        sa.Column("warning_count", sa.Integer(), nullable=False),
        sa.Column("issue_count", sa.Integer(), nullable=False),
        sa.Column("summary", sa.JSON(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('PASSED', 'BLOCKED')", name="ck_validation_reports_status"
        ),
    )
    op.create_index(
        "ix_validation_reports_tenant_batch", "validation_reports", ["tenant_id", "batch_id"]
    )

    op.create_table(
        "validation_issues",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _tenant_column(),
        sa.Column(
            "report_id",
            sa.String(length=36),
            sa.ForeignKey("validation_reports.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("category", sa.String(length=16), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=False),
        sa.Column("candidate_index", sa.Integer(), nullable=True),
        sa.Column("candidate_kind", sa.String(length=16), nullable=True),
        sa.Column("entity_type", sa.String(length=64), nullable=True),
        sa.Column("entity_key", sa.String(length=255), nullable=True),
        sa.Column("predicate", sa.String(length=64), nullable=True),
        sa.Column("field", sa.String(length=64), nullable=True),
        sa.Column("locator", sa.JSON(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("suggestion", sa.Text(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "category IN ('CONSISTENCY', 'COMPLETENESS', 'FORMAT')",
            name="ck_validation_issues_category",
        ),
    )
    op.create_index(
        "ix_validation_issues_report_category", "validation_issues", ["report_id", "category"]
    )
    op.create_index(
        "ix_validation_issues_tenant_code", "validation_issues", ["tenant_id", "error_code"]
    )

    op.create_table(
        "fusion_candidates",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _tenant_column(),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column(
            "batch_id",
            sa.String(length=36),
            sa.ForeignKey("build_batches.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("candidate_type", sa.String(length=24), nullable=False),
        sa.Column("entity_type", sa.String(length=64), nullable=True),
        sa.Column("left_key", sa.String(length=255), nullable=False),
        sa.Column("left_label", sa.String(length=255), nullable=False),
        sa.Column("left_payload", sa.JSON(), nullable=False),
        sa.Column("right_key", sa.String(length=255), nullable=False),
        sa.Column("right_label", sa.String(length=255), nullable=False),
        sa.Column("right_payload", sa.JSON(), nullable=False),
        sa.Column("predicate", sa.String(length=64), nullable=True),
        sa.Column("similarity", sa.Float(), nullable=False),
        sa.Column("match_reason", sa.String(length=32), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("decided_by", sa.String(length=36), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "candidate_type IN ('ENTITY_MERGE', 'TRIPLE_CONFLICT')",
            name="ck_fusion_candidates_type",
        ),
        sa.CheckConstraint(
            "status IN ('AUTO_MERGED', 'PENDING', 'APPROVED', 'REJECTED')",
            name="ck_fusion_candidates_status",
        ),
    )
    op.create_index(
        "ix_fusion_candidates_tenant_project", "fusion_candidates", ["tenant_id", "project_id"]
    )
    op.create_index(
        "ix_fusion_candidates_tenant_status", "fusion_candidates", ["tenant_id", "status"]
    )

    op.create_table(
        "fusion_decisions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _tenant_column(),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column(
            "candidate_id",
            sa.String(length=36),
            sa.ForeignKey("fusion_candidates.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("decided_by", sa.String(length=36), nullable=True),
        *_timestamps(),
    )
    op.create_index(
        "ix_fusion_decisions_tenant_candidate",
        "fusion_decisions",
        ["tenant_id", "candidate_id"],
    )

    op.create_table(
        "entity_aliases",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _tenant_column(),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("entity_type", sa.String(length=64), nullable=False),
        sa.Column("canonical_key", sa.String(length=255), nullable=False),
        sa.Column("alias_value", sa.String(length=255), nullable=False),
        sa.Column("normalized_alias", sa.String(length=255), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("batch_id", sa.String(length=36), nullable=True),
        sa.Column("decision_id", sa.String(length=36), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint(
            "tenant_id",
            "project_id",
            "entity_type",
            "canonical_key",
            "alias_value",
            name="uq_entity_aliases_alias",
        ),
    )
    op.create_index(
        "ix_entity_aliases_tenant_project", "entity_aliases", ["tenant_id", "project_id"]
    )
    op.create_index(
        "ix_entity_aliases_tenant_type", "entity_aliases", ["tenant_id", "entity_type"]
    )

    op.create_table(
        "entity_merge_records",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _tenant_column(),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("entity_type", sa.String(length=64), nullable=False),
        sa.Column("canonical_key", sa.String(length=255), nullable=False),
        sa.Column("canonical_label", sa.String(length=255), nullable=False),
        sa.Column("merged_count", sa.Integer(), nullable=False),
        sa.Column("merged_values", sa.JSON(), nullable=False),
        sa.Column("match_reason", sa.String(length=32), nullable=False),
        sa.Column("batch_id", sa.String(length=36), nullable=True),
        sa.Column("decision_id", sa.String(length=36), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        *_timestamps(),
    )
    op.create_index(
        "ix_entity_merge_records_tenant_project",
        "entity_merge_records",
        ["tenant_id", "project_id"],
    )
    op.create_index(
        "ix_entity_merge_records_tenant_type",
        "entity_merge_records",
        ["tenant_id", "entity_type"],
    )


def downgrade() -> None:
    op.drop_table("entity_merge_records")
    op.drop_table("entity_aliases")
    op.drop_table("fusion_decisions")
    op.drop_table("fusion_candidates")
    op.drop_table("validation_issues")
    op.drop_table("validation_reports")
    op.drop_table("build_batches")
    op.drop_table("ontology_constraint_definitions")
    op.drop_table("ontology_relation_types")
    op.drop_table("ontology_property_definitions")
    op.drop_table("ontology_entity_types")
    op.drop_table("ontology_versions")
