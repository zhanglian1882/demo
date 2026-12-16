"""第八阶段：PostgreSQL 行级安全（RLS）与解析耗时指标列。

Revision ID: 0008_tenant_rls
Revises: 0007_review_reports
Create Date: 2026-12-16

说明：
- 对全部含 `tenant_id` 的业务表启用 `ENABLE/FORCE ROW LEVEL SECURITY`，策略条件为
  `tenant_id = current_setting('app.tenant_id', true)`，由请求上下文 `SET LOCAL` 注入；
- `tenants` 是租户注册表（引导数据），不启用 RLS，否则校验租户存在性时会先被策略拦截；
  这是有意设计，已在 docs/operations/runbook.md 说明；
- SQLite 没有 RLS：迁移在 SQLite 上只执行列变更，租户隔离仍由仓储层保证；
  离线 PostgreSQL DDL 校验见 tests/integration/test_rls.py。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from compliance_security.rls import tenant_policy_statements

revision: str = "0008_tenant_rls"
down_revision: str | None = "0007_review_reports"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# 与 compliance_core.models.Base.metadata 中含 tenant_id 的表一致（39 张）。
TENANT_TABLES: tuple[str, ...] = (
    "audit_logs",
    "build_batches",
    "change_set_items",
    "change_sets",
    "citation_checks",
    "clause_diffs",
    "clause_validities",
    "clauses",
    "document_versions",
    "documents",
    "entities",
    "entity_aliases",
    "entity_merge_records",
    "extracted_triples",
    "findings",
    "fused_findings",
    "fusion_candidates",
    "fusion_decisions",
    "graph_snapshots",
    "index_outbox",
    "inference_traces",
    "jobs",
    "model_findings",
    "project_facts",
    "projects",
    "report_approvals",
    "report_exports",
    "report_versions",
    "reports",
    "retrieval_hits",
    "retrieval_runs",
    "review_batches",
    "review_records",
    "rule_definitions",
    "rule_versions",
    "screening_runs",
    "users",
    "validation_issues",
    "validation_reports",
)


def _is_postgres() -> bool:
    bind = op.get_bind()
    return bind is not None and bind.dialect.name == "postgresql"


def upgrade() -> None:
    op.add_column(
        "document_versions", sa.Column("parse_duration_ms", sa.Integer(), nullable=True)
    )
    if not _is_postgres():
        return
    for table in TENANT_TABLES:
        for statement in tenant_policy_statements(table):
            op.execute(statement)


def downgrade() -> None:
    if _is_postgres():
        for table in TENANT_TABLES:
            op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
            op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
            op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.drop_column("document_versions", "parse_duration_ms")
