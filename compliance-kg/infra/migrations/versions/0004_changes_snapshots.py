"""第四阶段正本模型：条款差异、变更集、影响项、图谱快照、条款效力与索引占位。

Revision ID: 0004_changes_snapshots
Revises: 0003_rules_findings
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_changes_snapshots"
down_revision: str | None = "0003_rules_findings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "change_sets",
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
            "document_id",
            sa.String(length=36),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("from_version_id", sa.String(length=36), nullable=False),
        sa.Column("to_version_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("applied_by", sa.String(length=36), nullable=True),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rolled_back_by", sa.String(length=36), nullable=True),
        sa.Column("rolled_back_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('draft', 'applied', 'rolled_back')", name="ck_change_sets_status"
        ),
    )
    op.create_index(
        "ix_change_sets_tenant_document", "change_sets", ["tenant_id", "document_id"]
    )
    op.create_index(
        "ix_change_sets_tenant_project", "change_sets", ["tenant_id", "project_id"]
    )
    op.create_index("ix_change_sets_tenant_status", "change_sets", ["tenant_id", "status"])

    op.create_table(
        "clause_diffs",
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
            "document_id",
            sa.String(length=36),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("from_version_id", sa.String(length=36), nullable=False),
        sa.Column("to_version_id", sa.String(length=36), nullable=False),
        sa.Column(
            "change_set_id",
            sa.String(length=36),
            sa.ForeignKey("change_sets.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("clause_no", sa.String(length=64), nullable=False),
        sa.Column("change_type", sa.String(length=16), nullable=False),
        sa.Column("from_clause_ids", sa.JSON(), nullable=False),
        sa.Column("to_clause_ids", sa.JSON(), nullable=False),
        sa.Column("similarity", sa.Float(), nullable=False),
        sa.Column("needs_review", sa.Boolean(), nullable=False),
        sa.Column("review_status", sa.String(length=16), nullable=False),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("reviewed_by", sa.String(length=36), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("detail", sa.JSON(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "change_type IN ('ADDED', 'MODIFIED', 'REPEALED', 'SPLIT', 'MERGED')",
            name="ck_clause_diffs_type",
        ),
        sa.CheckConstraint(
            "review_status IN ('pending', 'confirmed', 'rejected')",
            name="ck_clause_diffs_review",
        ),
    )
    op.create_index(
        "ix_clause_diffs_tenant_document", "clause_diffs", ["tenant_id", "document_id"]
    )
    op.create_index(
        "ix_clause_diffs_tenant_versions",
        "clause_diffs",
        ["tenant_id", "from_version_id", "to_version_id"],
    )
    op.create_index(
        "ix_clause_diffs_tenant_type", "clause_diffs", ["tenant_id", "change_type"]
    )
    op.create_index(
        "ix_clause_diffs_tenant_set", "clause_diffs", ["tenant_id", "change_set_id"]
    )
    op.create_index(
        "ix_clause_diffs_tenant_review",
        "clause_diffs",
        ["tenant_id", "needs_review", "review_status"],
    )

    op.create_table(
        "change_set_items",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(length=36),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "change_set_id",
            sa.String(length=36),
            sa.ForeignKey("change_sets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("item_type", sa.String(length=32), nullable=False),
        sa.Column("object_type", sa.String(length=32), nullable=False),
        sa.Column("object_id", sa.String(length=64), nullable=True),
        sa.Column("label", sa.String(length=300), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("protected", sa.Boolean(), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=True),
        sa.Column("detail", sa.JSON(), nullable=False),
        *_timestamps(),
    )
    op.create_index(
        "ix_change_set_items_tenant_set", "change_set_items", ["tenant_id", "change_set_id"]
    )
    op.create_index(
        "ix_change_set_items_tenant_type", "change_set_items", ["tenant_id", "object_type"]
    )

    op.create_table(
        "graph_snapshots",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(length=36),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "change_set_id",
            sa.String(length=36),
            sa.ForeignKey("change_sets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("digest", sa.String(length=64), nullable=False),
        sa.Column("node_count", sa.Integer(), nullable=False),
        sa.Column("edge_count", sa.Integer(), nullable=False),
        sa.Column("clause_count", sa.Integer(), nullable=False),
        sa.Column("restored_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
    )
    op.create_index(
        "ix_graph_snapshots_tenant_set", "graph_snapshots", ["tenant_id", "change_set_id"]
    )
    op.create_index(
        "ix_graph_snapshots_tenant_status", "graph_snapshots", ["tenant_id", "status"]
    )

    op.create_table(
        "clause_validities",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(length=36),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("version_id", sa.String(length=36), nullable=False),
        sa.Column(
            "clause_id",
            sa.String(length=36),
            sa.ForeignKey("clauses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("clause_no", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column(
            "change_set_id",
            sa.String(length=36),
            sa.ForeignKey("change_sets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        *_timestamps(),
        sa.UniqueConstraint(
            "tenant_id", "clause_id", name="uq_clause_validities_clause"
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'REPEALED')", name="ck_clause_validities_status"
        ),
    )
    op.create_index(
        "ix_clause_validities_tenant_document",
        "clause_validities",
        ["tenant_id", "document_id"],
    )
    op.create_index(
        "ix_clause_validities_tenant_set", "clause_validities", ["tenant_id", "change_set_id"]
    )

    op.create_table(
        "index_outbox",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(length=36),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "change_set_id",
            sa.String(length=36),
            sa.ForeignKey("change_sets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("version_id", sa.String(length=36), nullable=False),
        sa.Column("clause_id", sa.String(length=36), nullable=True),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("target", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('PENDING', 'APPLIED', 'REVERTED')", name="ck_index_outbox_status"
        ),
    )
    op.create_index(
        "ix_index_outbox_tenant_document", "index_outbox", ["tenant_id", "document_id"]
    )
    op.create_index(
        "ix_index_outbox_tenant_set", "index_outbox", ["tenant_id", "change_set_id"]
    )
    op.create_index(
        "ix_index_outbox_tenant_status", "index_outbox", ["tenant_id", "status"]
    )


def downgrade() -> None:
    op.drop_index("ix_index_outbox_tenant_status", table_name="index_outbox")
    op.drop_index("ix_index_outbox_tenant_set", table_name="index_outbox")
    op.drop_index("ix_index_outbox_tenant_document", table_name="index_outbox")
    op.drop_table("index_outbox")

    op.drop_index("ix_clause_validities_tenant_set", table_name="clause_validities")
    op.drop_index("ix_clause_validities_tenant_document", table_name="clause_validities")
    op.drop_table("clause_validities")

    op.drop_index("ix_graph_snapshots_tenant_status", table_name="graph_snapshots")
    op.drop_index("ix_graph_snapshots_tenant_set", table_name="graph_snapshots")
    op.drop_table("graph_snapshots")

    op.drop_index("ix_change_set_items_tenant_type", table_name="change_set_items")
    op.drop_index("ix_change_set_items_tenant_set", table_name="change_set_items")
    op.drop_table("change_set_items")

    op.drop_index("ix_clause_diffs_tenant_set", table_name="clause_diffs")
    op.drop_index("ix_clause_diffs_tenant_review", table_name="clause_diffs")
    op.drop_index("ix_clause_diffs_tenant_type", table_name="clause_diffs")
    op.drop_index("ix_clause_diffs_tenant_versions", table_name="clause_diffs")
    op.drop_index("ix_clause_diffs_tenant_document", table_name="clause_diffs")
    op.drop_table("clause_diffs")

    op.drop_index("ix_change_sets_tenant_status", table_name="change_sets")
    op.drop_index("ix_change_sets_tenant_project", table_name="change_sets")
    op.drop_index("ix_change_sets_tenant_document", table_name="change_sets")
    op.drop_table("change_sets")
