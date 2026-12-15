"""变更集应用与回退：图谱快照、条款效力、索引占位、整体回滚。

关键语义：
- 应用前必须存在图谱快照（受影响子图 + 条款效力状态）；
- 应用在一个保存点内完成条款效力、图谱投影属性与索引占位写入，任一步失败整体回滚，
  同时把图库恢复为快照内容（图库不在数据库事务内，必须显式恢复）；
- 回退按快照恢复图库与条款效力，索引占位标记 REVERTED，写审计；
- 历史 Finding 全程只读，应用/回退都不会修改 Finding 或 InferenceTrace。
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from compliance_core.enums import (
    ChangeSetStatus,
    ClauseValidityStatus,
    IndexStatus,
    ReviewStatus,
)
from compliance_core.graph import GraphStore
from compliance_core.models import ChangeSet, Clause, ClauseDiff, GraphSnapshot
from compliance_core.repositories import (
    AuditLogRepository,
    ChangeSetRepository,
    ClauseValidityRepository,
    GraphSnapshotRepository,
    IndexOutboxRepository,
)

SNAPSHOT_LABELS = ("Document", "Clause", "Entity")


class ChangeSetError(Exception):
    def __init__(
        self, status: int, code: str, message: str, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details or {}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _canonical(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)


def _version_no_map(version_id: str, version_no: int, extra: dict[str, int]) -> dict[str, int]:
    mapping = dict(extra)
    mapping[version_id] = version_no
    return mapping


def capture_snapshot(
    session: Session,
    graph: GraphStore,
    tenant_id: str,
    *,
    change_set: ChangeSet,
    document_id: str,
    from_version_id: str,
    to_version_id: str,
    version_nos: dict[str, int],
    clause_ids: list[str],
    max_nodes: int = 2000,
) -> GraphSnapshot:
    """抓取受影响子图（两个版本的 Document/Clause/Entity 节点与它们之间的关系）。"""
    wanted_nos = set(version_nos.values())
    nodes: list[dict[str, Any]] = []
    keys: set[tuple[str, str]] = set()
    for label in SNAPSHOT_LABELS:
        for node in graph.list_nodes(tenant_id=tenant_id, label=label, limit=max_nodes):
            properties = node.properties or {}
            if properties.get("document_id") != document_id:
                continue
            try:
                version_no = int(properties.get("version_no", -1))
            except (TypeError, ValueError):
                version_no = -1
            if version_no not in wanted_nos:
                continue
            nodes.append(
                {
                    "label": node.label,
                    "key": node.key,
                    "properties": dict(properties),
                }
            )
            keys.add((node.label, node.key))

    edges: list[dict[str, Any]] = []
    seen_edges: set[tuple[str, str, str, str, str]] = set()
    for node in nodes:
        for edge in graph.neighbors(
            tenant_id=tenant_id, label=node["label"], key=node["key"]
        ):
            src = (edge.src_label, edge.src_key)
            dst = (edge.dst_label, edge.dst_key)
            if src not in keys or dst not in keys:
                continue
            marker = (edge.rel_type, edge.src_label, edge.src_key, edge.dst_label, edge.dst_key)
            if marker in seen_edges:
                continue
            seen_edges.add(marker)
            edges.append(edge.to_dict())

    validity_repo = ClauseValidityRepository(session, tenant_id)
    existing = {row.clause_id: row for row in validity_repo.list_for_clauses(clause_ids)}
    from compliance_core.repositories import ClauseRepository

    clause_repo = ClauseRepository(session, tenant_id)
    clause_states: list[dict[str, Any]] = []
    for clause_id in clause_ids:
        row = existing.get(clause_id)
        if row is not None:
            clause_states.append(
                {
                    "clauseId": row.clause_id,
                    "versionId": row.version_id,
                    "clauseNo": row.clause_no,
                    "status": row.status,
                    "changeSetId": row.change_set_id,
                    "implicit": False,
                }
            )
            continue
        clause = clause_repo.get(clause_id)
        if clause is None:
            continue
        # 没有效力行等价于默认 ACTIVE；同时记录 implicit=true，回退时不必凭空补行
        clause_states.append(
            {
                "clauseId": clause.id,
                "versionId": clause.version_id,
                "clauseNo": clause.clause_no,
                "status": ClauseValidityStatus.ACTIVE.value,
                "changeSetId": None,
                "implicit": True,
            }
        )

    payload = {
        "documentId": document_id,
        "fromVersionId": from_version_id,
        "toVersionId": to_version_id,
        "versionNos": sorted(wanted_nos),
        "capturedAt": _now().isoformat(),
        "nodes": nodes,
        "edges": edges,
        "clauseStates": clause_states,
    }
    digest = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
    snapshot = GraphSnapshotRepository(session, tenant_id).create(
        change_set_id=change_set.id,
        status="captured",
        payload=payload,
        digest=digest,
        node_count=len(nodes),
        edge_count=len(edges),
        clause_count=len(clause_states),
    )
    return snapshot


def restore_snapshot(
    graph: GraphStore, tenant_id: str, snapshot: GraphSnapshot
) -> dict[str, int]:
    """把快照中的节点/关系写回图库（先删除快照内节点，再按原属性重建）。

    删除再重建是必要的：应用变更集可能给节点新增 validity_status、change_set_id 等属性，
    仅 upsert 旧属性不会移除这些新增键，回退后图投影仍会残留变更痕迹。
    """
    payload = snapshot.payload or {}
    for node in payload.get("nodes", []):
        graph.delete_node(tenant_id=tenant_id, label=node["label"], key=node["key"])
    for node in payload.get("nodes", []):
        graph.upsert_node(
            tenant_id=tenant_id,
            label=node["label"],
            key=node["key"],
            properties=node.get("properties") or {},
        )
    for edge in payload.get("edges", []):
        graph.upsert_edge(
            tenant_id=tenant_id,
            rel_type=edge["type"],
            src_label=edge["sourceLabel"],
            src_key=edge["sourceKey"],
            dst_label=edge["targetLabel"],
            dst_key=edge["targetKey"],
            properties=edge.get("properties") or {},
        )
    return {
        "nodes": len(payload.get("nodes", [])),
        "edges": len(payload.get("edges", [])),
        "clauseStates": len(payload.get("clauseStates", [])),
    }


def _apply_validity(
    session: Session,
    tenant_id: str,
    change_set: ChangeSet,
    diffs: list[ClauseDiff],
    clause_map: dict[str, Clause],
) -> dict[str, int]:
    repo = ClauseValidityRepository(session, tenant_id)
    active = 0
    repealed = 0
    for diff in diffs:
        for clause_id in diff.from_clause_ids or []:
            clause = clause_map.get(clause_id)
            if clause is None:
                continue
            repo.upsert(
                document_id=clause.document_id,
                version_id=clause.version_id,
                clause_id=clause.id,
                clause_no=clause.clause_no,
                status=ClauseValidityStatus.REPEALED.value,
                change_set_id=change_set.id,
            )
            repealed += 1
        for clause_id in diff.to_clause_ids or []:
            clause = clause_map.get(clause_id)
            if clause is None:
                continue
            repo.upsert(
                document_id=clause.document_id,
                version_id=clause.version_id,
                clause_id=clause.id,
                clause_no=clause.clause_no,
                status=ClauseValidityStatus.ACTIVE.value,
                change_set_id=change_set.id,
            )
            active += 1
    return {"clausesActivated": active, "clausesRepealed": repealed}


def _apply_graph(
    graph: GraphStore,
    tenant_id: str,
    change_set: ChangeSet,
    diffs: list[ClauseDiff],
    clause_map: dict[str, Clause],
    version_nos: dict[str, int],
) -> dict[str, int]:
    """把条款效力状态写进图投影；不新增条款节点（投影已由 ingestion 写入）。"""
    updated = 0
    for diff in diffs:
        for clause_id in diff.from_clause_ids or []:
            clause = clause_map.get(clause_id)
            if clause is None:
                continue
            graph.upsert_node(
                tenant_id=tenant_id,
                label="Clause",
                key=clause.id,
                properties={
                    "validity_status": ClauseValidityStatus.REPEALED.value,
                    "change_set_id": change_set.id,
                    "clause_no": clause.clause_no,
                    "version_no": version_nos.get(clause.version_id, 0),
                },
            )
            updated += 1
        for clause_id in diff.to_clause_ids or []:
            clause = clause_map.get(clause_id)
            if clause is None:
                continue
            graph.upsert_node(
                tenant_id=tenant_id,
                label="Clause",
                key=clause.id,
                properties={
                    "validity_status": ClauseValidityStatus.ACTIVE.value,
                    "change_set_id": change_set.id,
                    "clause_no": clause.clause_no,
                    "version_no": version_nos.get(clause.version_id, 0),
                },
            )
            updated += 1
    if updated:
        graph.upsert_node(
            tenant_id=tenant_id,
            label="Document",
            key=f"{change_set.document_id}:v{version_nos.get(change_set.to_version_id, 0)}",
            properties={
                "latest_change_set_id": change_set.id,
                "validity_status": "ACTIVE",
            },
        )
    return {"graphNodesUpdated": updated}


def _write_index_placeholders(
    session: Session,
    tenant_id: str,
    change_set: ChangeSet,
    diffs: list[ClauseDiff],
    clause_map: dict[str, Clause],
) -> dict[str, int]:
    repo = IndexOutboxRepository(session, tenant_id)
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for diff in diffs:
        for clause_id in diff.to_clause_ids or []:
            clause = clause_map.get(clause_id)
            if clause is None or ("UPSERT", clause_id) in seen:
                continue
            seen.add(("UPSERT", clause_id))
            rows.append(
                {
                    "change_set_id": change_set.id,
                    "document_id": clause.document_id,
                    "version_id": clause.version_id,
                    "clause_id": clause.id,
                    "action": "UPSERT",
                    "target": "opensearch",
                    "status": IndexStatus.PENDING.value,
                    "payload": {
                        "clauseId": clause.id,
                        "clauseNo": clause.clause_no,
                        "versionId": clause.version_id,
                        "changeType": diff.change_type,
                    },
                }
            )
        for clause_id in diff.from_clause_ids or []:
            clause = clause_map.get(clause_id)
            if clause is None or ("DELETE", clause_id) in seen:
                continue
            seen.add(("DELETE", clause_id))
            rows.append(
                {
                    "change_set_id": change_set.id,
                    "document_id": clause.document_id,
                    "version_id": clause.version_id,
                    "clause_id": clause.id,
                    "action": "DELETE",
                    "target": "opensearch",
                    "status": IndexStatus.PENDING.value,
                    "payload": {
                        "clauseId": clause.id,
                        "clauseNo": clause.clause_no,
                        "versionId": clause.version_id,
                        "changeType": diff.change_type,
                    },
                }
            )
    repo.bulk_create(rows)
    return {"indexPlaceholders": len(rows)}


def apply_change_set(
    session: Session,
    graph: GraphStore,
    tenant_id: str,
    *,
    change_set: ChangeSet,
    diffs: list[ClauseDiff],
    snapshot: GraphSnapshot,
    clause_map: dict[str, Clause],
    version_nos: dict[str, int],
    actor_id: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    if change_set.status == ChangeSetStatus.APPLIED.value:
        return {
            "alreadyApplied": True,
            "changeSetId": change_set.id,
            "status": change_set.status,
            "appliedAt": change_set.applied_at.isoformat() if change_set.applied_at else None,
        }
    if change_set.status == ChangeSetStatus.ROLLED_BACK.value:
        raise ChangeSetError(
            409,
            "CHANGE_SET_ROLLED_BACK",
            "变更集已回退，不能再次应用；请重新创建变更集",
        )

    pending = [
        diff
        for diff in diffs
        if diff.needs_review
        and diff.review_status == "pending"
    ]
    if pending and not force:
        raise ChangeSetError(
            409,
            "NEEDS_REVIEW",
            f"存在 {len(pending)} 条待人工确认的差异，确认后才能应用变更集",
            {
                "pending": [
                    {
                        "diffId": diff.id,
                        "clauseNo": diff.clause_no,
                        "changeType": diff.change_type,
                    }
                    for diff in pending
                ]
            },
        )

    stats: dict[str, Any] = {}
    # 人工驳回的差异不参与应用（例如不认可拆分/合并锚定时保持旧条款效力）
    applicable = [
        diff
        for diff in diffs
        if diff.review_status != ReviewStatus.REJECTED.value
    ]
    try:
        with session.begin_nested():
            stats.update(_apply_validity(session, tenant_id, change_set, applicable, clause_map))
            stats.update(
                _apply_graph(graph, tenant_id, change_set, applicable, clause_map, version_nos)
            )
            stats.update(
                _write_index_placeholders(session, tenant_id, change_set, applicable, clause_map)
            )
            ChangeSetRepository(session, tenant_id).set_status(
                change_set,
                ChangeSetStatus.APPLIED.value,
                actor_id=actor_id,
                at=_now(),
                error_message=None,
            )
            AuditLogRepository(session, tenant_id).record(
                action="change_set.applied",
                object_type="ChangeSet",
                object_id=change_set.id,
                actor_id=actor_id,
                detail={
                    "documentId": change_set.document_id,
                    "fromVersionId": change_set.from_version_id,
                    "toVersionId": change_set.to_version_id,
                    "diffCount": len(applicable),
                    "rejectedSkipped": len(diffs) - len(applicable),
                    "snapshotId": snapshot.id,
                    **stats,
                },
            )
    except Exception as exc:  # noqa: BLE001 - 任一步失败都要恢复图库
        restore_snapshot(graph, tenant_id, snapshot)
        raise ChangeSetError(
            500,
            "CHANGE_SET_APPLY_FAILED",
            f"变更集应用失败，已按快照整体回滚：{type(exc).__name__}: {exc}",
            {"snapshotId": snapshot.id},
        ) from exc

    return {
        "alreadyApplied": False,
        "changeSetId": change_set.id,
        "status": change_set.status,
        "snapshotId": snapshot.id,
        **stats,
    }


def rollback_change_set(
    session: Session,
    graph: GraphStore,
    tenant_id: str,
    *,
    change_set: ChangeSet,
    snapshot: GraphSnapshot | None,
    actor_id: str | None = None,
) -> dict[str, Any]:
    if change_set.status == ChangeSetStatus.ROLLED_BACK.value:
        return {
            "alreadyRolledBack": True,
            "changeSetId": change_set.id,
            "status": change_set.status,
            "rolledBackAt": (
                change_set.rolled_back_at.isoformat() if change_set.rolled_back_at else None
            ),
        }
    if change_set.status != ChangeSetStatus.APPLIED.value:
        raise ChangeSetError(
            409,
            "CHANGE_SET_NOT_APPLIED",
            "只有已应用的变更集才能回退",
            {"status": change_set.status},
        )
    if snapshot is None:
        raise ChangeSetError(
            409,
            "SNAPSHOT_MISSING",
            "变更集缺少图谱快照，无法回退",
        )

    restored = restore_snapshot(graph, tenant_id, snapshot)

    validity_repo = ClauseValidityRepository(session, tenant_id)
    removed = validity_repo.delete_for_change_set(change_set.id)
    restored_states = 0
    for state in (snapshot.payload or {}).get("clauseStates", []):
        if state.get("implicit"):
            # 快照前的默认状态（无显式效力行），回退时无需补行
            continue
        validity_repo.upsert(
            document_id=change_set.document_id,
            version_id=state["versionId"],
            clause_id=state["clauseId"],
            clause_no=state["clauseNo"],
            status=state["status"],
            change_set_id=state.get("changeSetId"),
        )
        restored_states += 1

    indexes = IndexOutboxRepository(session, tenant_id).revert_for_set(change_set.id)
    GraphSnapshotRepository(session, tenant_id).mark_restored(snapshot, _now())
    ChangeSetRepository(session, tenant_id).set_status(
        change_set,
        ChangeSetStatus.ROLLED_BACK.value,
        actor_id=actor_id,
        at=_now(),
        error_message=None,
    )
    AuditLogRepository(session, tenant_id).record(
        action="change_set.rolled_back",
        object_type="ChangeSet",
        object_id=change_set.id,
        actor_id=actor_id,
        detail={
            "documentId": change_set.document_id,
            "snapshotId": snapshot.id,
            "snapshotDigest": snapshot.digest,
            "restored": restored,
            "validityRowsRemoved": removed,
            "validityStatesRestored": restored_states,
            "indexesReverted": indexes,
            "findingsChanged": 0,
        },
    )
    return {
        "alreadyRolledBack": False,
        "changeSetId": change_set.id,
        "status": change_set.status,
        "snapshotId": snapshot.id,
        "restored": restored,
        "validityRowsRemoved": removed,
        "validityStatesRestored": restored_states,
        "indexesReverted": indexes,
        "findingsChanged": 0,
    }


__all__ = [
    "ChangeSetError",
    "apply_change_set",
    "capture_snapshot",
    "restore_snapshot",
    "rollback_change_set",
]
