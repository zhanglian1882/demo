"""第二阶段正本模型：文档、文档版本、条款、实体、抽取三元组。

Revision ID: 0002_documents_clauses
Revises: 0001_initial
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_documents_clauses"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "documents",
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
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("doc_type", sa.String(length=32), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("current_version_id", sa.String(length=36), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        *_timestamps(),
    )
    op.create_index("ix_documents_tenant_project", "documents", ["tenant_id", "project_id"])
    op.create_index("ix_documents_tenant_created", "documents", ["tenant_id", "created_at"])

    op.create_table(
        "document_versions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(length=36),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_id",
            sa.String(length=36),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=False),
        sa.Column("original_filename", sa.String(length=300), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("parse_status", sa.String(length=16), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("clause_count", sa.Integer(), nullable=True),
        sa.Column("parser", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("supersedes_version_id", sa.String(length=36), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint(
            "tenant_id", "sha256", name="uq_document_versions_tenant_sha256"
        ),
        sa.UniqueConstraint("document_id", "version_no", name="uq_document_versions_doc_no"),
    )
    op.create_index(
        "ix_document_versions_tenant_status",
        "document_versions",
        ["tenant_id", "parse_status"],
    )

    op.create_table(
        "clauses",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(length=36),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_id",
            sa.String(length=36),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "version_id",
            sa.String(length=36),
            sa.ForeignKey("document_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "parent_id",
            sa.String(length=36),
            sa.ForeignKey("clauses.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("clause_type", sa.String(length=16), nullable=False),
        sa.Column("clause_no", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("path", sa.String(length=255), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("bbox", sa.JSON(), nullable=True),
        sa.Column("char_start", sa.Integer(), nullable=False),
        sa.Column("char_end", sa.Integer(), nullable=False),
        *_timestamps(),
    )
    op.create_index("ix_clauses_tenant_version", "clauses", ["tenant_id", "version_id"])
    op.create_index("ix_clauses_version_ordinal", "clauses", ["version_id", "ordinal"])
    op.create_index("ix_clauses_tenant_document", "clauses", ["tenant_id", "document_id"])

    op.create_table(
        "entities",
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
        sa.Column("entity_type", sa.String(length=32), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("normalized_value", sa.String(length=255), nullable=False),
        sa.Column("start_offset", sa.Integer(), nullable=False),
        sa.Column("end_offset", sa.Integer(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("bbox", sa.JSON(), nullable=True),
        sa.Column("extractor", sa.String(length=32), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        *_timestamps(),
    )
    op.create_index("ix_entities_tenant_clause", "entities", ["tenant_id", "clause_id"])
    op.create_index("ix_entities_tenant_type", "entities", ["tenant_id", "entity_type"])

    op.create_table(
        "extracted_triples",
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
        sa.Column("triple_status", sa.String(length=16), nullable=False),
        sa.Column("subject_type", sa.String(length=32), nullable=False),
        sa.Column("subject_value", sa.String(length=255), nullable=False),
        sa.Column("predicate", sa.String(length=32), nullable=False),
        sa.Column("object_type", sa.String(length=32), nullable=False),
        sa.Column("object_value", sa.Text(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("extractor", sa.String(length=32), nullable=False),
        *_timestamps(),
    )
    op.create_index(
        "ix_triples_tenant_clause", "extracted_triples", ["tenant_id", "clause_id"]
    )
    op.create_index(
        "ix_triples_tenant_status", "extracted_triples", ["tenant_id", "triple_status"]
    )


def downgrade() -> None:
    op.drop_index("ix_triples_tenant_status", table_name="extracted_triples")
    op.drop_index("ix_triples_tenant_clause", table_name="extracted_triples")
    op.drop_table("extracted_triples")
    op.drop_index("ix_entities_tenant_type", table_name="entities")
    op.drop_index("ix_entities_tenant_clause", table_name="entities")
    op.drop_table("entities")
    op.drop_index("ix_clauses_tenant_document", table_name="clauses")
    op.drop_index("ix_clauses_version_ordinal", table_name="clauses")
    op.drop_index("ix_clauses_tenant_version", table_name="clauses")
    op.drop_table("clauses")
    op.drop_index("ix_document_versions_tenant_status", table_name="document_versions")
    op.drop_table("document_versions")
    op.drop_index("ix_documents_tenant_created", table_name="documents")
    op.drop_index("ix_documents_tenant_project", table_name="documents")
    op.drop_table("documents")
