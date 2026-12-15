"""测试公共夹具。

数据库策略：
- 生产正本是 PostgreSQL 16（Compose 提供），但当前 CI/本地环境没有 Docker，
  因此测试统一用 SQLite 走同一套 ORM 模型与仓储代码；
- 迁移脚本另有离线 PostgreSQL DDL 断言（tests/integration/test_migrations.py），
  保证 PG 方言下 DDL 可生成；
- Neo4j 集成测试在缺少 NEO4J_TEST_URI 时跳过，并打印跳过原因。

注意：SQLite 只用于测试，所有租户隔离逻辑位于应用层（仓储），与数据库无关。
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

_TMP_DIR = Path(tempfile.mkdtemp(prefix="compliance-kg-tests-"))
_TEST_DB = _TMP_DIR / "test.db"

# 必须在导入 app.main / compliance_core.config 前设置，避免读到真实环境变量
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB}"
os.environ["GRAPH_BACKEND"] = "memory"
os.environ["OBJECT_STORE_BACKEND"] = "local"
os.environ["LOCAL_STORAGE_ROOT"] = str(_TMP_DIR / "objects")
os.environ["EXPORT_ROOT"] = str(_TMP_DIR / "exports")
os.environ["MEMORY_GRAPH_PATH"] = str(_TMP_DIR / "memory-graph.json")

from compliance_core.config import REPO_ROOT, get_settings  # noqa: E402
from compliance_core.db import create_db_engine, create_session_factory  # noqa: E402
from compliance_core.models import Base  # noqa: E402

get_settings.cache_clear()

AUDIT_PACK_DIR = REPO_ROOT / "domain-packs" / "audit"
SAMPLES_DIR = REPO_ROOT / "samples"


@pytest.fixture(scope="session")
def engine():
    eng = create_db_engine(os.environ["DATABASE_URL"])
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture()
def session_factory(engine):
    """每个用例重置 schema 与图桩文件，保证用例间无数据串扰。"""
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    graph_file = Path(os.environ["MEMORY_GRAPH_PATH"])
    if graph_file.is_file():
        graph_file.unlink()
    return create_session_factory(engine)


@pytest.fixture()
def session(session_factory):
    s = session_factory()
    try:
        yield s
    finally:
        s.rollback()
        s.close()


@pytest.fixture()
def client(session_factory):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture()
def audit_pack_dir() -> Path:
    return AUDIT_PACK_DIR


@pytest.fixture()
def sample_pdf() -> Path:
    return SAMPLES_DIR / "工程采购管理办法-样例.pdf"


@pytest.fixture()
def sample_docx() -> Path:
    return SAMPLES_DIR / "工程采购管理办法-样例.docx"


@pytest.fixture()
def sample_v2_pdf() -> Path:
    return SAMPLES_DIR / "工程采购管理办法-样例-v2.pdf"


@pytest.fixture()
def app_graph(client):
    """复用 API 进程内的图存储，保证 Worker 写入与接口读取落在同一个后端。"""
    return client.app.state.graph


@pytest.fixture()
def app_store(client):
    return client.app.state.object_store
