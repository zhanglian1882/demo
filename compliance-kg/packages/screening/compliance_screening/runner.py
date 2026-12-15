"""双引擎筛查编排：规则引擎与模型 provider 并行、故障隔离、引用校验与融合落库。

状态语义：
- 两引擎都有结果 → COMPLETED；
- 单引擎失败/不可用，另一引擎仍返回结果 → DEGRADED（结论标记 incomplete）；
- 两引擎都失败 → FAILED（任务由 Worker 置 FAILED），失败原因写入 screening_runs。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from time import perf_counter
from typing import Any

from sqlalchemy.orm import Session

from compliance_core.enums import EngineStatus, ScreeningRunStatus
from compliance_core.graph import GraphStore
from compliance_core.models import Finding, Project
from compliance_core.repositories import (
    CitationCheckRepository,
    FindingRepository,
    FusedFindingRepository,
    ModelFindingRepository,
    ProjectFactRepository,
    ScreeningRunRepository,
)
from compliance_ingestion.objectstore import ObjectStore
from compliance_retrieval.citation import (
    CitationResult,
    CitationValidator,
    document_kind,
    summarize_checks,
)
from compliance_retrieval.corpus import CorpusItem, RetrievalFilters, load_corpus
from compliance_screening.fusion import (
    RULE_BASE_CONFIDENCE,
    EngineFinding,
    FusedFindingDraft,
    fuse_findings,
    summarize as summarize_fusion,
)
from compliance_screening.providers import (
    ModelFindingDraft,
    ModelScreeningProvider,
    ModelScreeningRequest,
    resolve_provider,
)

RULE_ENGINE = "rule-engine:v1"


class DualScreeningFailed(RuntimeError):
    """双引擎均失败：任务应置 FAILED。"""

    def __init__(self, message: str, *, run_id: str) -> None:
        super().__init__(message)
        self.run_id = run_id


def build_page_size_resolver(store: ObjectStore | None):
    """从对象存储读取 PDF 页面尺寸（带缓存）；DOCX / 无存储时返回 None。"""
    if store is None:
        return None
    cache: dict[tuple[str, int], tuple[float, float] | None] = {}

    def resolve(version, page_no: int) -> tuple[float, float] | None:
        name = (version.original_filename or "").lower()
        if not name.endswith(".pdf") and "pdf" not in (version.mime_type or "").lower():
            return None
        key = (version.id, int(page_no))
        if key in cache:
            return cache[key]
        size: tuple[float, float] | None = None
        try:
            import fitz

            data = store.get(version.storage_key)
            document = fitz.open(stream=data, filetype="pdf")
            try:
                if 1 <= int(page_no) <= document.page_count:
                    rect = document[int(page_no) - 1].rect
                    size = (float(rect.width), float(rect.height))
            finally:
                document.close()
        except Exception:
            size = None
        cache[key] = size
        return size

    return resolve


def _run_rule_engine(
    session: Session,
    graph: GraphStore | None,
    *,
    tenant_id: str,
    project: Project,
    job_id: str | None,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """模块级包装，便于测试注入故障。"""
    from compliance_rules.engine import run_screening

    return run_screening(
        session,
        graph,
        tenant_id=tenant_id,
        project=project,
        job_id=job_id,
        payload=payload,
    )


def _clause_evidence(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for entry in evidence or []:
        if not isinstance(entry, dict):
            continue
        if (
            entry.get("type") == "clause"
            or entry.get("clauseId")
            or entry.get("clauseNo")
        ):
            items.append(entry)
    return items


def _stage_of(evidence: list[dict[str, Any]]) -> str | None:
    for entry in evidence or []:
        if isinstance(entry, dict) and entry.get("type") == "fact" and entry.get("stage"):
            return str(entry["stage"])
    return None


def _citation_ids(results: list[CitationResult]) -> tuple[set[str], set[str]]:
    clause_ids = {item.clause_id for item in results if item.clause_id}
    clause_nos = {item.clause_no for item in results if item.clause_no}
    return clause_ids, clause_nos


def _engine_payload(
    status: str,
    *,
    error: str | None,
    finding_count: int,
    duration_ms: int,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = {
        "status": status,
        "error": error,
        "findingCount": finding_count,
        "durationMs": duration_ms,
    }
    if extra:
        payload.update(extra)
    return payload


def _validate(
    validator: CitationValidator, evidence: list[dict[str, Any]]
) -> tuple[list[CitationResult], dict[str, Any]]:
    results = [validator.validate_evidence(item) for item in _clause_evidence(evidence)]
    return results, summarize_checks(results)


def _model_request(
    *,
    project: Project,
    facts: list[Any],
    clauses: list[CorpusItem],
    project_type: str | None,
) -> ModelScreeningRequest:
    return ModelScreeningRequest(
        project_id=project.id,
        project_code=project.code or project.id,
        project_name=project.name,
        project_type=project_type,
        facts=[
            {
                "objectType": fact.object_type,
                "objectKey": fact.object_key,
                "stage": fact.stage,
                "projectType": fact.project_type,
                "attributes": fact.attributes,
                "source": fact.source,
                "evidence": fact.evidence,
            }
            for fact in facts
        ],
        clauses=[item.to_dict() for item in clauses],
    )


def run_dual_screening(
    session: Session,
    graph: GraphStore | None,
    store: ObjectStore | None,
    *,
    tenant_id: str,
    project: Project,
    job_id: str | None,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = payload or {}
    runs = ScreeningRunRepository(session, tenant_id)
    as_of: datetime | None = None
    raw_as_of = payload.get("asOf")
    if isinstance(raw_as_of, str) and raw_as_of:
        as_of = datetime.fromisoformat(raw_as_of.replace("Z", "+00:00"))
    elif isinstance(raw_as_of, datetime):
        as_of = raw_as_of
    if as_of is None:
        as_of = datetime.now(timezone.utc)

    provider_name = str(payload.get("provider") or "heuristic")
    provider: ModelScreeningProvider | None = None
    provider_error: str | None = None
    try:
        provider = resolve_provider(provider_name)
    except Exception as exc:
        provider_error = f"{type(exc).__name__}: {exc}"

    run = runs.create(
        project_id=project.id,
        job_id=job_id,
        as_of=as_of,
        status=ScreeningRunStatus.RUNNING.value,
        provider=provider_name,
        provider_name=(provider.provider_name if provider is not None else provider_name),
        is_model=bool(provider.is_model) if provider is not None else False,
        engines={},
        stats={},
        fusion_summary={},
        started_at=datetime.now(timezone.utc),
        created_by=payload.get("createdBy"),
    )

    facts = ProjectFactRepository(session, tenant_id).list_for_project(project.id)
    clauses = load_corpus(
        session,
        tenant_id=tenant_id,
        project_id=project.id,
        filters=RetrievalFilters(validity_status="ALL"),
    )
    validator = CitationValidator(
        session,
        tenant_id=tenant_id,
        project_id=project.id,
        page_size_resolver=build_page_size_resolver(store),
    )

    rule_result: dict[str, Any] | None = None
    rule_error: str | None = None
    model_drafts: list[ModelFindingDraft] = []
    model_error: str | None = provider_error

    rule_started = perf_counter()
    model_started = perf_counter()
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="model-screening") as pool:
        model_future = None
        if provider is not None:
            request = _model_request(
                project=project,
                facts=facts,
                clauses=clauses,
                project_type=facts[0].project_type if facts else None,
            )
            model_future = pool.submit(provider.screen, request)
        try:
            rule_result = _run_rule_engine(
                session,
                graph,
                tenant_id=tenant_id,
                project=project,
                job_id=job_id,
                payload=payload,
            )
        except Exception as exc:  # 规则引擎故障：模型结果继续
            rule_error = f"{type(exc).__name__}: {exc}"
        if model_future is not None:
            try:
                model_drafts = list(model_future.result(timeout=60))
            except Exception as exc:
                model_error = f"{type(exc).__name__}: {exc}"
    rule_ms = int((perf_counter() - rule_started) * 1000)
    model_ms = int((perf_counter() - model_started) * 1000)

    rule_findings: list[Finding] = []
    if rule_error is None:
        rule_findings = FindingRepository(session, tenant_id).list(
            project_id=project.id, job_id=job_id, limit=1000
        ) if job_id else FindingRepository(session, tenant_id).list(
            project_id=project.id, limit=1000
        )

    rule_engine_status = _engine_payload(
        EngineStatus.SUCCEEDED.value if rule_error is None else EngineStatus.FAILED.value,
        error=rule_error,
        finding_count=len(rule_findings),
        duration_ms=rule_ms,
        extra={"engine": RULE_ENGINE},
    )
    model_engine_status = _engine_payload(
        EngineStatus.SUCCEEDED.value if model_error is None else EngineStatus.FAILED.value,
        error=model_error,
        finding_count=len(model_drafts),
        duration_ms=model_ms,
        extra={
            "provider": provider.name if provider is not None else provider_name,
            "providerName": provider.provider_name if provider is not None else provider_name,
            "isModel": bool(provider.is_model) if provider is not None else False,
            "note": provider.note if provider is not None else provider_error,
        },
    )
    engine_status = {"rule": rule_engine_status, "model": model_engine_status}

    if rule_error is not None and model_error is not None:
        message = f"双引擎均失败：rule={rule_error}；model={model_error}"
        runs.update(
            run,
            status=ScreeningRunStatus.FAILED.value,
            engines=engine_status,
            stats={"factObjects": len(facts), "clauses": len(clauses)},
            error_message=message,
            finished_at=datetime.now(timezone.utc),
        )
        raise DualScreeningFailed(message, run_id=run.id)

    # ---- 规则结论：引用校验 ----
    rule_checks: dict[str, tuple[list[CitationResult], dict[str, Any]]] = {}
    rule_engine_findings: list[EngineFinding] = []
    for finding in rule_findings:
        results, summary = _validate(validator, finding.evidence)
        rule_checks[finding.id] = (results, summary)
        clause_ids, clause_nos = _citation_ids(results)
        rule_engine_findings.append(
            EngineFinding(
                engine="RULE",
                finding_id=finding.id,
                stage=_stage_of(finding.evidence),
                object_type=finding.object_type,
                object_key=finding.object_key,
                finding_type=finding.finding_type,
                risk_level=finding.risk_level,
                description=finding.description,
                confidence=RULE_BASE_CONFIDENCE,
                citation_status=summary["status"],
                citation_summary=summary,
                clause_ids=clause_ids,
                clause_nos=clause_nos,
                evidence=finding.evidence,
            )
        )

    # ---- 模型结论：引用校验 + 落库 ----
    model_checks: list[tuple[ModelFindingDraft, list[CitationResult], dict[str, Any]]] = []
    for draft in model_drafts:
        results, summary = _validate(validator, draft.evidence)
        model_checks.append((draft, results, summary))
    model_rows = ModelFindingRepository(session, tenant_id).bulk_create(
        [
            {
                "project_id": project.id,
                "screening_run_id": run.id,
                "job_id": job_id,
                "provider": provider.name if provider is not None else provider_name,
                "provider_name": provider.provider_name if provider is not None else provider_name,
                "is_model": bool(provider.is_model) if provider is not None else False,
                "object_type": draft.object_type,
                "object_key": draft.object_key,
                "stage": draft.stage,
                "finding_type": draft.finding_type,
                "risk_level": draft.risk_level,
                "description": draft.description,
                "confidence": draft.confidence,
                "evidence": draft.evidence,
                "citation_status": summary["status"],
                "citation_summary": summary,
                "raw": draft.raw,
            }
            for draft, _results, summary in model_checks
        ]
    )
    model_engine_findings: list[EngineFinding] = []
    for row, (draft, results, summary) in zip(model_rows, model_checks):
        clause_ids, clause_nos = _citation_ids(results)
        model_engine_findings.append(
            EngineFinding(
                engine="MODEL",
                finding_id=row.id,
                stage=draft.stage,
                object_type=draft.object_type,
                object_key=draft.object_key,
                finding_type=draft.finding_type,
                risk_level=draft.risk_level,
                description=draft.description,
                confidence=draft.confidence,
                citation_status=summary["status"],
                citation_summary=summary,
                clause_ids=clause_ids,
                clause_nos=clause_nos,
                evidence=draft.evidence,
            )
        )

    drafts: list[FusedFindingDraft] = fuse_findings(
        rule_engine_findings, model_engine_findings, engine_status=engine_status
    )
    fused_rows = FusedFindingRepository(session, tenant_id).bulk_create(
        [
            draft.to_row(
                project_id=project.id, screening_run_id=run.id, job_id=job_id
            )
            for draft in drafts
        ]
    )

    rule_to_fused: dict[str, str] = {}
    model_to_fused: dict[str, str] = {}
    for draft, row in zip(drafts, fused_rows):
        for finding_id in draft.rule_finding_ids:
            rule_to_fused[finding_id] = row.id
        for finding_id in draft.model_finding_ids:
            model_to_fused[finding_id] = row.id

    check_rows: list[dict[str, Any]] = []
    for finding in rule_findings:
        results, _summary = rule_checks.get(finding.id, ([], summarize_checks([])))
        for result in results:
            check_rows.append(
                {
                    **result.to_row(
                        target_type="RULE_FINDING",
                        target_id=finding.id,
                        fused_finding_id=rule_to_fused.get(finding.id),
                    ),
                    "project_id": project.id,
                    "screening_run_id": run.id,
                }
            )
    for row, (_draft, results, _summary) in zip(model_rows, model_checks):
        for result in results:
            check_rows.append(
                {
                    **result.to_row(
                        target_type="MODEL_FINDING",
                        target_id=row.id,
                        fused_finding_id=model_to_fused.get(row.id),
                    ),
                    "project_id": project.id,
                    "screening_run_id": run.id,
                }
            )
    if check_rows:
        CitationCheckRepository(session, tenant_id).bulk_create(check_rows)

    fusion_summary = summarize_fusion(drafts)
    citation_summary = summarize_checks(
        [result for results, _summary in rule_checks.values() for result in results]
        + [result for _draft, results, _summary in model_checks for result in results]
    )
    status = (
        ScreeningRunStatus.COMPLETED.value
        if rule_error is None and model_error is None
        else ScreeningRunStatus.DEGRADED.value
    )
    stats = {
        "factObjects": len(facts),
        "clauses": len(clauses),
        "ruleFindings": len(rule_findings),
        "modelFindings": len(model_rows),
        "fusedFindings": len(fused_rows),
        "citationChecks": len(check_rows),
        "citation": citation_summary,
    }
    runs.update(
        run,
        status=status,
        engines=engine_status,
        stats=stats,
        fusion_summary=fusion_summary,
        error_message=None,
        finished_at=datetime.now(timezone.utc),
    )

    warnings: list[str] = []
    if not facts:
        warnings.append("项目没有事实数据（project_facts 为空），规则与模型都不会产生疑点")
    if rule_error:
        warnings.append(f"规则引擎失败，已仅返回模型结果：{rule_error}")
    if model_error:
        warnings.append(f"模型引擎失败，已仅返回规则结果：{model_error}")
    if not clauses:
        warnings.append("项目没有可核对的条款，引用校验将全部为 UNCHECKED")

    return {
        "screeningRunId": run.id,
        "projectId": project.id,
        "jobId": job_id,
        "asOf": as_of.isoformat(),
        "status": run.status,
        "provider": {
            "name": provider.name if provider is not None else provider_name,
            "providerName": provider.provider_name if provider is not None else provider_name,
            "isModel": bool(provider.is_model) if provider is not None else False,
            "note": provider.note if provider is not None else provider_error,
        },
        "engines": engine_status,
        "stats": stats,
        "fusion": fusion_summary,
        "fusedFindings": [
            {
                "id": row.id,
                "status": row.status,
                "objectType": row.object_type,
                "objectKey": row.object_key,
                "findingType": row.finding_type,
                "riskLevel": row.risk_level,
                "confidence": row.confidence,
                "citationStatus": row.citation_status,
                "requiresReview": row.requires_review,
                "incomplete": row.incomplete,
            }
            for row in fused_rows
        ],
        "warnings": warnings,
    }


__all__ = [
    "DualScreeningFailed",
    "RULE_ENGINE",
    "build_page_size_resolver",
    "run_dual_screening",
]
