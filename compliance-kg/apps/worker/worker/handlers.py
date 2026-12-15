"""Worker 任务处理器注册表。

第一阶段只注册两个处理器：
- noop：连通性与状态机验证；
- graph.smoke：向图库写入示例节点并读回，验证图库读写路径（第二个阶段起由真实构建/筛查任务替换）。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from compliance_core.graph import GraphStore
from compliance_core.models import Job


@dataclass
class JobContext:
    session: Session
    job: Job
    graph: GraphStore


Handler = Callable[[JobContext], dict[str, Any]]


def handle_noop(ctx: JobContext) -> dict[str, Any]:
    """空任务（system.noop）：回显 payload，用于验证队列与状态机。"""
    return {"handled": "noop", "echo": ctx.job.payload}


def handle_graph_smoke(ctx: JobContext) -> dict[str, Any]:
    """图库读写冒烟：MERGE 一个节点后按租户读回。"""
    job = ctx.job
    payload = job.payload or {}
    label = str(payload.get("label") or "AuditClause")
    key = str(payload.get("key") or f"smoke-{job.id[:8]}")
    properties = payload.get("properties") or {
        "name": "示例条款",
        "source": "worker.graph.smoke",
    }
    node = ctx.graph.upsert_node(
        tenant_id=job.tenant_id, label=label, key=key, properties=properties
    )
    nodes = ctx.graph.list_nodes(tenant_id=job.tenant_id, label=label, limit=10)
    return {
        "graphBackend": ctx.graph.name,
        "written": node.to_dict(),
        "readBackCount": len(nodes),
        "nodes": [n.to_dict() for n in nodes],
    }


HANDLERS: dict[str, Handler] = {
    "system.noop": handle_noop,
    "graph.smoke": handle_graph_smoke,
}
