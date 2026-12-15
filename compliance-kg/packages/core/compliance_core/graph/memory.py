"""内存图存储：仅用于无 Docker 环境的本地链路冒烟，不是图数据库。

显式命名为 backend="memory"，接口与页面都会标注，避免把桩实现当成 Neo4j 已验证。
支持节点、关系、邻居查询与按文档清理，语义与 Neo4j 适配层保持一致。
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from compliance_core.graph.base import (
    GraphEdge,
    GraphHealth,
    GraphNode,
    sanitize_properties,
    validate_label,
    validate_rel_type,
)


class MemoryGraphStore:
    name = "memory"

    def __init__(self, path: str | Path | None = None) -> None:
        self._lock = threading.Lock()
        # (tenant_id, label, key) -> properties
        self._nodes: dict[tuple[str, str, str], dict[str, Any]] = {}
        # (tenant_id, rel_type, src_label, src_key, dst_label, dst_key) -> properties
        self._edges: dict[tuple[str, str, str, str, str, str], dict[str, Any]] = {}
        # 可选：把桩数据落成一个 JSON 文件，让 API 与 Worker 两个进程看到同一份图。
        # 这不是图数据库，只是本地开发便利；生产必须用 Neo4j。
        self.path = Path(path) if path else None
        self._mtime: float | None = None
        self._load()

    def _load(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        try:
            self._mtime = self.path.stat().st_mtime
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return
        for item in payload.get("nodes", []):
            self._nodes[(item["tenant_id"], item["label"], item["key"])] = dict(
                item.get("properties", {})
            )
        for item in payload.get("edges", []):
            self._edges[
                (
                    item["tenant_id"],
                    item["rel_type"],
                    item["src_label"],
                    item["src_key"],
                    item["dst_label"],
                    item["dst_key"],
                )
            ] = dict(item.get("properties", {}))

    def _maybe_reload(self) -> None:
        """另一个进程（Worker）改写了桩文件时重新加载，保证跨进程可读。

        仅用于本地开发桩；真实图库（Neo4j）由服务端保证一致性。
        """
        if self.path is None:
            return
        try:
            mtime = self.path.stat().st_mtime
        except FileNotFoundError:
            return
        if self._mtime is not None and mtime <= self._mtime:
            return
        with self._lock:
            self._nodes.clear()
            self._edges.clear()
            self._load()

    def _persist(self) -> None:
        if self.path is None:
            return
        payload = {
            "nodes": [
                {"tenant_id": tid, "label": label, "key": key, "properties": props}
                for (tid, label, key), props in self._nodes.items()
            ],
            "edges": [
                {
                    "tenant_id": tid,
                    "rel_type": rel,
                    "src_label": src_label,
                    "src_key": src_key,
                    "dst_label": dst_label,
                    "dst_key": dst_key,
                    "properties": props,
                }
                for (tid, rel, src_label, src_key, dst_label, dst_key), props in self._edges.items()
            ],
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)
        self._mtime = self.path.stat().st_mtime

    def ping(self) -> GraphHealth:
        suffix = f"；数据文件 {self.path}" if self.path else "；数据仅存在于当前进程内存"
        return GraphHealth(
            backend=self.name,
            available=True,
            detail=(
                "内存桩实现（文件持久化，非图数据库）：不连接 Neo4j，仅用于本地冒烟，"
                "不能作为图库可用性证据" + suffix
            ),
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
            stored = self._nodes.setdefault((tenant_id, safe_label, key), {})
            stored.update(props)
            stored["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            snapshot = {k: v for k, v in stored.items() if k != "updated_at"}
            self._persist()
        return GraphNode(tenant_id=tenant_id, label=safe_label, key=key, properties=snapshot)

    def node_exists(self, *, tenant_id: str, label: str, key: str) -> bool:
        self._maybe_reload()
        safe_label = validate_label(label)
        with self._lock:
            return (tenant_id, safe_label, key) in self._nodes

    def upsert_edge(
        self,
        *,
        tenant_id: str,
        rel_type: str,
        src_label: str,
        src_key: str,
        dst_label: str,
        dst_key: str,
        properties: dict[str, Any] | None = None,
    ) -> GraphEdge | None:
        safe_rel = validate_rel_type(rel_type)
        safe_src = validate_label(src_label)
        safe_dst = validate_label(dst_label)
        props = sanitize_properties(properties)
        with self._lock:
            if (tenant_id, safe_src, src_key) not in self._nodes:
                return None
            if (tenant_id, safe_dst, dst_key) not in self._nodes:
                return None
            edge_key = (tenant_id, safe_rel, safe_src, src_key, safe_dst, dst_key)
            stored = self._edges.setdefault(edge_key, {})
            stored.update(props)
            snapshot = dict(stored)
            self._persist()
        return GraphEdge(
            rel_type=safe_rel,
            src_label=safe_src,
            src_key=src_key,
            dst_label=safe_dst,
            dst_key=dst_key,
            properties=snapshot,
        )

    def neighbors(self, *, tenant_id: str, label: str, key: str) -> list[GraphEdge]:
        self._maybe_reload()
        safe_label = validate_label(label)
        with self._lock:
            items = [
                (edge_key, dict(props))
                for edge_key, props in self._edges.items()
                if edge_key[0] == tenant_id
                and (
                    (edge_key[2] == safe_label and edge_key[3] == key)
                    or (edge_key[4] == safe_label and edge_key[5] == key)
                )
            ]
        edges: list[GraphEdge] = []
        for (tid, rel, src_label, src_key, dst_label, dst_key), props in items:
            edges.append(
                GraphEdge(
                    rel_type=rel,
                    src_label=src_label,
                    src_key=src_key,
                    dst_label=dst_label,
                    dst_key=dst_key,
                    properties=props,
                )
            )
        return edges

    def list_nodes(
        self, *, tenant_id: str, label: str | None = None, limit: int = 50
    ) -> list[GraphNode]:
        self._maybe_reload()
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

    def delete_node(self, *, tenant_id: str, label: str, key: str) -> bool:
        """删除单个节点及其相连关系（快照恢复前先清空旧属性）。"""
        safe_label = validate_label(label)
        with self._lock:
            existed = self._nodes.pop((tenant_id, safe_label, key), None) is not None
            stale_edges = [
                edge_key
                for edge_key in self._edges
                if edge_key[0] == tenant_id
                and (
                    (edge_key[2] == safe_label and edge_key[3] == key)
                    or (edge_key[4] == safe_label and edge_key[5] == key)
                )
            ]
            for edge_key in stale_edges:
                self._edges.pop(edge_key, None)
            if existed or stale_edges:
                self._persist()
        return existed

    def delete_version_projection(
        self, *, tenant_id: str, document_id: str, version_no: int
    ) -> int:
        with self._lock:
            removed = [
                key
                for key, props in self._nodes.items()
                if key[0] == tenant_id
                and props.get("document_id") == document_id
                and int(props.get("version_no", -1)) == int(version_no)
            ]
            for key in removed:
                self._nodes.pop(key, None)
            removed_set = {(key[1], key[2]) for key in removed}
            stale_edges = [
                edge_key
                for edge_key in self._edges
                if edge_key[0] == tenant_id
                and (
                    (edge_key[2], edge_key[3]) in removed_set
                    or (edge_key[4], edge_key[5]) in removed_set
                )
            ]
            for edge_key in stale_edges:
                self._edges.pop(edge_key, None)
            if removed:
                self._persist()
        return len(removed)

    def close(self) -> None:
        with self._lock:
            self._nodes.clear()
            self._edges.clear()
