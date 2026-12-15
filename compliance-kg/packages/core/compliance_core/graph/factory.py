"""图存储工厂：按配置返回 Neo4j 或内存桩后端。"""

from __future__ import annotations

import os
from typing import Any

from compliance_core.graph.base import GraphStore
from compliance_core.graph.memory import MemoryGraphStore
from compliance_core.graph.neo4j_store import Neo4jGraphStore

_BACKENDS = {"neo4j": "neo4j", "memory": "memory"}


def build_graph_store(
    *,
    backend: str,
    neo4j_uri: str,
    neo4j_user: str,
    neo4j_password: str,
    neo4j_database: str = "neo4j",
    neo4j_timeout: float = 5.0,
    memory_graph_path: str | None = None,
) -> GraphStore:
    normalized = (backend or "neo4j").lower()
    if normalized == "memory":
        return MemoryGraphStore(memory_graph_path)
    if normalized != "neo4j":
        raise ValueError(f"未知图存储后端: {backend}（可选 {sorted(_BACKENDS)}）")
    return Neo4jGraphStore(
        uri=neo4j_uri,
        user=neo4j_user,
        password=neo4j_password,
        database=neo4j_database,
        timeout=neo4j_timeout,
    )


def get_graph_store(settings: Any) -> GraphStore:
    """基于 Settings 构建图存储（调用方负责生命周期缓存）。"""
    return build_graph_store(
        backend=settings.graph_backend,
        neo4j_uri=settings.neo4j_uri,
        neo4j_user=settings.neo4j_user,
        neo4j_password=settings.neo4j_password,
        neo4j_database=settings.neo4j_database,
        neo4j_timeout=settings.neo4j_timeout,
        memory_graph_path=getattr(settings, "memory_graph_path", None),
    )


def graph_backend_from_env(default: str = "neo4j") -> str:
    return os.environ.get("GRAPH_BACKEND", default).strip() or default
