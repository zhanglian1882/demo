"""图谱投影：把正本（文档/版本/条款/实体）投影为可重建的图视图。

节点：
- Document：一份文档的一个版本，key = `{documentId}:v{versionNo}`
- Clause：条款，key = clauseId，带 document_id / clause_no / level / path / page
- Entity：抽取到的实体，key = `{documentId}:{entityType}:{normalizedValue}`

关系：
- Document -CONTAINS-> Clause（仅顶级条款）
- Clause -CONTAINS-> Clause（父子条款）
- Clause -MENTIONS-> Entity
- Document(新版本) -SUPERSEDES-> Document(旧版本)，旧版本节点存在时才写

所有节点/关系都带 tenant_id，且节点额外带 document_id，用于"整份文档投影重建"。
图谱是派生视图：重新解析前先按 document_id 清理，再从正本重放。
"""

from __future__ import annotations

from typing import Any, Iterable

from compliance_core.graph import GraphStore
from compliance_knowledge.extraction import EntityHit, FusedTriple

DOCUMENT_LABEL = "Document"
CLAUSE_LABEL = "Clause"
ENTITY_LABEL = "Entity"


def document_node_key(document_id: str, version_no: int) -> str:
    return f"{document_id}:v{version_no}"


def project_document(
    graph: GraphStore,
    *,
    tenant_id: str,
    document: Any,
    version: Any,
    clauses: Iterable[Any],
    entities: Iterable[EntityHit],
    fused_triples: Iterable[FusedTriple] | None = None,
) -> dict[str, Any]:
    """重放一份文档的图投影，返回写入统计。失败时异常向上抛，由 Worker 标 FAILED。"""
    clause_list = list(clauses)
    entity_list = list(entities)

    removed = graph.delete_version_projection(
        tenant_id=tenant_id, document_id=document.id, version_no=version.version_no
    )

    doc_key = document_node_key(document.id, version.version_no)
    graph.upsert_node(
        tenant_id=tenant_id,
        label=DOCUMENT_LABEL,
        key=doc_key,
        properties={
            "document_id": document.id,
            "project_id": document.project_id,
            "version_no": version.version_no,
            "title": document.title,
            "doc_type": document.doc_type,
            "parse_status": version.parse_status,
            "page_count": version.page_count or 0,
            "clause_count": len(clause_list),
        },
    )

    node_count = 1
    for clause in clause_list:
        graph.upsert_node(
            tenant_id=tenant_id,
            label=CLAUSE_LABEL,
            key=clause.id,
            properties={
                "document_id": document.id,
                "version_no": version.version_no,
                "clause_no": clause.clause_no,
                "clause_type": clause.clause_type,
                "level": clause.level,
                "path": clause.path,
                "page": clause.page or 0,
                "excerpt": (clause.content or "")[:160],
            },
        )
        node_count += 1

    edge_count = 0
    parent_by_id = {clause.id: clause.parent_id for clause in clause_list}
    for clause in clause_list:
        parent_id = parent_by_id.get(clause.id)
        if parent_id:
            edge = graph.upsert_edge(
                tenant_id=tenant_id,
                rel_type="CONTAINS",
                src_label=CLAUSE_LABEL,
                src_key=parent_id,
                dst_label=CLAUSE_LABEL,
                dst_key=clause.id,
            )
        else:
            edge = graph.upsert_edge(
                tenant_id=tenant_id,
                rel_type="CONTAINS",
                src_label=DOCUMENT_LABEL,
                src_key=doc_key,
                dst_label=CLAUSE_LABEL,
                dst_key=clause.id,
            )
        if edge is not None:
            edge_count += 1

    # 实体去重：同一条款内同一实体只写一次，属性里记出现次数
    per_clause_entity: dict[tuple[str, str, str], dict[str, Any]] = {}
    for hit in entity_list:
        key = (hit.clause_id, hit.entity_type, hit.normalized_value)
        bucket = per_clause_entity.setdefault(
            key, {"count": 0, "value": hit.value, "pages": set()}
        )
        bucket["count"] = int(bucket["count"]) + 1
        pages: set = bucket["pages"]
        if hit.page:
            pages.add(hit.page)

    for (clause_id, entity_type, normalized), info in per_clause_entity.items():
        entity_key = f"{document.id}:v{version.version_no}:{entity_type}:{normalized}"
        graph.upsert_node(
            tenant_id=tenant_id,
            label=ENTITY_LABEL,
            key=entity_key,
            properties={
                "document_id": document.id,
                "version_no": version.version_no,
                "entity_type": entity_type,
                "value": info["value"],
                "normalized_value": normalized,
                "page": min(info["pages"]) if info["pages"] else 0,
            },
        )
        node_count += 1
        edge = graph.upsert_edge(
            tenant_id=tenant_id,
            rel_type="MENTIONS",
            src_label=CLAUSE_LABEL,
            src_key=clause_id,
            dst_label=ENTITY_LABEL,
            dst_key=entity_key,
            properties={"count": int(info["count"])},
        )
        if edge is not None:
            edge_count += 1

    supersedes = False
    previous_version_id = getattr(version, "supersedes_version_id", None)
    if previous_version_id and version.version_no > 1:
        previous_key = document_node_key(document.id, version.version_no - 1)
        if graph.node_exists(tenant_id=tenant_id, label=DOCUMENT_LABEL, key=previous_key):
            edge = graph.upsert_edge(
                tenant_id=tenant_id,
                rel_type="SUPERSEDES",
                src_label=DOCUMENT_LABEL,
                src_key=doc_key,
                dst_label=DOCUMENT_LABEL,
                dst_key=previous_key,
                properties={"from_version": version.version_no - 1, "to_version": version.version_no},
            )
            supersedes = edge is not None
            if supersedes:
                edge_count += 1

    return {
        "graphBackend": graph.name,
        "documentKey": doc_key,
        "removedBeforeReplay": removed,
        "nodes": node_count,
        "edges": edge_count,
        "entityNodes": len(per_clause_entity),
        "supersedes": supersedes,
        "fusedTripleCount": len(list(fused_triples)) if fused_triples is not None else 0,
    }


def subgraph(
    graph: GraphStore,
    *,
    tenant_id: str,
    root_label: str,
    root_key: str,
    depth: int = 3,
    max_nodes: int = 300,
) -> dict[str, Any]:
    """从指定节点做 BFS 展开，返回 {nodes, edges, truncated}。

    关系方向保留原始边方向，便于前端画箭头；图库不可用时异常向上抛。
    """
    nodes: dict[tuple[str, str], dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    root_exists = graph.node_exists(tenant_id=tenant_id, label=root_label, key=root_key)
    if not root_exists:
        return {"nodes": [], "edges": [], "truncated": False, "missingRoot": True}

    frontier: list[tuple[str, str]] = [(root_label, root_key)]
    seen_edges: set[tuple[str, str, str, str, str]] = set()
    truncated = False

    for _ in range(max(1, depth)):
        next_frontier: list[tuple[str, str]] = []
        for label, key in frontier:
            for edge in graph.neighbors(tenant_id=tenant_id, label=label, key=key):
                edge_key = (
                    edge.rel_type,
                    edge.src_label,
                    edge.src_key,
                    edge.dst_label,
                    edge.dst_key,
                )
                if edge_key not in seen_edges:
                    seen_edges.add(edge_key)
                    edges.append(edge.to_dict())
                # SUPERSEDES 只展示上一版本节点本身，不再展开它的条款，
                # 否则子图会把所有历史版本的条款混在一起，无法区分"当前版本"
                expandable = edge.rel_type != "SUPERSEDES"
                for node_label, node_key in (
                    (edge.src_label, edge.src_key),
                    (edge.dst_label, edge.dst_key),
                ):
                    if (node_label, node_key) in nodes:
                        continue
                    if len(nodes) >= max_nodes:
                        truncated = True
                        continue
                    nodes[(node_label, node_key)] = {"label": node_label, "key": node_key}
                    if expandable:
                        next_frontier.append((node_label, node_key))
        if not next_frontier:
            break
        frontier = next_frontier

    # 补齐节点属性（取该标签下的节点列表做匹配，规模受 max_nodes 限制）
    details: dict[tuple[str, str], dict[str, Any]] = {}
    for label in {label for label, _ in nodes}:
        for node in graph.list_nodes(tenant_id=tenant_id, label=label, limit=max_nodes):
            details[(node.label, node.key)] = node.properties

    node_list: list[dict[str, Any]] = []
    for (label, key), base in nodes.items():
        props = details.get((label, key))
        if props is None:
            continue
        node_list.append(
            {
                "label": label,
                "key": key,
                "properties": props,
            }
        )

    return {
        "nodes": node_list,
        "edges": edges,
        "truncated": truncated,
        "missingRoot": False,
    }
