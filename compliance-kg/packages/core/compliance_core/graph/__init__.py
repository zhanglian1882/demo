"""图存储适配层。

第一阶段只要求两件事：
1. 连通性检查（证明图库可用）；
2. 最小写入 / 读取接口（证明写入路径通）。

Neo4j 是默认后端（生产图库）。`memory` 后端仅用于无 Docker 环境下跑通 Web 冒烟页，
不是图数据库，接口返回的 backend 字段会如实标注 `memory`，前端页面同时给出提示。
"""

from compliance_core.graph.base import GraphHealth, GraphNode, GraphStore, validate_label
from compliance_core.graph.factory import build_graph_store, get_graph_store
from compliance_core.graph.memory import MemoryGraphStore
from compliance_core.graph.neo4j_store import Neo4jGraphStore

__all__ = [
    "GraphHealth",
    "GraphNode",
    "GraphStore",
    "MemoryGraphStore",
    "Neo4jGraphStore",
    "build_graph_store",
    "get_graph_store",
    "validate_label",
]
