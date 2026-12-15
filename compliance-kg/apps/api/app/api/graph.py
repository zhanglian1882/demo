"""图存储接口：连通性检查 + 最小写入/读取。

用途明确：证明图库写入与读取路径可用，不做图谱查询语言开放。
所有节点都带 tenant_id 属性，读取强制按租户过滤。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status

from app.deps import TenantContext, get_graph, require_tenant
from app.errors import ApiError
from app.schemas import GraphNodeIn, GraphNodeOut
from compliance_core.graph import GraphHealth, GraphStore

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
