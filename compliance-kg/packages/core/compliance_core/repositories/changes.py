"""动态更新仓储（租户隔离）：差异、变更集、影响项、快照、条款效力、索引占位。"""

from __future__ import annotations

from typing import Any, Sequence

from sqlalchemy import delete, func, select

from compliance_core.enums import ChangeSetStatus, ReviewStatus
from compliance_core.models import (
    ChangeSet,
    ChangeSetItem,
    ClauseDiff,
    ClauseValidity,
    GraphSnapshot,
    IndexOutbox,
)
from compliance_core.repositories.base import TenantScopedRepository


class ClauseDiffRepository(TenantScopedRepository):
    def create(self, **fields: Any) -> ClauseDiff:
        row = ClauseDiff(tenant_id=self.tenant_id, **fields)
        self.session.add(row)
        self.session.flush()
        return row

    def get(self, diff_id: str) -> ClauseDiff | None:
        stmt = self._scoped(ClauseDiff).where(ClauseDiff.id == diff_id)
        return self.session.scalars(stmt).one_or_none()

    def list(
        self,
        *,
        change_set_id: str | None = None,
        document_id: str | None = None,
        from_version_id: str | None = None,
        to_version_id: str | None = None,
        needs_review: bool | None = None,
        review_status: str | None = None,
        change_type: str | None = None,
        limit: int = 500,
        offset: int = 0,
    ) -> list[ClauseDiff]:
        stmt = self._scoped(ClauseDiff)
        if change_set_id:
            stmt = stmt.where(ClauseDiff.change_set_id == change_set_id)
        if document_id:
            stmt = stmt.where(ClauseDiff.document_id == document_id)
        if from_version_id:
            stmt = stmt.where(ClauseDiff.from_version_id == from_version_id)
        if to_version_id:
            stmt = stmt.where(ClauseDiff.to_version_id == to_version_id)
        if needs_review is not None:
            stmt = stmt.where(ClauseDiff.needs_review == needs_review)
        if review_status:
            stmt = stmt.where(ClauseDiff.review_status == review_status)
        if change_type:
            stmt = stmt.where(ClauseDiff.change_type == change_type)
        stmt = stmt.order_by(ClauseDiff.created_at, ClauseDiff.clause_no).limit(limit).offset(offset)
        return list(self.session.scalars(stmt))

    def pending_review_for_versions(
        self, *, from_version_id: str, to_version_id: str
    ) -> list[ClauseDiff]:
        stmt = (
            self._scoped(ClauseDiff)
            .where(
                ClauseDiff.from_version_id == from_version_id,
                ClauseDiff.to_version_id == to_version_id,
                ClauseDiff.needs_review.is_(True),
                ClauseDiff.review_status == ReviewStatus.PENDING.value,
            )
            .order_by(ClauseDiff.clause_no)
        )
        return list(self.session.scalars(stmt))

    def mark_reviewed(
        self,
        row: ClauseDiff,
        *,
        decision: str,
        note: str | None,
        actor_id: str | None,
        reviewed_at: Any,
    ) -> ClauseDiff:
        row.review_status = decision
        row.review_note = note
        row.reviewed_by = actor_id
        row.reviewed_at = reviewed_at
        self.session.flush()
        return row


class ChangeSetRepository(TenantScopedRepository):
    def create(self, **fields: Any) -> ChangeSet:
        row = ChangeSet(tenant_id=self.tenant_id, **fields)
        self.session.add(row)
        self.session.flush()
        return row

    def get(self, change_set_id: str) -> ChangeSet | None:
        stmt = self._scoped(ChangeSet).where(ChangeSet.id == change_set_id)
        return self.session.scalars(stmt).one_or_none()

    def list(
        self,
        *,
        document_id: str | None = None,
        project_id: str | None = None,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[ChangeSet]:
        stmt = self._scoped(ChangeSet)
        if document_id:
            stmt = stmt.where(ChangeSet.document_id == document_id)
        if project_id:
            stmt = stmt.where(ChangeSet.project_id == project_id)
        if status:
            stmt = stmt.where(ChangeSet.status == status)
        stmt = stmt.order_by(ChangeSet.created_at.desc()).limit(limit).offset(offset)
        return list(self.session.scalars(stmt))

    def find_draft(
        self, *, document_id: str, from_version_id: str, to_version_id: str
    ) -> ChangeSet | None:
        stmt = (
            self._scoped(ChangeSet)
            .where(
                ChangeSet.document_id == document_id,
                ChangeSet.from_version_id == from_version_id,
                ChangeSet.to_version_id == to_version_id,
                ChangeSet.status == ChangeSetStatus.DRAFT.value,
            )
            .order_by(ChangeSet.created_at.desc())
            .limit(1)
        )
        return self.session.scalars(stmt).first()

    def set_status(
        self,
        row: ChangeSet,
        status: str,
        *,
        actor_id: str | None = None,
        at: Any = None,
        error_message: str | None = None,
    ) -> ChangeSet:
        row.status = status
        row.error_message = error_message
        if status == ChangeSetStatus.APPLIED.value:
            row.applied_by = actor_id
            row.applied_at = at
        if status == ChangeSetStatus.ROLLED_BACK.value:
            row.rolled_back_by = actor_id
            row.rolled_back_at = at
        self.session.flush()
        return row


class ChangeSetItemRepository(TenantScopedRepository):
    def bulk_create(
        self, change_set_id: str, items: Sequence[dict[str, Any]]
    ) -> list[ChangeSetItem]:
        rows = [
            ChangeSetItem(tenant_id=self.tenant_id, change_set_id=change_set_id, **item)
            for item in items
        ]
        self.session.add_all(rows)
        self.session.flush()
        return rows

    def list_for_set(self, change_set_id: str) -> list[ChangeSetItem]:
        stmt = (
            self._scoped(ChangeSetItem)
            .where(ChangeSetItem.change_set_id == change_set_id)
            .order_by(ChangeSetItem.item_type, ChangeSetItem.label)
        )
        return list(self.session.scalars(stmt))


class GraphSnapshotRepository(TenantScopedRepository):
    def create(self, **fields: Any) -> GraphSnapshot:
        row = GraphSnapshot(tenant_id=self.tenant_id, **fields)
        self.session.add(row)
        self.session.flush()
        return row

    def get(self, snapshot_id: str) -> GraphSnapshot | None:
        stmt = self._scoped(GraphSnapshot).where(GraphSnapshot.id == snapshot_id)
        return self.session.scalars(stmt).one_or_none()

    def latest_for_set(self, change_set_id: str) -> GraphSnapshot | None:
        stmt = (
            self._scoped(GraphSnapshot)
            .where(GraphSnapshot.change_set_id == change_set_id)
            .order_by(GraphSnapshot.created_at.desc())
            .limit(1)
        )
        return self.session.scalars(stmt).first()

    def list(
        self,
        *,
        change_set_id: str | None = None,
        document_id: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[GraphSnapshot]:
        stmt = self._scoped(GraphSnapshot)
        if change_set_id:
            stmt = stmt.where(GraphSnapshot.change_set_id == change_set_id)
        stmt = stmt.order_by(GraphSnapshot.created_at.desc()).limit(limit).offset(offset)
        rows = list(self.session.scalars(stmt))
        if document_id:
            rows = [
                row
                for row in rows
                if (row.payload or {}).get("documentId") == document_id
            ]
        return rows

    def mark_restored(self, row: GraphSnapshot, at: Any) -> GraphSnapshot:
        row.status = "restored"
        row.restored_at = at
        self.session.flush()
        return row


class ClauseValidityRepository(TenantScopedRepository):
    def get_for_clause(self, clause_id: str) -> ClauseValidity | None:
        stmt = self._scoped(ClauseValidity).where(ClauseValidity.clause_id == clause_id)
        return self.session.scalars(stmt).one_or_none()

    def list_for_document(self, document_id: str) -> list[ClauseValidity]:
        stmt = (
            self._scoped(ClauseValidity)
            .where(ClauseValidity.document_id == document_id)
            .order_by(ClauseValidity.clause_no)
        )
        return list(self.session.scalars(stmt))

    def list_for_clauses(self, clause_ids: Sequence[str]) -> list[ClauseValidity]:
        if not clause_ids:
            return []
        stmt = self._scoped(ClauseValidity).where(
            ClauseValidity.clause_id.in_(list(clause_ids))
        )
        return list(self.session.scalars(stmt))

    def upsert(
        self,
        *,
        document_id: str,
        version_id: str,
        clause_id: str,
        clause_no: str,
        status: str,
        change_set_id: str | None,
    ) -> ClauseValidity:
        row = self.get_for_clause(clause_id)
        if row is None:
            row = ClauseValidity(
                tenant_id=self.tenant_id,
                document_id=document_id,
                version_id=version_id,
                clause_id=clause_id,
                clause_no=clause_no,
                status=status,
                change_set_id=change_set_id,
            )
            self.session.add(row)
        else:
            row.status = status
            row.change_set_id = change_set_id
        self.session.flush()
        return row

    def delete_for_change_set(self, change_set_id: str) -> int:
        result = self.session.execute(
            delete(ClauseValidity).where(
                ClauseValidity.tenant_id == self.tenant_id,
                ClauseValidity.change_set_id == change_set_id,
            )
        )
        self.session.flush()
        return int(result.rowcount or 0)

    def count_for_document(self, document_id: str, *, status: str | None = None) -> int:
        stmt = (
            select(func.count())
            .select_from(ClauseValidity)
            .where(
                ClauseValidity.tenant_id == self.tenant_id,
                ClauseValidity.document_id == document_id,
            )
        )
        if status:
            stmt = stmt.where(ClauseValidity.status == status)
        return int(self.session.scalar(stmt) or 0)


class IndexOutboxRepository(TenantScopedRepository):
    def bulk_create(self, rows: Sequence[dict[str, Any]]) -> list[IndexOutbox]:
        items = [IndexOutbox(tenant_id=self.tenant_id, **row) for row in rows]
        self.session.add_all(items)
        self.session.flush()
        return items

    def list_for_set(self, change_set_id: str) -> list[IndexOutbox]:
        stmt = (
            self._scoped(IndexOutbox)
            .where(IndexOutbox.change_set_id == change_set_id)
            .order_by(IndexOutbox.created_at)
        )
        return list(self.session.scalars(stmt))

    def count_for_set(self, change_set_id: str) -> int:
        stmt = (
            select(func.count())
            .select_from(IndexOutbox)
            .where(
                IndexOutbox.tenant_id == self.tenant_id,
                IndexOutbox.change_set_id == change_set_id,
            )
        )
        return int(self.session.scalar(stmt) or 0)

    def revert_for_set(self, change_set_id: str) -> int:
        rows = self.list_for_set(change_set_id)
        for row in rows:
            row.status = "REVERTED"
        self.session.flush()
        return len(rows)
