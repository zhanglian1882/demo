"""可观测性与 RLS 测试。

- `/metrics` 输出 Prometheus 文本、指标可随请求变化；
- traceId 透传；
- 告警规则文件结构；
- 迁移 0008 的 PostgreSQL 离线 DDL 包含 RLS 语句（真实 PG 环境不可用，仅做 DDL 校验）；
- SQLite 下 `apply_tenant_setting` 明确返回 False（不冒充 RLS 已验证）。
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest
import yaml
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect

from compliance_core.config import REPO_ROOT
from compliance_security.rls import apply_tenant_setting

pytestmark = pytest.mark.usefixtures("session_factory")


def _tenant(client: TestClient, slug: str = "tenant-a") -> str:
    response = client.post("/v1/tenants", json={"name": f"租户 {slug}", "slug": slug})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _alembic_config() -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "infra" / "migrations"))
    return cfg


def test_metrics_endpoint_and_trace_id(client: TestClient):
    tenant_id = _tenant(client)
    headers = {"X-Tenant-Id": tenant_id, "X-Actor-Id": "u-metrics"}

    response = client.get("/v1/projects", headers={**headers, "X-Trace-Id": "trace-unit-1"})
    assert response.headers["X-Trace-Id"] == "trace-unit-1"
    # 制造一个 4xx，验证错误计数指标会产生带标签的时间序列
    response = client.get("/v1/projects/not-exists", headers=headers)
    assert response.status_code == 404

    # 建项目 + 建任务，保证队列指标非空
    response = client.post("/v1/projects", json={"name": "指标项目"}, headers=headers)
    assert response.status_code == 201
    project_id = response.json()["id"]
    response = client.post(
        f"/v1/projects/{project_id}/jobs",
        json={"jobType": "system.noop", "payload": {"hello": "metrics"}},
        headers=headers,
    )
    assert response.status_code in (200, 201, 202), response.text

    response = client.get("/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    body = response.text
    for metric in (
        "http_requests_total",
        "http_request_duration_seconds_bucket",
        "job_queue_depth",
        "job_failures_total",
        "parse_duration_seconds_count",
        "citation_rejected_total",
        "graph_write_failures_total",
        "report_export_failures_total",
        "graph_available",
        "database_available",
    ):
        assert metric in body, f"缺少指标 {metric}"
    assert 'job_queue_depth{status="QUEUED"}' in body
    assert 'http_request_errors_total{method="GET",status="404"}' in body
    assert "database_available 1" in body
    # 未执行解析任务时直方图计数为 0，而不是伪造数据
    assert "parse_duration_seconds_count 0" in body


def test_trace_id_is_generated_and_audit_extended(client: TestClient):
    tenant_id = _tenant(client)
    headers = {"X-Tenant-Id": tenant_id, "X-Actor-Id": "u-audit"}
    response = client.post("/v1/projects", json={"name": "审计项目"}, headers=headers)
    assert response.status_code == 201
    trace_id = response.headers.get("X-Trace-Id")
    assert trace_id and len(trace_id) >= 16

    response = client.get("/v1/admin/audit-logs", params={"action": "project.created"}, headers=headers)
    assert response.status_code == 200
    rows = response.json()
    assert rows and rows[0]["action"] == "project.created"


def test_alerts_file_has_required_rules():
    path = REPO_ROOT / "infra" / "monitoring" / "alerts.yml"
    assert path.is_file(), "缺少告警规则文件 infra/monitoring/alerts.yml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    alerts = {rule["alert"] for group in data["groups"] for rule in group["rules"]}
    assert {
        "ComplianceJobBacklog",
        "ComplianceHttpErrorRateHigh",
        "ComplianceGraphUnavailable",
        "ComplianceReportExportFailures",
    }.issubset(alerts)
    for group in data["groups"]:
        assert group["rules"]


def test_rls_offline_postgresql_ddl(monkeypatch):
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+psycopg://compliance:compliance@127.0.0.1:5432/compliance_kg"
    )
    buffer = io.StringIO()
    cfg = _alembic_config()
    cfg.output_buffer = buffer
    command.upgrade(cfg, "head", sql=True)
    ddl = buffer.getvalue()

    tenant_tables = _load_tenant_tables()
    assert ddl.count("ENABLE ROW LEVEL SECURITY") == len(tenant_tables)
    assert ddl.count("FORCE ROW LEVEL SECURITY") == len(tenant_tables)
    assert ddl.count("CREATE POLICY tenant_isolation") == len(tenant_tables)
    assert "current_setting('app.tenant_id', true)" in ddl
    for table in tenant_tables[:5]:
        assert f"CREATE POLICY tenant_isolation ON {table}" in ddl


def _load_tenant_tables() -> tuple[str, ...]:
    import importlib.util

    path = REPO_ROOT / "infra" / "migrations" / "versions" / "0008_tenant_rls.py"
    spec = importlib.util.spec_from_file_location("migration_0008", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.TENANT_TABLES


def test_sqlite_migration_adds_parse_duration(tmp_path: Path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'rls.sqlite'}"
    monkeypatch.setenv("DATABASE_URL", url)
    command.upgrade(_alembic_config(), "head")
    from sqlalchemy import create_engine

    engine = create_engine(url)
    try:
        columns = {col["name"] for col in inspect(engine).get_columns("document_versions")}
        assert "parse_duration_ms" in columns
    finally:
        engine.dispose()


def test_rls_helper_is_noop_on_sqlite(session):
    assert apply_tenant_setting(session, "tenant-a") is False
