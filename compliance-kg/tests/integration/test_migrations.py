"""迁移脚本验证。

当前环境没有 Docker，无法启动 PostgreSQL 16，因此用两条互补的证据验证迁移：
1. 离线生成 PostgreSQL 方言 DDL：证明 `alembic upgrade head` 在 PG 下能产出预期表结构；
2. 把同一份迁移实际执行到 SQLite：证明迁移脚本本身可执行（建表 + 降级）。

注意：这不能替代"在真实 PostgreSQL 上跑过迁移"的证据，属于本阶段已知边界。
"""

from __future__ import annotations

import io
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from compliance_core.config import REPO_ROOT

EXPECTED_TABLES = {
    "tenants",
    "users",
    "projects",
    "jobs",
    "audit_logs",
    "documents",
    "document_versions",
    "clauses",
    "entities",
    "extracted_triples",
    "rule_definitions",
    "rule_versions",
    "project_facts",
    "findings",
    "inference_traces",
}
JOB_COLUMNS = {
    "id",
    "tenant_id",
    "project_id",
    "job_type",
    "status",
    "payload",
    "result",
    "error_message",
    "attempts",
    "created_by",
    "started_at",
    "finished_at",
    "created_at",
    "updated_at",
}


def _config(output_buffer: io.StringIO | None = None) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "infra" / "migrations"))
    if output_buffer is not None:
        cfg.output_buffer = output_buffer
    return cfg


def test_offline_postgresql_ddl(monkeypatch):
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+psycopg://compliance:compliance@127.0.0.1:5432/compliance_kg"
    )
    buffer = io.StringIO()
    command.upgrade(_config(buffer), "head", sql=True)
    ddl = buffer.getvalue()

    for table in EXPECTED_TABLES:
        assert f"CREATE TABLE {table}" in ddl, f"离线 DDL 缺少表 {table}"
    assert "ck_jobs_status_valid" in ddl
    assert "ck_rule_versions_status" in ddl
    assert "ck_traces_decision" in ddl
    assert "ck_findings_status" in ddl
    assert "uq_users_tenant_email" in ddl
    assert "ix_jobs_queue" in ddl
    # 状态枚举对应的 CHECK 必须锁定 5 个取值
    for value in ("QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED"):
        assert value in ddl


def test_upgrade_and_downgrade_on_sqlite(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "migration.sqlite"
    url = f"sqlite:///{db_path}"
    monkeypatch.setenv("DATABASE_URL", url)
    cfg = _config()

    command.upgrade(cfg, "head")

    engine = create_engine(url)
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        assert EXPECTED_TABLES.issubset(tables)
        assert "alembic_version" in tables

        job_columns = {col["name"] for col in inspector.get_columns("jobs")}
        assert job_columns == JOB_COLUMNS

        project_indexes = {idx["name"] for idx in inspector.get_indexes("projects")}
        assert {"ix_projects_tenant_created", "ix_projects_tenant_status"}.issubset(
            project_indexes
        )

        rule_columns = {col["name"] for col in inspector.get_columns("rule_versions")}
        assert {
            "applicable_condition",
            "judgement_logic",
            "conclusion",
            "legal_basis",
            "priority",
            "effective_from",
            "effective_to",
            "status",
            "checksum",
        }.issubset(rule_columns)
        finding_columns = {col["name"] for col in inspector.get_columns("findings")}
        assert {"rule_version_id", "rule_snapshot", "rule_checksum", "evidence"}.issubset(
            finding_columns
        )
        trace_columns = {col["name"] for col in inspector.get_columns("inference_traces")}
        assert {"decision", "steps", "fact_snapshot", "legal_basis"}.issubset(trace_columns)
        fact_indexes = {idx["name"] for idx in inspector.get_indexes("project_facts")}
        assert {"ix_project_facts_tenant_project"}.issubset(fact_indexes)
    finally:
        engine.dispose()

    command.downgrade(cfg, "base")
    engine = create_engine(url)
    try:
        remaining = set(inspect(engine).get_table_names())
        assert EXPECTED_TABLES.isdisjoint(remaining)
    finally:
        engine.dispose()
