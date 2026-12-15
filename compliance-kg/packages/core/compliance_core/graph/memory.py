"""内存图存储：仅用于无 Docker 环境的本地 UI 冒烟，不是图数据库。

显式命名为 backend="memory"，接口与页面都会标注，避免把桩实现当成 Neo4j 已验证。
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Any

from compliance_core.graph.base import (
    GraphHealth,
    GraphNode,
    sanitize_properties,
    validate_label,
)


class MemoryGraphStore:
    name = "memory"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._nodes: dict[tuple[str, str, str], dict[str, Any]] = {}

    def ping(self) -> GraphHealth:
        return GraphHealth(
            backend=self.name,
            available=True,
            detail="内存桩实现：不连接 Neo4j，仅用于本地冒烟，不能作为图库可用性证据",
        )

    def upsert_node(
        self,
        *,
        tenant_id: str,
        label: str,
        key: str,
        properties: dict[str, Any] | None = None,
    ) -> GraphNode:
        safe_label = validate_label(label)
        props = sanitize_properties(properties)
        with self._lock:
            self._nodes[(tenant_id, safe_label, key)] = {
                **props,
                "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            stored = dict(self._nodes[(tenant_id, safe_label, key)])
        stored.pop("updated_at", None)
        return GraphNode(tenant_id=tenant_id, label=safe_label, key=key, properties=stored)

    def list_nodes(
        self, *, tenant_id: str, label: str | None = None, limit: int = 50
    ) -> list[GraphNode]:
        safe_label = validate_label(label) if label else None
        with self._lock:
            items = [
                (lbl, key, dict(props))
                for (tid, lbl, key), props in self._nodes.items()
                if tid == tenant_id and (safe_label is None or lbl == safe_label)
            ]
        items.sort(key=lambda item: item[2].get("updated_at", ""), reverse=True)
        return [
            GraphNode(tenant_id=tenant_id, label=lbl, key=key, properties=props)
            for lbl, key, props in items[:limit]
        ]

    def close(self) -> None:
        with self._lock:
            self._nodes.clear()
