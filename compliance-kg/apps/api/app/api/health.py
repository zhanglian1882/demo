"""健康检查：liveness 与 readiness 分离。

/readyz 会真实探测 PostgreSQL（正本）与图存储；任一不可用返回 503，并给出可读原因，
便于在无 Docker 环境下直观看到"哪个依赖没起来"，而不是假装成功。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.deps import get_graph, get_session
from compliance_core.db import check_database
from compliance_core.graph import GraphStore

router = APIRouter(tags=["health"])


@router.get("/healthz", summary="存活探针")
def healthz() -> dict:
    return {"status": "ok"}


@router.get("/readyz", summary="就绪探针（真实探测数据库与图存储）")
def readyz(
    request_session: Session = Depends(get_session),
    graph: GraphStore = Depends(get_graph),
) -> JSONResponse:
    engine = request_session.get_bind()
    db_ok, db_detail = check_database(engine)
    graph_health = graph.ping()
    body = {
        "status": "ok" if (db_ok and graph_health.available) else "degraded",
        "checks": {
            "database": {"available": db_ok, "detail": db_detail},
            "graph": graph_health.to_dict(),
        },
    }
    return JSONResponse(status_code=200 if body["status"] == "ok" else 503, content=body)
