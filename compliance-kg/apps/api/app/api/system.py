"""运维接口：Prometheus 指标与系统信息。

`/metrics` 不要求租户上下文（Prometheus 抓取无业务租户），是运维专用端点；
其余运维信息（认证模式、后端类型）需要 `system.manage` 权限。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.deps import TenantContext, get_graph, get_session, require_permission
from app.schemas import SystemInfoOut
from compliance_core.db import check_database
from compliance_core.metrics import registry
from compliance_core.models import (
    AuditLog,
    CitationCheck,
    DocumentVersion,
    Job,
    ReportExport,
    ScreeningRun,
)
from compliance_core.graph import GraphStore

router = APIRouter(tags=["ops"])


def collect_metrics(session: Session, graph: GraphStore) -> None:
    """从数据库聚合跨进程指标（队列、解析耗时、引用拒绝、图写入失败、导出失败）。"""
    for status_value, count in session.execute(
        select(Job.status, func.count()).group_by(Job.status)
    ):
        registry.set_gauge("job_queue_depth", count, {"status": status_value})
    failed_jobs = session.scalar(select(func.count()).select_from(Job).where(Job.status == "FAILED"))
    registry.set_gauge("job_failures_total", failed_jobs or 0)

    durations = list(
        session.scalars(
            select(DocumentVersion.parse_duration_ms).where(
                DocumentVersion.parse_duration_ms.is_not(None)
            )
        )
    )
    registry.replace_histogram(
        "parse_duration_seconds", [value / 1000.0 for value in durations]
    )

    rejected = session.scalar(
        select(func.count()).select_from(CitationCheck).where(CitationCheck.accepted.is_(False))
    )
    registry.set_gauge("citation_rejected_total", rejected or 0)

    graph_failures = session.scalar(
        select(func.count())
        .select_from(AuditLog)
        .where(AuditLog.action == "graph.write.failed")
    )
    registry.set_gauge("graph_write_failures_total", graph_failures or 0)

    export_failures = session.scalar(
        select(func.count())
        .select_from(ReportExport)
        .where(ReportExport.status == "FAILED")
    )
    registry.set_gauge("report_export_failures_total", export_failures or 0)

    for status_value, count in session.execute(
        select(ScreeningRun.status, func.count()).group_by(ScreeningRun.status)
    ):
        registry.set_gauge("screening_runs_current", count, {"status": status_value})

    engine = session.get_bind()
    db_ok, _detail = check_database(engine)
    registry.set_gauge("database_available", 1 if db_ok else 0)
    try:
        graph_ok = graph.ping().available
    except Exception:  # noqa: BLE001 - 指标端点必须稳定
        graph_ok = False
    registry.set_gauge("graph_available", 1 if graph_ok else 0)


@router.get("/metrics", summary="Prometheus 指标（文本 exposition 格式）")
def metrics(
    request: Request,
    session: Session = Depends(get_session),
    graph: GraphStore = Depends(get_graph),
) -> Response:
    collect_metrics(session, graph)
    return Response(
        content=registry.render(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


@router.get(
    "/v1/system/info",
    response_model=SystemInfoOut,
    summary="系统信息（认证模式、数据库与图后端、指标体系）",
)
def system_info(
    request: Request,
    ctx: TenantContext = Depends(require_permission("system.manage")),
) -> SystemInfoOut:
    settings = request.app.state.settings
    database = "postgresql" if settings.database_url.startswith("postgresql") else "sqlite"
    return SystemInfoOut(
        version=request.app.version,
        auth_mode=settings.auth_mode,
        database=database,
        graph_backend=settings.graph_backend,
        metrics_enabled=settings.metrics_enabled,
        mock_idp_enabled=settings.mock_idp_enabled,
        tenant_id=ctx.tenant_id,
    )
