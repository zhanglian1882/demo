"""本体发布、批次落库、融合结果持久化与项目子图投影。

把"纯逻辑"（ontology / validation / fusion）与"正本存储"分开：
API 与 Worker 都调用本模块，保证批次状态与报告写入方式一致。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from compliance_core.graph import GraphStore
from compliance_core.models import BuildBatch, FusionCandidate, OntologyVersion
from compliance_core.repositories import (
    BuildBatchRepository,
    EntityAliasRepository,
    EntityMergeRecordRepository,
    FusionCandidateRepository,
    FusionDecisionRepository,
    OntologyRepository,
    ValidationReportRepository,
)
from compliance_quality.batch import BatchEvaluation
from compliance_quality.fusion import FusionOutcome
from compliance_quality.normalize import normalize_name
from compliance_quality.ontology import (
    OntologyDefinition,
    check_compatibility,
    load_pack_ontology,
    parse_ontology,
)

PROJECT_ENTITY_LABEL = "ProjectEntity"


# ---- 本体 -----------------------------------------------------------------
def definition_of(version: OntologyVersion) -> OntologyDefinition:
    return parse_ontology(version.definition, domain_pack=version.domain_pack)


def ensure_pack_ontology(
    session: Session,
    *,
    pack_id: str = "audit",
    actor_id: str | None = None,
) -> OntologyVersion:
    """确保领域包本体已登记为已发布版本；不存在则按兼容规则发布。"""
    definition = load_pack_ontology(pack_id)
    repo = OntologyRepository(session)
    existing = repo.find(definition.domain_pack, definition.version)
    if existing is not None:
        if existing.status == "draft":
            existing.status = "published"
            existing.published_at = existing.updated_at
        return existing
    previous = repo.latest_published(definition.domain_pack)
    compatibility = check_compatibility(
        definition, definition_of(previous) if previous is not None else None
    )
    if not compatibility["compatible"]:
        raise OntologyCompatibilityError(
            f"本体 {definition.domain_pack}@{definition.version} 与已发布版本不兼容",
            compatibility,
        )
    return repo.create_version(
        definition,
        status="published",
        compatibility=compatibility,
        note="由领域包 ontology/ontology.yaml 自动登记",
        actor_id=actor_id,
    )


class OntologyCompatibilityError(Exception):
    def __init__(self, message: str, compatibility: dict[str, Any]) -> None:
        super().__init__(message)
        self.compatibility = compatibility


def publish_ontology(
    session: Session,
    definition: OntologyDefinition,
    *,
    status: str = "published",
    note: str | None = None,
    actor_id: str | None = None,
) -> tuple[OntologyVersion, dict[str, Any]]:
    """发布/登记一份本体；发布前与上一份已发布版本做兼容校验。"""
    repo = OntologyRepository(session)
    existing = repo.find(definition.domain_pack, definition.version)
    if existing is not None:
        raise OntologyVersionExistsError(
            f"本体版本已存在: {definition.domain_pack}@{definition.version}"
        )
    previous = repo.latest_published(definition.domain_pack)
    compatibility = check_compatibility(
        definition, definition_of(previous) if previous is not None else None
    )
    if status == "published" and not compatibility["compatible"]:
        raise OntologyCompatibilityError(
            f"本体 {definition.domain_pack}@{definition.version} 与已发布版本不兼容",
            compatibility,
        )
    version = repo.create_version(
        definition,
        status=status,
        compatibility=compatibility,
        note=note,
        actor_id=actor_id,
    )
    return version, compatibility


class OntologyVersionExistsError(Exception):
    pass


# ---- 批次与报告 -------------------------------------------------------------
def persist_evaluation(
    session: Session,
    *,
    tenant_id: str,
    project_id: str,
    evaluation: BatchEvaluation,
    ontology_version_id: str | None,
    batch: BuildBatch | None = None,
    source: str = "api",
    source_name: str | None = None,
    document_id: str | None = None,
    version_id: str | None = None,
    job_id: str | None = None,
    payload: dict[str, Any] | None = None,
    actor_id: str | None = None,
    attempt: int = 1,
) -> tuple[BuildBatch, Any]:
    """写入一次校验/融合结果；返回 (batch, report)。

    - BLOCKED：只写报告，不写融合、不投影；
    - PASSED：写报告 + 融合候选/别名/合并记录，由调用方决定是否投影。
    """
    batch_repo = BuildBatchRepository(session, tenant_id)
    if batch is None:
        batch = batch_repo.create(
            project_id=project_id,
            source=source,
            source_name=source_name,
            document_id=document_id,
            version_id=version_id,
            ontology_version_id=ontology_version_id,
            job_id=job_id,
            payload=payload,
            created_by=actor_id,
        )

    report_repo = ValidationReportRepository(session, tenant_id)
    report = report_repo.create(
        project_id=project_id,
        batch_id=batch.id,
        ontology_version_id=ontology_version_id,
        attempt=attempt,
        status=evaluation.validation.status,
        error_count=evaluation.validation.error_count,
        warning_count=evaluation.validation.warning_count,
        summary=evaluation.validation.summary,
    )
    report_repo.add_issues(
        report, [issue.to_dict() for issue in evaluation.validation.issues]
    )

    entity_count = len(evaluation.entities)
    triple_count = len(evaluation.triples)
    summary: dict[str, Any] = {
        "validation": evaluation.validation.summary,
        "ontology": {
            "domainPack": evaluation.ontology.domain_pack,
            "version": evaluation.ontology.version,
            "checksum": evaluation.ontology.checksum,
        },
    }

    if evaluation.blocked:
        summary["blockedReason"] = "存在 ERROR 级校验问题，整批拒入，未写入图谱"
        batch_repo.update(
            batch,
            status="BLOCKED",
            validation_report_id=report.id,
            candidate_count=entity_count + triple_count,
            entity_count=entity_count,
            triple_count=triple_count,
            fused_entity_count=0,
            fused_triple_count=0,
            summary=summary,
            error_message=(
                f"QUALITY_GATE_BLOCKED: {evaluation.validation.error_count} errors, "
                f"report={report.id}"
            ),
        )
        return batch, report

    fusion = evaluation.fusion
    assert fusion is not None
    _persist_fusion(session, tenant_id, project_id, batch, fusion)
    summary["fusion"] = fusion.stats
    batch_repo.update(
        batch,
        status="PASSED",
        validation_report_id=report.id,
        candidate_count=entity_count + triple_count,
        entity_count=entity_count,
        triple_count=triple_count,
        fused_entity_count=fusion.stats["entityCountAfter"],
        fused_triple_count=fusion.stats["tripleCountAfter"],
        summary=summary,
        error_message=None,
    )
    return batch, report


def _persist_fusion(
    session: Session,
    tenant_id: str,
    project_id: str,
    batch: BuildBatch,
    fusion: FusionOutcome,
) -> None:
    candidates = FusionCandidateRepository(session, tenant_id)
    rows: list[dict[str, Any]] = []
    for item in fusion.pending_candidates:
        rows.append(
            {
                "project_id": project_id,
                "batch_id": batch.id,
                "candidate_type": item["candidateType"],
                "entity_type": item.get("entityType"),
                "left_key": item["leftKey"],
                "left_label": item.get("leftLabel") or "",
                "left_payload": item.get("leftPayload") or {},
                "right_key": item["rightKey"],
                "right_label": item.get("rightLabel") or "",
                "right_payload": item.get("rightPayload") or {},
                "predicate": item.get("predicate"),
                "similarity": float(item.get("similarity") or 0.0),
                "match_reason": item.get("matchReason") or "STRING_SIMILARITY",
                "confidence": float(item.get("confidence") or 0.0),
                "status": "PENDING",
            }
        )
    for item in fusion.conflict_candidates:
        rows.append(
            {
                "project_id": project_id,
                "batch_id": batch.id,
                "candidate_type": item["candidateType"],
                "entity_type": item.get("entityType"),
                "left_key": item["leftKey"],
                "left_label": item.get("leftLabel") or "",
                "left_payload": item.get("leftPayload") or {},
                "right_key": item["rightKey"],
                "right_label": item.get("rightLabel") or "",
                "right_payload": item.get("rightPayload") or {},
                "predicate": item.get("predicate"),
                "similarity": float(item.get("similarity") or 1.0),
                "match_reason": item.get("matchReason") or "CONFLICT",
                "confidence": float(item.get("confidence") or 1.0),
                "status": "PENDING",
            }
        )
    if rows:
        candidates.bulk_create(rows)

    aliases = EntityAliasRepository(session, tenant_id)
    if fusion.aliases:
        aliases.bulk_upsert(
            [
                {
                    **row,
                    "projectId": project_id,
                    "batchId": batch.id,
                }
                for row in fusion.aliases
            ]
        )
    merges = EntityMergeRecordRepository(session, tenant_id)
    if fusion.merges:
        merges.create(
            [{**row, "projectId": project_id, "batchId": batch.id} for row in fusion.merges]
        )


# ---- 人工裁决 ---------------------------------------------------------------
def decide_candidate(
    session: Session,
    *,
    tenant_id: str,
    candidate: FusionCandidate,
    decision: str,
    reason: str | None,
    actor_id: str | None,
) -> dict[str, Any]:
    """批准/驳回一个融合候选，落裁决记录；批准实体合并时写别名与合并记录。"""
    if decision not in {"APPROVED", "REJECTED"}:
        raise ValueError("decision 只能是 APPROVED 或 REJECTED")
    if candidate.status in {"APPROVED", "REJECTED"}:
        raise CandidateAlreadyDecidedError(
            f"候选已裁决: {candidate.status}"
        )
    decisions = FusionDecisionRepository(session, tenant_id)
    record = decisions.create(
        project_id=candidate.project_id,
        candidate_id=candidate.id,
        decision=decision,
        reason=reason,
        actor_id=actor_id,
    )
    FusionCandidateRepository(session, tenant_id).mark_decided(
        candidate, status=decision, actor_id=actor_id
    )
    merge_created = 0
    if decision == "APPROVED" and candidate.candidate_type == "ENTITY_MERGE":
        canonical_key = candidate.left_key
        alias_value = (
            candidate.right_payload.get("label")
            or candidate.right_label
            or candidate.right_key
        )
        aliases = EntityAliasRepository(session, tenant_id)
        aliases.bulk_upsert(
            [
                {
                    "projectId": candidate.project_id,
                    "entityType": candidate.entity_type,
                    "canonicalKey": canonical_key,
                    "aliasValue": alias_value,
                    "normalizedAlias": normalize_name(alias_value),
                    "source": "MANUAL",
                    "batchId": candidate.batch_id,
                    "decisionId": record.id,
                }
            ]
        )
        EntityMergeRecordRepository(session, tenant_id).create(
            [
                {
                    "projectId": candidate.project_id,
                    "entityType": candidate.entity_type,
                    "canonicalKey": canonical_key,
                    "canonicalLabel": candidate.left_payload.get("label")
                    or candidate.left_label,
                    "mergedCount": 2,
                    "mergedValues": [alias_value],
                    "matchReason": "MANUAL",
                    "batchId": candidate.batch_id,
                    "decisionId": record.id,
                    "status": "MANUAL",
                }
            ]
        )
        merge_created = 1
    return {
        "candidateId": candidate.id,
        "status": candidate.status,
        "decisionId": record.id,
        "mergeRecordCreated": merge_created,
    }


class CandidateAlreadyDecidedError(Exception):
    pass


# ---- 项目子图投影 -----------------------------------------------------------
def project_batch(
    graph: GraphStore,
    *,
    tenant_id: str,
    project_id: str,
    batch: BuildBatch,
    fusion: FusionOutcome,
) -> dict[str, Any]:
    """把通过闸门的融合结果写入图（ProjectEntity 节点 + 谓词关系）。"""
    node_keys: dict[tuple[str, str], str] = {}
    node_count = 0
    for entity in fusion.entities:
        key = f"{batch.id}:{entity.entity_type}:{entity.canonical_key}"
        node_keys[(entity.entity_type, entity.canonical_key)] = key
        graph.upsert_node(
            tenant_id=tenant_id,
            label=PROJECT_ENTITY_LABEL,
            key=key,
            properties={
                "project_id": project_id,
                "build_batch_id": batch.id,
                "entity_type": entity.entity_type,
                "entity_key": entity.canonical_key,
                "label": entity.label[:200],
                "merged_count": entity.merged_count,
                "match_reason": entity.match_reason,
                "clause_ids": [member.clause_id for member in entity.members if member.clause_id],
            },
        )
        node_count += 1

    edge_count = 0
    for triple in fusion.triples:
        src = node_keys.get((triple.subject_type, triple.subject_key))
        dst = node_keys.get((triple.object_type, triple.object_key))
        if not src or not dst:
            continue
        edge = graph.upsert_edge(
            tenant_id=tenant_id,
            rel_type=triple.predicate,
            src_label=PROJECT_ENTITY_LABEL,
            src_key=src,
            dst_label=PROJECT_ENTITY_LABEL,
            dst_key=dst,
            properties={
                "project_id": project_id,
                "build_batch_id": batch.id,
                "confidence": triple.confidence,
                "conflict": triple.conflict,
                "clause_no": triple.source.clause_no or "",
            },
        )
        if edge is not None:
            edge_count += 1
    return {
        "graphBackend": graph.name,
        "batchId": batch.id,
        "nodes": node_count,
        "edges": edge_count,
    }


__all__ = [
    "CandidateAlreadyDecidedError",
    "OntologyCompatibilityError",
    "OntologyVersionExistsError",
    "PROJECT_ENTITY_LABEL",
    "decide_candidate",
    "definition_of",
    "ensure_pack_ontology",
    "persist_evaluation",
    "project_batch",
    "publish_ontology",
]
