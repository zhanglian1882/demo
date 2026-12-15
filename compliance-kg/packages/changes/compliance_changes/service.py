"""条款比对服务：版本比对、影响预览、变更集创建（差异/影响/快照一次落库）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from compliance_core.enums import ChangeSetStatus, ReviewStatus
from compliance_core.graph import GraphStore
from compliance_core.models import (
    ChangeSet,
    ChangeSetItem,
    Clause,
    ClauseDiff,
    Document,
    DocumentVersion,
    GraphSnapshot,
)
from compliance_core.repositories import (
    AuditLogRepository,
    ChangeSetItemRepository,
    ChangeSetRepository,
    ClauseDiffRepository,
    ClauseRepository,
)
from compliance_changes.changeset import capture_snapshot
from compliance_changes.diff import ClauseSnapshot, DiffResult, compute_diffs, summarize
from compliance_changes.impact import analyze_impact


def load_clause_snapshots(
    session: Session, tenant_id: str, version_id: str, *, articles_only: bool = True
) -> list[ClauseSnapshot]:
    rows = ClauseRepository(session, tenant_id).list_for_version(version_id)
    if articles_only:
        rows = [row for row in rows if row.clause_type == "ARTICLE"]
    return [ClauseSnapshot.from_row(row) for row in rows]


def compare_versions(
    session: Session,
    tenant_id: str,
    *,
    document: Document,
    from_version: DocumentVersion,
    to_version: DocumentVersion,
    articles_only: bool = True,
) -> list[DiffResult]:
    if from_version.id == to_version.id:
        raise ValueError("fromVersionId 与 toVersionId 不能相同")
    olds = load_clause_snapshots(session, tenant_id, from_version.id, articles_only=articles_only)
    news = load_clause_snapshots(session, tenant_id, to_version.id, articles_only=articles_only)
    return compute_diffs(olds, news)


def serialize_diff(result: DiffResult) -> dict[str, Any]:
    data = result.to_dict()
    data["fromTitle"] = [
        item.title or item.clause_no for item in result.from_clauses
    ]
    data["toTitle"] = [item.title or item.clause_no for item in result.to_clauses]
    data["fromContent"] = [item.content for item in result.from_clauses]
    data["toContent"] = [item.content for item in result.to_clauses]
    return data


@dataclass
class CreatedChangeSet:
    change_set: ChangeSet
    diffs: list[ClauseDiff]
    items: list[ChangeSetItem]
    snapshot: GraphSnapshot
    clause_map: dict[str, Clause]
    version_nos: dict[str, int]


def create_change_set(
    session: Session,
    graph: GraphStore,
    tenant_id: str,
    *,
    document: Document,
    from_version: DocumentVersion,
    to_version: DocumentVersion,
    title: str | None = None,
    actor_id: str | None = None,
) -> CreatedChangeSet:
    results = compare_versions(
        session, tenant_id, document=document, from_version=from_version, to_version=to_version
    )
    diff_summary = summarize(results)

    change_set = ChangeSetRepository(session, tenant_id).create(
        project_id=document.project_id,
        document_id=document.id,
        from_version_id=from_version.id,
        to_version_id=to_version.id,
        title=title or f"{document.title} v{from_version.version_no} → v{to_version.version_no}",
        status=ChangeSetStatus.DRAFT.value,
        summary={"diff": diff_summary},
        created_by=actor_id,
    )

    diffs_repo = ClauseDiffRepository(session, tenant_id)
    diff_rows: list[ClauseDiff] = []
    for result in results:
        diff_rows.append(
            diffs_repo.create(
                project_id=document.project_id,
                document_id=document.id,
                from_version_id=from_version.id,
                to_version_id=to_version.id,
                change_set_id=change_set.id,
                clause_no=result.clause_no,
                change_type=result.change_type,
                from_clause_ids=[item.clause_id for item in result.from_clauses],
                to_clause_ids=[item.clause_id for item in result.to_clauses],
                similarity=round(result.similarity, 4),
                needs_review=result.needs_review,
                review_status=ReviewStatus.PENDING.value,
                detail={
                    **result.detail,
                    "fromClauseNos": [item.clause_no for item in result.from_clauses],
                    "toClauseNos": [item.clause_no for item in result.to_clauses],
                    "fromContent": [item.content for item in result.from_clauses],
                    "toContent": [item.content for item in result.to_clauses],
                },
            )
        )

    clauses_repo = ClauseRepository(session, tenant_id)
    clause_map: dict[str, Clause] = {}
    for diff in diff_rows:
        for clause_id in [*diff.from_clause_ids, *diff.to_clause_ids]:
            if clause_id in clause_map:
                continue
            clause = clauses_repo.get(clause_id)
            if clause is not None:
                clause_map[clause_id] = clause

    impact = analyze_impact(
        session, tenant_id, document=document, diffs=results, changed_clauses=clause_map
    )
    items = ChangeSetItemRepository(session, tenant_id).bulk_create(
        change_set.id, impact["rows"]
    )

    version_nos = {
        from_version.id: from_version.version_no,
        to_version.id: to_version.version_no,
    }
    snapshot = capture_snapshot(
        session,
        graph,
        tenant_id,
        change_set=change_set,
        document_id=document.id,
        from_version_id=from_version.id,
        to_version_id=to_version.id,
        version_nos=version_nos,
        clause_ids=list(clause_map),
    )

    change_set.summary = {
        "diff": diff_summary,
        "impact": impact["summary"],
        "snapshot": {
            "id": snapshot.id,
            "digest": snapshot.digest,
            "nodes": snapshot.node_count,
            "edges": snapshot.edge_count,
            "clauseStates": snapshot.clause_count,
        },
    }
    session.flush()
    AuditLogRepository(session, tenant_id).record(
        action="change_set.created",
        object_type="ChangeSet",
        object_id=change_set.id,
        actor_id=actor_id,
        detail={
            "documentId": document.id,
            "fromVersionId": from_version.id,
            "toVersionId": to_version.id,
            "diff": diff_summary,
            "snapshotId": snapshot.id,
            "snapshotDigest": snapshot.digest,
        },
    )
    return CreatedChangeSet(
        change_set=change_set,
        diffs=diff_rows,
        items=items,
        snapshot=snapshot,
        clause_map=clause_map,
        version_nos=version_nos,
    )


__all__ = [
    "CreatedChangeSet",
    "compare_versions",
    "create_change_set",
    "load_clause_snapshots",
    "serialize_diff",
]
