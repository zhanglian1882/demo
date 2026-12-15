"""接入流水线：读对象存储 → 解析 → 条款切分 → 规则抽取 → 落库 → 图谱投影。

由 Worker 的 `ingestion.pipeline` 处理器调用；每一步都在任务结果里留痕，
失败时抛异常，由调用方把版本置为 FAILED 并写入异常原因（异常队列＝parse_status=FAILED 的版本）。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from compliance_core.graph import GraphStore
from compliance_core.models import Document, DocumentVersion
from compliance_core.repositories import (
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
    fuse,
)
from compliance_knowledge.projection import project_document


class PipelineError(Exception):
    """流水线失败（不可恢复的输入问题或环境问题）。"""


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
    parsed = parse_document(data, version.original_filename, version.mime_type)

    # 3) 条款切分（先清空本版本旧条款，保证重试幂等）
    deleted = clauses_repo.delete_for_version(version.id)
    nodes = split_clauses(parsed, document_id=document.id)
    rows = build_rows(nodes)
    clauses = clauses_repo.bulk_create(version, rows)

    # 4) 规则抽取 + 融合
    extractor = RuleExtractor()
    all_hits = []
    all_candidates = []
    for clause in clauses:
        view = build_clause_view(clause, parsed.text)
        hits, candidates = extractor.extract(view, parsed)
        all_hits.extend(hits)
        all_candidates.extend(candidates)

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

    fused = fuse(all_candidates)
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
            "clause_id": item.clause_id,
            "triple_status": "FUSED",
            "subject_type": item.subject_type,
            "subject_value": item.subject_value,
            "predicate": item.predicate,
            "object_type": item.object_type,
            "object_value": item.object_value,
            "evidence": item.evidence,
            "confidence": item.confidence,
            "extractor": item.extractor,
        }
        for item in fused
    ]
    triples_repo.bulk_create(triple_rows)

    # 5) 图谱投影（派生视图，可重建）
    projection = project_document(
        graph,
        tenant_id=tenant_id,
        document=document,
        version=version,
        clauses=clauses,
        entities=all_hits,
        fused_triples=fused,
    )

    # 6) 收尾：版本状态与文档当前版本
    versions.mark(
        version,
        parse_status="SUCCEEDED",
        page_count=parsed.page_count,
        clause_count=len(clauses),
        parser=parsed.parser,
    )
    DocumentRepository(session, tenant_id).set_current_version(document, version.id)
    session.flush()

    return {
        "documentId": document.id,
        "versionId": version.id,
        "versionNo": version.version_no,
        "parser": parsed.parser,
        "pageCount": parsed.page_count,
        "clauseCount": len(clauses),
        "deletedClausesBeforeRetry": deleted,
        "entityCount": len(entities),
        "candidateTripleCount": len(all_candidates),
        "fusedTripleCount": len(fused),
        "extractor": RULE_EXTRACTOR,
        "graph": projection,
        "warnings": parsed.warnings,
    }
