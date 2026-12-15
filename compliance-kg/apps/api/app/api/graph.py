"""图存储接口：连通性检查 + 最小写入/读取。

用途明确：证明图库写入与读取路径可用，不做图谱查询语言开放。
所有节点都带 tenant_id 属性，读取强制按租户过滤。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.deps import TenantContext, get_graph, get_session, require_tenant
from app.errors import ApiError
from app.schemas import (
    GraphEdgeItem,
    GraphNodeIn,
    GraphNodeItem,
    GraphNodeOut,
    SubgraphOut,
)
from compliance_core.graph import GraphHealth, GraphStore
from compliance_core.repositories import ClauseRepository, DocumentRepository, DocumentVersionRepository
from compliance_knowledge.projection import (
    CLAUSE_LABEL,
    DOCUMENT_LABEL,
    document_node_key,
)

router = APIRouter(prefix="/v1/graph", tags=["graph"])


@router.get("/health", summary="图库连通性（返回后端真实类型与错误原因）")
def graph_health(graph: GraphStore = Depends(get_graph)) -> dict:
    health: GraphHealth = graph.ping()
    return health.to_dict()


@router.post(
    "/nodes",
    status_code=status.HTTP_201_CREATED,
    response_model=GraphNodeOut,
    summary="写入/更新一个示例节点（MERGE，幂等）",
)
def upsert_node(
    payload: GraphNodeIn,
    ctx: TenantContext = Depends(require_tenant),
    graph: GraphStore = Depends(get_graph),
) -> GraphNodeOut:
    try:
        node = graph.upsert_node(
            tenant_id=ctx.tenant_id,
            label=payload.label,
            key=payload.key,
            properties=payload.properties,
        )
    except ValueError as exc:
        raise ApiError(400, "INVALID_GRAPH_INPUT", str(exc)) from exc
    except Exception as exc:  # 图库不可用
        raise ApiError(503, "GRAPH_UNAVAILABLE", f"图库写入失败: {type(exc).__name__}: {exc}") from exc
    return GraphNodeOut.model_validate(node.to_dict())


@router.get("/nodes", response_model=list[GraphNodeOut], summary="按租户读取节点")
def list_nodes(
    label: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=20, ge=1, le=100),
    ctx: TenantContext = Depends(require_tenant),
    graph: GraphStore = Depends(get_graph),
) -> list[GraphNodeOut]:
    try:
        nodes = graph.list_nodes(tenant_id=ctx.tenant_id, label=label, limit=limit)
    except ValueError as exc:
        raise ApiError(400, "INVALID_GRAPH_INPUT", str(exc)) from exc
    except Exception as exc:
        raise ApiError(503, "GRAPH_UNAVAILABLE", f"图库读取失败: {type(exc).__name__}: {exc}") from exc
    return [GraphNodeOut.model_validate(n.to_dict()) for n in nodes]


def _run_subgraph(
    graph: GraphStore,
    *,
    tenant_id: str,
    label: str,
    key: str,
    depth: int,
) -> SubgraphOut:
    from compliance_knowledge.projection import subgraph as build_subgraph

    try:
        result = build_subgraph(
            graph, tenant_id=tenant_id, root_label=label, root_key=key, depth=depth
        )
    except Exception as exc:
        raise ApiError(
            503, "GRAPH_UNAVAILABLE", f"子图查询失败: {type(exc).__name__}: {exc}"
        ) from exc
    if result.get("missingRoot"):
        raise ApiError(
            404,
            "GRAPH_PROJECTION_MISSING",
            "图库中尚无该对象的投影（可能解析未成功或使用了新的图库后端）",
        )
    return SubgraphOut(
        nodes=[GraphNodeItem.model_validate(n) for n in result["nodes"]],
        edges=[GraphEdgeItem.model_validate(e) for e in result["edges"]],
        truncated=bool(result.get("truncated")),
        backend=graph.name,
        root={"label": label, "key": key},
    )


@router.get(
    "/documents/{document_id}/subgraph",
    response_model=SubgraphOut,
    summary="按文档查询子图（Document -CONTAINS-> Clause -MENTIONS-> Entity）",
)
def document_subgraph(
    document_id: str,
    depth: int = Query(default=3, ge=1, le=4),
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
    graph: GraphStore = Depends(get_graph),
) -> SubgraphOut:
    document = DocumentRepository(session, ctx.tenant_id).get(document_id)
    if document is None:
        raise ApiError(404, "DOCUMENT_NOT_FOUND", "文档不存在")
    if not document.current_version_id:
        raise ApiError(409, "DOCUMENT_NOT_PARSED", "文档尚无成功解析的版本")
    version = DocumentVersionRepository(session, ctx.tenant_id).get(document.current_version_id)
    if version is None:
        raise ApiError(409, "DOCUMENT_NOT_PARSED", "文档当前版本不存在")
    return _run_subgraph(
        graph,
        tenant_id=ctx.tenant_id,
        label=DOCUMENT_LABEL,
        key=document_node_key(document.id, version.version_no),
        depth=depth,
    )


@router.get(
    "/clauses/{clause_id}/subgraph",
    response_model=SubgraphOut,
    summary="按条款查询子图（父条款 / 子条款 / 实体）",
)
def clause_subgraph(
    clause_id: str,
    depth: int = Query(default=2, ge=1, le=4),
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
    graph: GraphStore = Depends(get_graph),
) -> SubgraphOut:
    clause = ClauseRepository(session, ctx.tenant_id).get(clause_id)
    if clause is None:
        raise ApiError(404, "CLAUSE_NOT_FOUND", "条款不存在")
    return _run_subgraph(
        graph, tenant_id=ctx.tenant_id, label=CLAUSE_LABEL, key=clause.id, depth=depth
    )
