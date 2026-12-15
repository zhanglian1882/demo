"""Neo4j 5 适配层。

只用参数化 Cypher，标签/关系类型走白名单；不做开放式图查询，符合"预置模板 + 受限 Cypher"的约束。
所有节点/关系都带 tenant_id，读写强制按租户过滤。
"""

from __future__ import annotations

from typing import Any

from compliance_core.graph.base import (
    GraphEdge,
    GraphHealth,
    GraphNode,
    sanitize_properties,
    validate_label,
    validate_rel_type,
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

    # ---- 节点 -----------------------------------------------------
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
            query, tenant_id=tenant_id, key=key, props=props, updated_at=_now_iso()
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

    def node_exists(self, *, tenant_id: str, label: str, key: str) -> bool:
        safe_label = validate_label(label)
        rows = self._run(
            f"MATCH (n:`{safe_label}` {{tenant_id: $tenant_id, node_key: $key}}) RETURN count(n) AS c",
            tenant_id=tenant_id,
            key=key,
        )
        return bool(rows and rows[0]["c"] > 0)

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

    # ---- 关系 -----------------------------------------------------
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
        query = (
            f"MATCH (a:`{safe_src}` {{tenant_id: $tenant_id, node_key: $src_key}}) "
            f"MATCH (b:`{safe_dst}` {{tenant_id: $tenant_id, node_key: $dst_key}}) "
            f"MERGE (a)-[r:`{safe_rel}`]->(b) "
            "SET r += $props, r.tenant_id = $tenant_id "
            "RETURN type(r) AS rel, properties(r) AS props"
        )
        rows = self._run(
            query,
            tenant_id=tenant_id,
            src_key=src_key,
            dst_key=dst_key,
            props=props,
        )
        if not rows:
            return None
        return GraphEdge(
            rel_type=safe_rel,
            src_label=safe_src,
            src_key=src_key,
            dst_label=safe_dst,
            dst_key=dst_key,
            properties=dict(rows[0]["props"] or {}),
        )

    def neighbors(self, *, tenant_id: str, label: str, key: str) -> list[GraphEdge]:
        safe_label = validate_label(label)
        edges: list[GraphEdge] = []
        outgoing = (
            f"MATCH (a:`{safe_label}` {{tenant_id: $tenant_id, node_key: $key}})-[r]->(b) "
            "WHERE b.tenant_id = $tenant_id "
            "RETURN type(r) AS rel, properties(r) AS props, labels(b)[0] AS other_label, b.node_key AS other_key "
            "LIMIT $limit"
        )
        incoming = (
            f"MATCH (a:`{safe_label}` {{tenant_id: $tenant_id, node_key: $key}})<-[r]-(b) "
            "WHERE b.tenant_id = $tenant_id "
            "RETURN type(r) AS rel, properties(r) AS props, labels(b)[0] AS other_label, b.node_key AS other_key "
            "LIMIT $limit"
        )
        for row in self._run(outgoing, tenant_id=tenant_id, key=key, limit=500):
            edges.append(
                GraphEdge(
                    rel_type=row["rel"],
                    src_label=safe_label,
                    src_key=key,
                    dst_label=row["other_label"] or "Unknown",
                    dst_key=row["other_key"] or "",
                    properties=dict(row["props"] or {}),
                )
            )
        for row in self._run(incoming, tenant_id=tenant_id, key=key, limit=500):
            edges.append(
                GraphEdge(
                    rel_type=row["rel"],
                    src_label=row["other_label"] or "Unknown",
                    src_key=row["other_key"] or "",
                    dst_label=safe_label,
                    dst_key=key,
                    properties=dict(row["props"] or {}),
                )
            )
        return edges

    def delete_node(self, *, tenant_id: str, label: str, key: str) -> bool:
        """删除单个节点及其相连关系（快照恢复前先清空旧属性）。"""
        safe_label = validate_label(label)
        rows = self._run(
            f"MATCH (n:`{safe_label}` {{tenant_id: $tenant_id, node_key: $key}}) "
            "DETACH DELETE n RETURN count(n) AS deleted",
            tenant_id=tenant_id,
            key=key,
        )
        return bool(rows and rows[0]["deleted"] > 0)

    # ---- 清理 -----------------------------------------------------
    def delete_tenant_nodes(self, *, tenant_id: str) -> int:
        """测试与运维辅助：按租户清理图数据。"""
        rows = self._run(
            "MATCH (n {tenant_id: $tenant_id}) DETACH DELETE n RETURN count(n) AS deleted",
            tenant_id=tenant_id,
        )
        return int(rows[0]["deleted"]) if rows else 0

    def delete_version_projection(
        self, *, tenant_id: str, document_id: str, version_no: int
    ) -> int:
        """删除某文档某一版本在图上投影出的全部节点与关系（重放前调用，保证幂等）。

        只删当前版本，保留历史版本节点，版本链才能通过 SUPERSEDES 表达。
        """
        rows = self._run(
            "MATCH (n {tenant_id: $tenant_id, document_id: $document_id, version_no: $version_no}) "
            "DETACH DELETE n RETURN count(n) AS deleted",
            tenant_id=tenant_id,
            document_id=document_id,
            version_no=int(version_no),
        )
        return int(rows[0]["deleted"]) if rows else 0


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")
