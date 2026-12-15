"""Neo4j 读写集成测试。

依赖真实 Neo4j 5 服务。当前执行环境没有 Docker、没有 Java，也没有可用的 Neo4j 实例，
因此默认跳过；设置 NEO4J_TEST_URI / NEO4J_TEST_USER / NEO4J_TEST_PASSWORD 后即可运行，
例如在 infra/compose 服务启动后：

    NEO4J_TEST_URI=bolt://127.0.0.1:7687 NEO4J_TEST_PASSWORD=compliance-kg \
        pytest tests/integration/test_neo4j_graph.py -v

跳过的原因会打印在 pytest 摘要中，不会假装测试通过。
"""

from __future__ import annotations

import os
import uuid

import pytest

from compliance_core.graph import Neo4jGraphStore

pytestmark = pytest.mark.integration

NEO4J_TEST_URI = os.environ.get("NEO4J_TEST_URI")
SKIP_REASON = (
    "未检测到 NEO4J_TEST_URI：本次执行环境无 Docker、无 Java，无法启动 Neo4j 5 实例；"
    "该用例需要真实图库，故跳过（不代表图库读写已验证）"
)


def _store() -> Neo4jGraphStore:
    return Neo4jGraphStore(
        uri=NEO4J_TEST_URI or "",
        user=os.environ.get("NEO4J_TEST_USER", "neo4j"),
        password=os.environ.get("NEO4J_TEST_PASSWORD", "compliance-kg"),
        database=os.environ.get("NEO4J_TEST_DATABASE", "neo4j"),
    )


@pytest.fixture()
def store():
    s = _store()
    yield s
    s.close()


@pytest.fixture()
def tenant_ids():
    created = [f"test-tenant-{uuid.uuid4()}", f"test-tenant-{uuid.uuid4()}"]
    yield created
    s = _store()
    try:
        for tenant in created:
            s.delete_tenant_nodes(tenant_id=tenant)
    finally:
        s.close()


@pytest.mark.skipif(NEO4J_TEST_URI is None, reason=SKIP_REASON)
def test_connectivity(store: Neo4jGraphStore):
    health = store.ping()
    assert health.available is True, health.detail
    assert health.backend == "neo4j"


@pytest.mark.skipif(NEO4J_TEST_URI is None, reason=SKIP_REASON)
def test_upsert_and_read_node(store: Neo4jGraphStore, tenant_ids: list[str]):
    tenant = tenant_ids[0]
    node = store.upsert_node(
        tenant_id=tenant,
        label="AuditClause",
        key="clause-001",
        properties={"title": "示例条款", "version": "0.1.0"},
    )
    assert node.key == "clause-001"
    assert node.label == "AuditClause"

    nodes = store.list_nodes(tenant_id=tenant, label="AuditClause")
    assert len(nodes) == 1
    assert nodes[0].properties["title"] == "示例条款"


@pytest.mark.skipif(NEO4J_TEST_URI is None, reason=SKIP_REASON)
def test_graph_tenant_isolation(store: Neo4jGraphStore, tenant_ids: list[str]):
    tenant_a, tenant_b = tenant_ids
    store.upsert_node(tenant_id=tenant_a, label="AuditClause", key="a-1", properties={})
    store.upsert_node(tenant_id=tenant_b, label="AuditClause", key="b-1", properties={})

    nodes_a = store.list_nodes(tenant_id=tenant_a)
    nodes_b = store.list_nodes(tenant_id=tenant_b)
    assert [n.key for n in nodes_a] == ["a-1"]
    assert [n.key for n in nodes_b] == ["b-1"]


@pytest.mark.skipif(NEO4J_TEST_URI is None, reason=SKIP_REASON)
def test_invalid_label_is_rejected(store: Neo4jGraphStore, tenant_ids: list[str]):
    with pytest.raises(ValueError):
        store.upsert_node(
            tenant_id=tenant_ids[0], label="Bad Label) DETACH DELETE n //", key="x"
        )
