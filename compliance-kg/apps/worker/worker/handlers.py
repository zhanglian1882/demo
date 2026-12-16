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
from compliance_core.repositories import (
    AuditLogRepository,
    DocumentRepository,
    DocumentVersionRepository,
    ProjectRepository,
)
from compliance_ingestion.objectstore import ObjectStore
from compliance_ingestion.pipeline import (
    GraphProjectionError,
    PipelineError,
    QualityGateBlocked,
    run_pipeline,
)
from compliance_rules.engine import run_screening
from compliance_screening.runner import run_dual_screening


@dataclass
class JobContext:
    session: Session
    job: Job
    graph: GraphStore
    store: ObjectStore | None = None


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


def handle_ingestion_pipeline(ctx: JobContext) -> dict[str, Any]:
    """文档接入流水线：解析 → 条款树 → 规则抽取 → 图谱投影。

    任何失败都会把 DocumentVersion 置为 FAILED 并写明原因（这就是异常队列），
    然后向上抛异常，由 Worker 把任务标为 FAILED；重试走 retry 接口重新入队。
    """
    if ctx.store is None:
        raise PipelineError("未配置对象存储，无法执行 ingestion.pipeline")
    payload = ctx.job.payload or {}
    document_id = payload.get("documentId")
    version_id = payload.get("versionId")
    if not document_id or not version_id:
        raise PipelineError("任务缺少 documentId 或 versionId")

    tenant_id = ctx.job.tenant_id
    document = DocumentRepository(ctx.session, tenant_id).get(document_id)
    if document is None:
        raise PipelineError(f"文档不存在或不属于当前租户: {document_id}")
    versions = DocumentVersionRepository(ctx.session, tenant_id)
    version = versions.get(version_id)
    if version is None or version.document_id != document.id:
        raise PipelineError(f"文档版本不存在: {version_id}")

    try:
        return run_pipeline(
            ctx.session, ctx.graph, ctx.store, tenant_id=tenant_id, document=document, version=version
        )
    except QualityGateBlocked as exc:
        # 质量闸门阻断是业务结论而不是环境故障：版本保留 BLOCKED，任务标记失败并带报告 ID
        versions.mark(
            version,
            parse_status="BLOCKED",
            error_message=f"QUALITY_GATE_BLOCKED: {exc}",
        )
        raise PipelineError(f"QUALITY_GATE_BLOCKED: {exc}") from exc
    except GraphProjectionError as exc:
        # 图谱写入失败单独审计：/metrics 的 graph_write_failures_total 与告警规则依赖该动作
        versions.mark(
            version, parse_status="FAILED", error_message=f"{type(exc).__name__}: {exc}"
        )
        from compliance_core.repositories import BuildBatchRepository

        batch_repo = BuildBatchRepository(ctx.session, tenant_id)
        batch = batch_repo.latest_for_version(version.id)
        if batch is not None and batch.status in {"RECEIVED", "PASSED"}:
            batch_repo.update(
                batch, status="FAILED", error_message=f"{type(exc).__name__}: {exc}"
            )
        AuditLogRepository(ctx.session, tenant_id).record(
            action="graph.write.failed",
            object_type="DocumentVersion",
            object_id=version.id,
            detail={"documentId": document.id, "error": str(exc)[:500]},
        )
        raise PipelineError(f"GRAPH_PROJECTION_FAILED: {exc}") from exc
    except Exception as exc:
        versions.mark(
            version, parse_status="FAILED", error_message=f"{type(exc).__name__}: {exc}"
        )
        # 质量闸门已通过但后续写库/投影失败时，批次不能停留在 PASSED
        from compliance_core.repositories import BuildBatchRepository

        batch_repo = BuildBatchRepository(ctx.session, tenant_id)
        batch = batch_repo.latest_for_version(version.id)
        if batch is not None and batch.status in {"RECEIVED", "PASSED"}:
            batch_repo.update(
                batch,
                status="FAILED",
                error_message=f"{type(exc).__name__}: {exc}",
            )
        raise


def handle_rule_screening(ctx: JobContext) -> dict[str, Any]:
    """规则筛查：读取项目事实 → 执行规则版本 → 写 Finding 与 InferenceTrace。"""
    payload = ctx.job.payload or {}
    project_id = payload.get("projectId")
    if not project_id:
        raise ValueError("规则筛查任务缺少 projectId")
    project = ProjectRepository(ctx.session, ctx.job.tenant_id).get(str(project_id))
    if project is None:
        raise ValueError(f"项目不存在或不属于当前租户: {project_id}")

    result = run_screening(
        ctx.session,
        ctx.graph,
        tenant_id=ctx.job.tenant_id,
        project=project,
        job_id=ctx.job.id,
        payload=payload,
    )
    AuditLogRepository(ctx.session, ctx.job.tenant_id).record(
        action="screening.completed",
        object_type="Job",
        object_id=ctx.job.id,
        detail={
            "projectId": project.id,
            "findings": result["summary"]["findings"],
            "suppressed": result["summary"]["suppressed"],
            "ruleVersions": len(result["ruleVersions"]),
            "skippedRules": len(result["skippedRules"]),
        },
    )
    return result


def handle_dual_screening(ctx: JobContext) -> dict[str, Any]:
    """双引擎筛查：规则引擎与模型 provider 并行，故障隔离后融合结论与引用校验。"""
    payload = ctx.job.payload or {}
    project_id = payload.get("projectId")
    if not project_id:
        raise ValueError("双引擎筛查任务缺少 projectId")
    project = ProjectRepository(ctx.session, ctx.job.tenant_id).get(str(project_id))
    if project is None:
        raise ValueError(f"项目不存在或不属于当前租户: {project_id}")

    result = run_dual_screening(
        ctx.session,
        ctx.graph,
        ctx.store,
        tenant_id=ctx.job.tenant_id,
        project=project,
        job_id=ctx.job.id,
        payload=payload,
    )
    AuditLogRepository(ctx.session, ctx.job.tenant_id).record(
        action="screening.dual.completed",
        object_type="Job",
        object_id=ctx.job.id,
        detail={
            "projectId": project.id,
            "screeningRunId": result["screeningRunId"],
            "status": result["status"],
            "ruleFindings": result["stats"]["ruleFindings"],
            "modelFindings": result["stats"]["modelFindings"],
            "fusedFindings": result["stats"]["fusedFindings"],
            "provider": result["provider"]["name"],
        },
    )
    return result


HANDLERS: dict[str, Handler] = {
    "system.noop": handle_noop,
    "graph.smoke": handle_graph_smoke,
    "ingestion.pipeline": handle_ingestion_pipeline,
    "rule.screening": handle_rule_screening,
    "screening.dual": handle_dual_screening,
}
