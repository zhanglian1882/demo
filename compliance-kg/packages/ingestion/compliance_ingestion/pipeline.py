"""接入流水线：读对象存储 → 解析 → 条款切分 → 规则抽取 → 质量闸门 → 融合 → 落库 → 图谱投影。

由 Worker 的 `ingestion.pipeline` 处理器调用；每一步都在任务结果里留痕，
失败时抛异常，由调用方把版本置为 FAILED 并写入异常原因（异常队列＝parse_status=FAILED 的版本）。

质量闸门位置：规则抽取之后、写实体/三元组与图谱之前。
- 通过：写实体、三元组与图投影，版本 SUCCEEDED，批次 PROJECTED；
- 阻断：只保留条款正本、批次与 ValidationReport，不写实体/三元组/图谱，
  版本置 BLOCKED，任务失败并在错误信息里带上报告 ID。
"""

from __future__ import annotations

import time
from typing import Any

from sqlalchemy.orm import Session

from compliance_core.graph import GraphStore
from compliance_core.models import Document, DocumentVersion
from compliance_core.repositories import (
    BuildBatchRepository,
    ClauseRepository,
    DocumentRepository,
    DocumentVersionRepository,
    EntityRepository,
    TripleRepository,
)
from compliance_ingestion.clause_split import build_rows, split_clauses
from compliance_ingestion.objectstore import ObjectStore
from compliance_ingestion.parsing import parse_document
from compliance_knowledge.extraction import (
    RULE_EXTRACTOR,
    RuleExtractor,
    build_clause_view,
)
from compliance_knowledge.projection import project_document
from compliance_quality.batch import evaluate_batch
from compliance_quality.store import (
    definition_of,
    ensure_pack_ontology,
    persist_evaluation,
    project_batch,
)


class PipelineError(Exception):
    """流水线失败（不可恢复的输入问题或环境问题）。"""


class GraphProjectionError(PipelineError):
    """图谱投影失败（图库不可用或写入异常）；任务失败并单独审计，用于告警指标。"""


class QualityGateBlocked(PipelineError):
    """质量闸门阻断：批次被整批拒入。"""

    def __init__(
        self,
        message: str,
        *,
        batch_id: str,
        report_id: str,
        error_count: int,
        summary: dict[str, Any],
    ) -> None:
        super().__init__(message)
        self.batch_id = batch_id
        self.report_id = report_id
        self.error_count = error_count
        self.summary = summary


def _build_candidate_payload(
    *,
    document: Document,
    version: DocumentVersion,
    clauses: list[Any],
    hits: list[Any],
    candidates: list[Any],
) -> dict[str, Any]:
    """把抽取结果整理成质量闸门的候选集（同一契约与 API 批次一致）。"""
    clause_by_id = {clause.id: clause for clause in clauses}
    clause_no_by_id = {clause.id: clause.clause_no for clause in clauses}

    synthetic_clauses = [
        {
            "clauseId": clause.id,
            "clauseNo": clause.clause_no,
            "page": clause.page,
        }
        for clause in clauses
    ]

    # 同一 (条款, 类型, 规范化值) 只保留一个候选，避免把重复命中当成重复 ID
    entities: list[dict[str, Any]] = [
        {
            "id": f"CLAUSE:{clause.id}",
            "entityType": "CLAUSE",
            "entityKey": clause.clause_no,
            "label": clause.clause_no,
            "properties": {"clauseNo": clause.clause_no},
            "clauseId": clause.id,
            "clauseNo": clause.clause_no,
            "page": clause.page,
            "bbox": clause.bbox,
        }
        for clause in clauses
    ]
    seen_hits: set[tuple[str, str, str]] = set()
    for hit in hits:
        dedupe_key = (hit.clause_id, hit.entity_type, hit.normalized_value)
        if dedupe_key in seen_hits:
            continue
        seen_hits.add(dedupe_key)
        clause = clause_by_id.get(hit.clause_id)
        entities.append(
            {
                "id": f"{hit.entity_type}:{hit.clause_id}:{hit.start_offset}",
                "entityType": hit.entity_type,
                "entityKey": f"{hit.clause_id}:{hit.normalized_value}",
                "label": hit.value,
                "properties": {
                    "value": hit.value,
                    "normalizedValue": hit.normalized_value,
                },
                "clauseId": hit.clause_id,
                "clauseNo": clause.clause_no if clause else None,
                "page": hit.page,
                "bbox": hit.bbox,
            }
        )

    triples = []
    for index, item in enumerate(candidates):
        clause = clause_by_id.get(item.clause_id)
        triples.append(
            {
                "id": f"T:{item.clause_id}:{index}",
                "subject": {"type": item.subject_type, "key": item.subject_value},
                "predicate": item.predicate,
                "object": {
                    "type": item.object_type,
                    "key": f"{item.clause_id}:{item.object_value}",
                },
                "clauseId": item.clause_id,
                "clauseNo": clause_no_by_id.get(item.clause_id),
                "confidence": item.confidence,
                "evidence": item.evidence,
                "extractor": item.extractor,
            }
        )

    return {
        "sourceName": f"{document.title}#v{version.version_no}",
        "documentId": document.id,
        "versionId": version.id,
        "clauses": synthetic_clauses,
        "entities": entities,
        "triples": triples,
    }


def run_pipeline(
    session: Session,
    graph: GraphStore,
    store: ObjectStore,
    *,
    tenant_id: str,
    document: Document,
    version: DocumentVersion,
) -> dict[str, Any]:
    versions = DocumentVersionRepository(session, tenant_id)
    clauses_repo = ClauseRepository(session, tenant_id)
    entities_repo = EntityRepository(session, tenant_id)
    triples_repo = TripleRepository(session, tenant_id)

    versions.mark(version, parse_status="RUNNING", error_message=None)

    # 1) 读原始文件
    try:
        data = store.get(version.storage_key)
    except Exception as exc:
        raise PipelineError(f"读取对象存储失败: {type(exc).__name__}: {exc}") from exc

    # 2) 解析
    parse_started = time.perf_counter()
    parsed = parse_document(data, version.original_filename, version.mime_type)

    # 3) 条款切分（先清空本版本旧条款，保证重试幂等）
    deleted = clauses_repo.delete_for_version(version.id)
    nodes = split_clauses(parsed, document_id=document.id)
    rows = build_rows(nodes)
    clauses = clauses_repo.bulk_create(version, rows)
    # 解析耗时（读文件 → 解析 → 条款切分），写入版本供 /metrics 聚合
    parse_duration_ms = int((time.perf_counter() - parse_started) * 1000)

    # 4) 规则抽取（确定性，不调用模型）
    extractor = RuleExtractor()
    all_hits = []
    all_candidates = []
    for clause in clauses:
        view = build_clause_view(clause, parsed.text)
        hits, candidates = extractor.extract(view, parsed)
        all_hits.extend(hits)
        all_candidates.extend(candidates)

    # 5) 质量闸门 + 融合（抽取之后、写图之前）
    ontology_version = ensure_pack_ontology(session, actor_id=version.created_by)
    ontology = definition_of(ontology_version)
    payload = _build_candidate_payload(
        document=document,
        version=version,
        clauses=clauses,
        hits=all_hits,
        candidates=all_candidates,
    )
    evaluation = evaluate_batch(payload, ontology)
    batch, report = persist_evaluation(
        session,
        tenant_id=tenant_id,
        project_id=document.project_id,
        evaluation=evaluation,
        ontology_version_id=ontology_version.id,
        source="ingestion.pipeline",
        source_name=payload["sourceName"],
        document_id=document.id,
        version_id=version.id,
        payload=None,
        actor_id=version.created_by,
    )
    quality_gate = {
        "batchId": batch.id,
        "reportId": report.id,
        "status": evaluation.status,
        "errorCount": report.error_count,
        "warningCount": report.warning_count,
        "summary": evaluation.validation.summary,
        "fusion": evaluation.fusion.stats if evaluation.fusion else None,
    }
    if evaluation.blocked:
        message = (
            f"质量闸门阻断：{report.error_count} 个 ERROR，批次 {batch.id} 状态 BLOCKED，"
            f"未写入图谱（报告 {report.id}）"
        )
        versions.mark(version, parse_status="BLOCKED", error_message=message)
        raise QualityGateBlocked(
            message,
            batch_id=batch.id,
            report_id=report.id,
            error_count=report.error_count,
            summary=evaluation.validation.summary,
        )

    # 6) 写实体与三元组（派生数据，可重建）
    entity_rows = [
        {
            "document_id": document.id,
            "version_id": version.id,
            "clause_id": hit.clause_id,
            "entity_type": hit.entity_type,
            "value": hit.value,
            "normalized_value": hit.normalized_value[:255],
            "start_offset": hit.start_offset,
            "end_offset": hit.end_offset,
            "page": hit.page,
            "bbox": hit.bbox,
            "extractor": hit.extractor,
            "confidence": hit.confidence,
        }
        for hit in all_hits
    ]
    entities = entities_repo.bulk_create(entity_rows)

    fusion = evaluation.fusion
    assert fusion is not None
    canonical_labels = {
        (entity.entity_type, entity.canonical_key): entity.label for entity in fusion.entities
    }
    triple_rows = [
        {
            "document_id": document.id,
            "version_id": version.id,
            "clause_id": item.clause_id,
            "triple_status": "CANDIDATE",
            "subject_type": item.subject_type,
            "subject_value": item.subject_value,
            "predicate": item.predicate,
            "object_type": item.object_type,
            "object_value": item.object_value,
            "evidence": item.evidence,
            "confidence": item.confidence,
            "extractor": item.extractor,
        }
        for item in all_candidates
    ] + [
        {
            "document_id": document.id,
            "version_id": version.id,
            "clause_id": item.source.clause_id,
            "triple_status": "FUSED",
            "subject_type": item.subject_type,
            "subject_value": canonical_labels.get(
                (item.subject_type, item.subject_key), item.source.subject_key
            ),
            "predicate": item.predicate,
            "object_type": item.object_type,
            "object_value": canonical_labels.get(
                (item.object_type, item.object_key), item.source.object_key
            ),
            "evidence": item.evidence,
            "confidence": item.confidence,
            "extractor": item.source.extractor,
        }
        for item in fusion.triples
    ]
    triples_repo.bulk_create(triple_rows)

    # 7) 图谱投影：文档投影 + 批次融合结果（ProjectEntity）
    try:
        projection = project_document(
            graph,
            tenant_id=tenant_id,
            document=document,
            version=version,
            clauses=clauses,
            entities=all_hits,
            fused_triples=fusion.triples,
        )
        batch_projection = project_batch(
            graph,
            tenant_id=tenant_id,
            project_id=document.project_id,
            batch=batch,
            fusion=fusion,
        )
    except Exception as exc:
        raise GraphProjectionError(
            f"图谱投影失败: {type(exc).__name__}: {exc}"
        ) from exc

    # 8) 收尾：版本状态、批次状态与文档当前版本
    versions.mark(
        version,
        parse_status="SUCCEEDED",
        page_count=parsed.page_count,
        paragraph_count=parsed.paragraph_count,
        clause_count=len(clauses),
        parser=parsed.parser,
        parse_duration_ms=parse_duration_ms,
    )
    BuildBatchRepository(session, tenant_id).update(batch, status="PROJECTED")
    DocumentRepository(session, tenant_id).set_current_version(document, version.id)
    session.flush()

    quality_gate["status"] = batch.status

    return {
        "documentId": document.id,
        "versionId": version.id,
        "versionNo": version.version_no,
        "parser": parsed.parser,
        "pageCount": parsed.page_count,
        "paragraphCount": parsed.paragraph_count,
        "parseDurationMs": parse_duration_ms,
        "clauseCount": len(clauses),
        "deletedClausesBeforeRetry": deleted,
        "entityCount": len(entities),
        "candidateTripleCount": len(all_candidates),
        "fusedTripleCount": len(fusion.triples),
        "extractor": RULE_EXTRACTOR,
        "graph": projection,
        "batchGraph": batch_projection,
        "qualityGate": quality_gate,
        "warnings": parsed.warnings,
    }
