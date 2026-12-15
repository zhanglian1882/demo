"""本体、质量闸门、构建批次与融合裁决接口。

职责边界：
- 本体：登记/发布新版本体，发布前做存量兼容检查；
- 质量闸门：预检（不落库）与批次（落库）；批次 BLOCKED 时不写图；
- 融合：候选列表、批准/驳回、实体合并与别名查询。
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.deps import TenantContext, get_graph, get_session, require_tenant
from app.errors import ApiError
from app.schemas import (
    BuildBatchDetailOut,
    BuildBatchOut,
    CandidateSetIn,
    EntityAliasOut,
    EntityMergeDetailOut,
    EntityMergeRecordOut,
    FusionCandidateOut,
    FusionDecisionIn,
    FusionDecisionOut,
    OntologyFromPackIn,
    OntologyPublishIn,
    OntologyVersionDetailOut,
    OntologyVersionOut,
    QualityPrecheckOut,
    ValidationIssueOut,
    ValidationReportOut,
)
from compliance_core.config import REPO_ROOT
from compliance_core.graph import GraphStore
from compliance_core.models import BuildBatch
from compliance_core.repositories import (
    AuditLogRepository,
    BuildBatchRepository,
    ClauseRepository,
    DocumentRepository,
    DocumentVersionRepository,
    EntityAliasRepository,
    EntityMergeRecordRepository,
    FusionCandidateRepository,
    OntologyRepository,
    ProjectRepository,
    ValidationReportRepository,
)
from compliance_quality.batch import evaluate_batch
from compliance_quality.ontology import (
    load_pack_ontology,
    parse_ontology,
)
from compliance_quality.store import (
    CandidateAlreadyDecidedError,
    OntologyCompatibilityError,
    OntologyVersionExistsError,
    decide_candidate,
    definition_of,
    ensure_pack_ontology,
    persist_evaluation,
    project_batch,
    publish_ontology,
)

router = APIRouter(prefix="/v1", tags=["quality"])


def _ontology_out(version) -> OntologyVersionOut:
    return OntologyVersionOut.model_validate(version)


def _ontology_detail(session: Session, version) -> OntologyVersionDetailOut:
    repo = OntologyRepository(session)
    data = OntologyVersionDetailOut.model_validate(version)
    data.entity_types = [
        {
            "name": item.name,
            "displayName": item.display_name,
            "profile": item.profile,
            "businessKey": item.business_key,
            "businessKeyPattern": item.business_key_pattern,
            "requiredProperties": item.required_properties,
            "description": item.description,
        }
        for item in repo.entity_types(version.id)
    ]
    data.property_definitions = [
        {
            "entityType": item.entity_type,
            "name": item.name,
            "displayName": item.display_name,
            "dataType": item.data_type,
            "required": item.required,
            "enumValues": item.enum_values,
            "pattern": item.pattern,
            "minValue": item.min_value,
            "maxValue": item.max_value,
        }
        for item in repo.properties(version.id)
    ]
    data.relation_types = [
        {
            "name": item.name,
            "displayName": item.display_name,
            "source": item.source_type,
            "target": item.target_type,
            "cardinality": item.cardinality,
            "requiredProperties": item.required_properties,
        }
        for item in repo.relation_types(version.id)
    ]
    data.constraints = [
        {
            "id": item.code,
            "target": item.target_type,
            "kind": item.kind,
            "field": item.field,
            "expression": item.expression,
            "severity": item.severity,
            "message": item.message,
        }
        for item in repo.constraints(version.id)
    ]
    return data


def _report_out(report, issues) -> ValidationReportOut:
    data = ValidationReportOut.model_validate(report)
    data.issues = [ValidationIssueOut.model_validate(item) for item in issues]
    return data


def _batch_out(batch: BuildBatch) -> BuildBatchOut:
    return BuildBatchOut.model_validate(batch)


def _batch_detail(
    session: Session, tenant_id: str, batch: BuildBatch, graph: GraphStore | None = None
) -> BuildBatchDetailOut:
    reports_repo = ValidationReportRepository(session, tenant_id)
    reports = reports_repo.list_for_batch(batch.id)
    latest = reports[-1] if reports else None
    data = BuildBatchDetailOut.model_validate(batch)
    data.reports = [
        _report_out(item, reports_repo.issues(item.id)) for item in reports
    ]
    if latest is not None:
        data.report = _report_out(latest, reports_repo.issues(latest.id))
    if graph is not None:
        data.graph = {"backend": graph.name}
    return data


def _resolve_ontology(session: Session, project, *, actor_id: str | None):
    pack_id = project.domain_pack_id or "audit"
    version = ensure_pack_ontology(session, pack_id=pack_id, actor_id=actor_id)
    return version, definition_of(version)


def _extra_clauses(
    session: Session, tenant_id: str, project_id: str, payload: CandidateSetIn
) -> list[dict[str, Any]]:
    if not payload.document_id and not payload.version_id:
        return []
    document = DocumentRepository(session, tenant_id).get(payload.document_id or "")
    if document is None or document.project_id != project_id:
        raise ApiError(404, "DOCUMENT_NOT_FOUND", "文档不存在或不属于当前项目")
    versions = DocumentVersionRepository(session, tenant_id)
    if payload.version_id:
        version = versions.get(payload.version_id)
        if version is None or version.document_id != document.id:
            raise ApiError(404, "VERSION_NOT_FOUND", "文档版本不存在")
    else:
        version = versions.latest_for_document(document.id)
        if version is None:
            return []
    clauses = ClauseRepository(session, tenant_id).list_for_version(version.id)
    return [
        {"clauseId": clause.id, "clauseNo": clause.clause_no, "page": clause.page}
        for clause in clauses
    ]


def _payload_dict(payload: CandidateSetIn) -> dict[str, Any]:
    return payload.model_dump(by_alias=False)


# ---- 本体 -----------------------------------------------------------------
@router.post(
    "/ontologies/from-domain-pack",
    status_code=status.HTTP_201_CREATED,
    response_model=OntologyVersionDetailOut,
    summary="从领域包 ontology.yaml 登记本体（发布前做兼容检查）",
)
def publish_from_pack(
    payload: OntologyFromPackIn,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> OntologyVersionDetailOut:
    try:
        definition = load_pack_ontology(payload.domain_pack)
        version, _ = publish_ontology(
            session,
            definition,
            status=payload.status,
            note=payload.note or "由领域包 ontology.yaml 登记",
            actor_id=ctx.actor_id,
        )
    except OntologyVersionExistsError as exc:
        raise ApiError(409, "ONTOLOGY_VERSION_EXISTS", str(exc)) from exc
    except OntologyCompatibilityError as exc:
        raise ApiError(
            409,
            "ONTOLOGY_INCOMPATIBLE",
            str(exc),
            details=exc.compatibility,
        ) from exc
    AuditLogRepository(session, ctx.tenant_id).record(
        action="ontology.published",
        object_type="OntologyVersion",
        object_id=version.id,
        actor_id=ctx.actor_id,
        detail={"domainPack": version.domain_pack, "version": version.version},
    )
    return _ontology_detail(session, version)


@router.post(
    "/ontologies",
    status_code=status.HTTP_201_CREATED,
    response_model=OntologyVersionDetailOut,
    summary="登记/发布本体定义（JSON 与 ontology.yaml 同构）",
)
def publish_ontology_definition(
    payload: OntologyPublishIn,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> OntologyVersionDetailOut:
    raw = dict(payload.definition)
    raw.setdefault("domainPack", payload.domain_pack)
    raw.setdefault("ontologyVersion", payload.version)
    try:
        definition = parse_ontology(raw, domain_pack=payload.domain_pack)
        version, _ = publish_ontology(
            session,
            definition,
            status=payload.status,
            note=payload.note,
            actor_id=ctx.actor_id,
        )
    except OntologyVersionExistsError as exc:
        raise ApiError(409, "ONTOLOGY_VERSION_EXISTS", str(exc)) from exc
    except OntologyCompatibilityError as exc:
        raise ApiError(
            409, "ONTOLOGY_INCOMPATIBLE", str(exc), details=exc.compatibility
        ) from exc
    except Exception as exc:  # 本体结构非法
        raise ApiError(422, "ONTOLOGY_INVALID", f"本体定义非法: {exc}") from exc
    AuditLogRepository(session, ctx.tenant_id).record(
        action="ontology.published",
        object_type="OntologyVersion",
        object_id=version.id,
        actor_id=ctx.actor_id,
        detail={"domainPack": version.domain_pack, "version": version.version},
    )
    return _ontology_detail(session, version)


@router.get("/ontologies", response_model=list[OntologyVersionOut], summary="本体版本列表")
def list_ontologies(
    domain_pack: str = Query(default="audit", alias="domainPack"),
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> list[OntologyVersionOut]:
    ensure_pack_ontology(session, pack_id=domain_pack, actor_id=ctx.actor_id)
    return [
        _ontology_out(item)
        for item in OntologyRepository(session).list_versions(domain_pack)
    ]


@router.get(
    "/ontologies/{version_id}",
    response_model=OntologyVersionDetailOut,
    summary="本体版本详情（实体类型/属性/关系/约束）",
)
def get_ontology(
    version_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> OntologyVersionDetailOut:
    version = OntologyRepository(session).get(version_id)
    if version is None:
        raise ApiError(404, "ONTOLOGY_VERSION_NOT_FOUND", "本体版本不存在")
    return _ontology_detail(session, version)


@router.get(
    "/quality/samples/{name}",
    summary="读取内置质量样例候选集（bad=故意有问题，good=可通过）",
)
def get_quality_sample(
    name: str,
    ctx: TenantContext = Depends(require_tenant),
) -> dict[str, Any]:
    if name not in {"bad", "good"}:
        raise ApiError(404, "QUALITY_SAMPLE_NOT_FOUND", "样例只支持 bad / good")
    path = REPO_ROOT / "samples" / "quality" / f"candidates.{name}.json"
    if not path.is_file():
        raise ApiError(404, "QUALITY_SAMPLE_NOT_FOUND", "内置样例文件不存在")
    return json.loads(path.read_text(encoding="utf-8"))


# ---- 质量预检与构建批次 ---------------------------------------------------
@router.post(
    "/projects/{project_id}/quality/precheck",
    response_model=QualityPrecheckOut,
    summary="质量预检（不落库、不写图）",
)
def precheck(
    project_id: str,
    payload: CandidateSetIn,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> QualityPrecheckOut:
    project = ProjectRepository(session, ctx.tenant_id).get(project_id)
    if project is None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "项目不存在")
    ontology_version, ontology = _resolve_ontology(
        session, project, actor_id=ctx.actor_id
    )
    extra = _extra_clauses(session, ctx.tenant_id, project.id, payload)
    evaluation = evaluate_batch(
        _payload_dict(payload), ontology, extra_clauses=extra
    )
    return QualityPrecheckOut(
        status=evaluation.status,
        ontology={
            "domainPack": ontology_version.domain_pack,
            "version": ontology_version.version,
            "checksum": ontology_version.checksum,
        },
        report=evaluation.validation.to_dict(),
        fusion=evaluation.fusion.stats if evaluation.fusion else None,
    )


@router.post(
    "/projects/{project_id}/build-batches",
    status_code=status.HTTP_201_CREATED,
    response_model=BuildBatchDetailOut,
    summary="创建构建批次：质量闸门 + 融合 + 通过后写图",
)
def create_build_batch(
    project_id: str,
    payload: CandidateSetIn,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
    graph: GraphStore = Depends(get_graph),
) -> BuildBatchDetailOut:
    project = ProjectRepository(session, ctx.tenant_id).get(project_id)
    if project is None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "项目不存在")
    ontology_version, ontology = _resolve_ontology(
        session, project, actor_id=ctx.actor_id
    )
    extra = _extra_clauses(session, ctx.tenant_id, project.id, payload)
    evaluation = evaluate_batch(
        _payload_dict(payload), ontology, extra_clauses=extra
    )
    batch, report = persist_evaluation(
        session,
        tenant_id=ctx.tenant_id,
        project_id=project.id,
        evaluation=evaluation,
        ontology_version_id=ontology_version.id,
        source="api",
        source_name=payload.source_name,
        document_id=payload.document_id,
        version_id=payload.version_id,
        payload=_payload_dict(payload),
        actor_id=ctx.actor_id,
    )
    graph_result: dict[str, Any] = {}
    if not evaluation.blocked and evaluation.fusion is not None:
        try:
            graph_result = project_batch(
                graph,
                tenant_id=ctx.tenant_id,
                project_id=project.id,
                batch=batch,
                fusion=evaluation.fusion,
            )
            BuildBatchRepository(session, ctx.tenant_id).update(
                batch, status="PROJECTED"
            )
        except Exception as exc:
            BuildBatchRepository(session, ctx.tenant_id).update(
                batch,
                status="FAILED",
                error_message=f"GRAPH_PROJECTION_FAILED: {type(exc).__name__}: {exc}",
            )
            raise ApiError(
                502, "GRAPH_PROJECTION_FAILED", f"图谱投影失败: {exc}"
            ) from exc
    AuditLogRepository(session, ctx.tenant_id).record(
        action="build.batch.created",
        object_type="BuildBatch",
        object_id=batch.id,
        actor_id=ctx.actor_id,
        detail={
            "projectId": project.id,
            "status": batch.status,
            "reportId": report.id,
            "errorCount": report.error_count,
            "sourceName": payload.source_name,
        },
    )
    data = _batch_detail(session, ctx.tenant_id, batch, graph)
    data.graph = graph_result or {"backend": graph.name}
    return data


@router.get(
    "/projects/{project_id}/build-batches",
    response_model=list[BuildBatchOut],
    summary="构建批次列表（可按状态/文档过滤）",
)
def list_build_batches(
    project_id: str,
    status_filter: str | None = Query(default=None, alias="status"),
    document_id: str | None = Query(default=None, alias="documentId"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> list[BuildBatchOut]:
    project = ProjectRepository(session, ctx.tenant_id).get(project_id)
    if project is None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "项目不存在")
    batches = BuildBatchRepository(session, ctx.tenant_id).list_for_project(
        project.id,
        status=status_filter,
        document_id=document_id,
        limit=limit,
        offset=offset,
    )
    return [_batch_out(item) for item in batches]


@router.get(
    "/build-batches/{batch_id}",
    response_model=BuildBatchDetailOut,
    summary="批次详情与最新质量报告",
)
def get_build_batch(
    batch_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
    graph: GraphStore = Depends(get_graph),
) -> BuildBatchDetailOut:
    batch = BuildBatchRepository(session, ctx.tenant_id).get(batch_id)
    if batch is None:
        raise ApiError(404, "BUILD_BATCH_NOT_FOUND", "构建批次不存在")
    return _batch_detail(session, ctx.tenant_id, batch, graph)


@router.get(
    "/build-batches/{batch_id}/report",
    response_model=ValidationReportOut,
    summary="批次最新质量报告（含逐条问题与定位）",
)
def get_batch_report(
    batch_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> ValidationReportOut:
    batch = BuildBatchRepository(session, ctx.tenant_id).get(batch_id)
    if batch is None:
        raise ApiError(404, "BUILD_BATCH_NOT_FOUND", "构建批次不存在")
    repo = ValidationReportRepository(session, ctx.tenant_id)
    report = repo.latest_for_batch(batch.id)
    if report is None:
        raise ApiError(404, "REPORT_NOT_FOUND", "该批次尚无质量报告")
    return _report_out(report, repo.issues(report.id))


@router.post(
    "/build-batches/{batch_id}/rerun",
    response_model=BuildBatchDetailOut,
    summary="修复后重跑同一批次（仅 BLOCKED / FAILED 批次）",
)
def rerun_build_batch(
    batch_id: str,
    payload: CandidateSetIn,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
    graph: GraphStore = Depends(get_graph),
) -> BuildBatchDetailOut:
    batch_repo = BuildBatchRepository(session, ctx.tenant_id)
    batch = batch_repo.get(batch_id)
    if batch is None:
        raise ApiError(404, "BUILD_BATCH_NOT_FOUND", "构建批次不存在")
    if batch.status not in {"BLOCKED", "FAILED"}:
        raise ApiError(
            409,
            "BATCH_NOT_RERUNNABLE",
            f"批次状态 {batch.status} 不支持重跑；请新建批次",
        )
    project = ProjectRepository(session, ctx.tenant_id).get(batch.project_id)
    if project is None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "项目不存在")
    ontology_version, ontology = _resolve_ontology(
        session, project, actor_id=ctx.actor_id
    )
    extra = _extra_clauses(session, ctx.tenant_id, project.id, payload)
    evaluation = evaluate_batch(
        _payload_dict(payload), ontology, extra_clauses=extra
    )
    report_repo = ValidationReportRepository(session, ctx.tenant_id)
    previous = report_repo.latest_for_batch(batch.id)
    attempt = (previous.attempt if previous else 0) + 1
    batch_repo.update(
        batch,
        payload=_payload_dict(payload),
        source_name=payload.source_name or batch.source_name,
        error_message=None,
    )
    batch, report = persist_evaluation(
        session,
        tenant_id=ctx.tenant_id,
        project_id=project.id,
        evaluation=evaluation,
        ontology_version_id=ontology_version.id,
        batch=batch,
        source=batch.source,
        source_name=batch.source_name,
        document_id=batch.document_id,
        version_id=batch.version_id,
        payload=None,
        actor_id=ctx.actor_id,
        attempt=attempt,
    )
    graph_result: dict[str, Any] = {}
    if not evaluation.blocked and evaluation.fusion is not None:
        graph_result = project_batch(
            graph,
            tenant_id=ctx.tenant_id,
            project_id=project.id,
            batch=batch,
            fusion=evaluation.fusion,
        )
        batch_repo.update(batch, status="PROJECTED")
    AuditLogRepository(session, ctx.tenant_id).record(
        action="build.batch.rerun",
        object_type="BuildBatch",
        object_id=batch.id,
        actor_id=ctx.actor_id,
        detail={"attempt": attempt, "status": batch.status, "reportId": report.id},
    )
    data = _batch_detail(session, ctx.tenant_id, batch, graph)
    data.graph = graph_result or {"backend": graph.name}
    return data


# ---- 融合候选与人工裁决 ---------------------------------------------------
@router.get(
    "/projects/{project_id}/fusion/candidates",
    response_model=list[FusionCandidateOut],
    summary="融合候选列表（低置信实体合并 + 三元组冲突）",
)
def list_fusion_candidates(
    project_id: str,
    status_filter: str | None = Query(default=None, alias="status"),
    candidate_type: str | None = Query(default=None, alias="candidateType"),
    batch_id: str | None = Query(default=None, alias="batchId"),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> list[FusionCandidateOut]:
    project = ProjectRepository(session, ctx.tenant_id).get(project_id)
    if project is None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "项目不存在")
    rows = FusionCandidateRepository(session, ctx.tenant_id).list_for_project(
        project.id,
        status=status_filter,
        candidate_type=candidate_type,
        batch_id=batch_id,
        limit=limit,
        offset=offset,
    )
    return [FusionCandidateOut.model_validate(item) for item in rows]


@router.post(
    "/fusion-candidates/{candidate_id}/approve",
    response_model=FusionDecisionOut,
    summary="批准合并/确认冲突",
)
def approve_candidate(
    candidate_id: str,
    payload: FusionDecisionIn | None = None,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> FusionDecisionOut:
    return _decide(
        session,
        tenant_id=ctx.tenant_id,
        candidate_id=candidate_id,
        decision="APPROVED",
        reason=payload.reason if payload else None,
        actor_id=ctx.actor_id,
    )


@router.post(
    "/fusion-candidates/{candidate_id}/reject",
    response_model=FusionDecisionOut,
    summary="驳回合并候选",
)
def reject_candidate(
    candidate_id: str,
    payload: FusionDecisionIn | None = None,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> FusionDecisionOut:
    return _decide(
        session,
        tenant_id=ctx.tenant_id,
        candidate_id=candidate_id,
        decision="REJECTED",
        reason=payload.reason if payload else None,
        actor_id=ctx.actor_id,
    )


def _decide(
    session: Session,
    *,
    tenant_id: str,
    candidate_id: str,
    decision: str,
    reason: str | None,
    actor_id: str | None,
) -> FusionDecisionOut:
    candidate = FusionCandidateRepository(session, tenant_id).get(candidate_id)
    if candidate is None:
        raise ApiError(404, "FUSION_CANDIDATE_NOT_FOUND", "融合候选不存在")
    try:
        result = decide_candidate(
            session,
            tenant_id=tenant_id,
            candidate=candidate,
            decision=decision,
            reason=reason,
            actor_id=actor_id,
        )
    except CandidateAlreadyDecidedError as exc:
        raise ApiError(409, "FUSION_CANDIDATE_DECIDED", str(exc)) from exc
    AuditLogRepository(session, tenant_id).record(
        action="fusion.candidate.decided",
        object_type="FusionCandidate",
        object_id=candidate.id,
        actor_id=actor_id,
        detail={
            "decision": decision,
            "projectId": candidate.project_id,
            "candidateType": candidate.candidate_type,
        },
    )
    return FusionDecisionOut(**result)


@router.get(
    "/projects/{project_id}/fusion/merges",
    response_model=EntityMergeDetailOut,
    summary="实体合并与别名查询",
)
def list_entity_merges(
    project_id: str,
    entity_type: str | None = Query(default=None, alias="entityType"),
    canonical_key: str | None = Query(default=None, alias="canonicalKey"),
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> EntityMergeDetailOut:
    project = ProjectRepository(session, ctx.tenant_id).get(project_id)
    if project is None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "项目不存在")
    merges = EntityMergeRecordRepository(session, ctx.tenant_id).list_for_project(
        project.id, entity_type=entity_type, canonical_key=canonical_key
    )
    aliases = EntityAliasRepository(session, ctx.tenant_id).list_for_project(
        project.id, entity_type=entity_type, canonical_key=canonical_key
    )
    return EntityMergeDetailOut(
        project_id=project.id,
        entity_type=entity_type,
        canonical_key=canonical_key,
        merges=[EntityMergeRecordOut.model_validate(item) for item in merges],
        aliases=[EntityAliasOut.model_validate(item) for item in aliases],
    )


__all__ = ["router"]
