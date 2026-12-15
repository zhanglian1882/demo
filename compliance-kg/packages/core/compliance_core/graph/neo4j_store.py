"""Neo4j 5 适配层（最小实现）。

只用参数化 Cypher，标签走白名单；不做开放式图查询，符合"预置模板 + 受限 Cypher"的约束。
"""

from __future__ import annotations

from typing import Any

from compliance_core.graph.base import (
    GraphHealth,
    GraphNode,
    sanitize_properties,
    validate_label,
)


class Neo4jGraphStore:
    name = "neo4j"

    def __init__(
        self,
        *,
        uri: str,
        user: str,
        password: str,
        database: str = "neo4j",
        timeout: float = 5.0,
    ) -> None:
        self.uri = uri
        self.user = user
        self.password = password
        self.database = database
        self.timeout = timeout
        self._driver = None

    # ---- 连接管理 -------------------------------------------------
    def _get_driver(self):
        if self._driver is None:
            from neo4j import GraphDatabase  # 延迟导入，无驱动/无服务时不影响其他路径

            self._driver = GraphDatabase.driver(
                self.uri,
                auth=(self.user, self.password),
                connection_timeout=self.timeout,
            )
        return self._driver

    def close(self) -> None:
        if self._driver is not None:
            self._driver.close()
            self._driver = None

    def _run(self, query: str, **params: Any):
        driver = self._get_driver()
        with driver.session(database=self.database) as session:
            return list(session.run(query, **params))

    # ---- 健康检查 -------------------------------------------------
    def ping(self) -> GraphHealth:
        try:
            driver = self._get_driver()
            driver.verify_connectivity()
            rows = self._run("RETURN 1 AS ok")
            if rows and rows[0]["ok"] == 1:
                return GraphHealth(
                    backend=self.name, available=True, detail=f"{self.uri} 连接正常"
                )
            return GraphHealth(
                backend=self.name, available=False, detail="连通性验证返回异常结果"
            )
        except Exception as exc:  # pragma: no cover - 依赖外部服务
            return GraphHealth(
                backend=self.name,
                available=False,
                detail=f"{self.uri} 不可用：{type(exc).__name__}: {exc}",
            )

    # ---- 最小读写 -------------------------------------------------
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
        query = (
            f"MERGE (n:`{safe_label}` {{tenant_id: $tenant_id, node_key: $key}}) "
            "SET n += $props, n.updated_at = $updated_at "
            "RETURN n.tenant_id AS tenant_id, n.node_key AS node_key, properties(n) AS props"
        )
        rows = self._run(
            query,
            tenant_id=tenant_id,
            key=key,
            props=props,
            updated_at=_now_iso(),
        )
        if not rows:
            raise RuntimeError("Neo4j 写入未返回节点")
        row = rows[0]
        stored = {
            k: v for k, v in dict(row["props"]).items() if k not in {"tenant_id", "node_key"}
        }
        return GraphNode(
            tenant_id=row["tenant_id"], label=safe_label, key=row["node_key"], properties=stored
        )

    def list_nodes(
        self, *, tenant_id: str, label: str | None = None, limit: int = 50
    ) -> list[GraphNode]:
        safe_label = validate_label(label) if label else None
        if safe_label:
            query = (
                f"MATCH (n:`{safe_label}` {{tenant_id: $tenant_id}}) "
                "RETURN n AS node ORDER BY n.updated_at DESC LIMIT $limit"
            )
        else:
            query = (
                "MATCH (n {tenant_id: $tenant_id}) "
                "RETURN n AS node ORDER BY n.updated_at DESC LIMIT $limit"
            )
        rows = self._run(query, tenant_id=tenant_id, limit=int(limit))
        nodes: list[GraphNode] = []
        for row in rows:
            node = row["node"]
            props = dict(node)
            tenant = props.pop("tenant_id", tenant_id)
            key = props.pop("node_key", "")
            labels = [lbl for lbl in node.labels if lbl != "Node"]
            nodes.append(
                GraphNode(
                    tenant_id=tenant,
                    label=labels[0] if labels else "Unknown",
                    key=key,
                    properties=props,
                )
            )
        return nodes

    def delete_tenant_nodes(self, *, tenant_id: str) -> int:
        """测试与运维辅助：按租户清理图数据。"""
        rows = self._run(
            "MATCH (n {tenant_id: $tenant_id}) DETACH DELETE n RETURN count(n) AS deleted",
            tenant_id=tenant_id,
        )
        return int(rows[0]["deleted"]) if rows else 0


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")
