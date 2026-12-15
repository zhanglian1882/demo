"""图存储适配层。

Neo4j 是默认后端（生产图库）。`memory` 后端仅用于无 Docker 环境下跑通链路，
不是图数据库，接口返回的 backend 字段会如实标注 `memory`。
"""

from compliance_core.graph.base import (
    GraphEdge,
    GraphHealth,
    GraphNode,
    GraphStore,
    sanitize_properties,
    validate_label,
    validate_rel_type,
)
from compliance_core.graph.factory import build_graph_store, get_graph_store
from compliance_core.graph.memory import MemoryGraphStore
from compliance_core.graph.neo4j_store import Neo4jGraphStore

__all__ = [
    "GraphEdge",
    "GraphHealth",
    "GraphNode",
    "GraphStore",
    "MemoryGraphStore",
    "Neo4jGraphStore",
    "build_graph_store",
    "get_graph_store",
    "sanitize_properties",
    "validate_label",
    "validate_rel_type",
]
