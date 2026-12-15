"""检索、双引擎筛查、引用校验与融合结论仓储（均强制租户隔离）。"""

from __future__ import annotations

from typing import Any, Sequence

from sqlalchemy import func, or_, select

from compliance_core.models import (
    CitationCheck,
    Clause,
    ClauseValidity,
    Document,
    DocumentVersion,
    FusedFinding,
    ModelFinding,
    RetrievalHit,
    RetrievalRun,
    ScreeningRun,
)
from compliance_core.repositories.base import TenantScopedRepository


class RetrievalRunRepository(TenantScopedRepository):
    def create(self, **fields: Any) -> RetrievalRun:
        run = RetrievalRun(tenant_id=self.tenant_id, **fields)
        self.session.add(run)
        self.session.flush()
        return run

    def get(self, run_id: str) -> RetrievalRun | None:
        stmt = self._scoped(RetrievalRun).where(RetrievalRun.id == run_id)
        return self.session.scalars(stmt).one_or_none()

    def list_for_project(
        self, project_id: str, *, limit: int = 50, offset: int = 0
    ) -> list[RetrievalRun]:
        stmt = (
            self._scoped(RetrievalRun)
            .where(RetrievalRun.project_id == project_id)
            .order_by(RetrievalRun.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(self.session.scalars(stmt))

    def add_hits(self, run_id: str, rows: Sequence[dict[str, Any]]) -> list[RetrievalHit]:
        hits = [
            RetrievalHit(tenant_id=self.tenant_id, run_id=run_id, **row) for row in rows
        ]
        self.session.add_all(hits)
        self.session.flush()
        return hits

    def hits(self, run_id: str) -> list[RetrievalHit]:
        stmt = (
            self._scoped(RetrievalHit)
            .where(RetrievalHit.run_id == run_id)
            .order_by(RetrievalHit.rank)
        )
        return list(self.session.scalars(stmt))


class RetrievalCorpusRepository(TenantScopedRepository):
    """检索语料：条款 + 文档 + 版本 + 条款效力（一次查询取齐）。"""

    def list_clauses(
        self,
        *,
        project_id: str,
        document_ids: Sequence[str] | None = None,
        version_ids: Sequence[str] | None = None,
        clause_types: Sequence[str] | None = None,
        validity_status: str | None = "ACTIVE",
        limit: int = 5000,
    ) -> list[tuple[Clause, Document, DocumentVersion, ClauseValidity | None]]:
        stmt = (
            select(Clause, Document, DocumentVersion, ClauseValidity)
            .join(Document, Document.id == Clause.document_id)
            .join(DocumentVersion, DocumentVersion.id == Clause.version_id)
            .outerjoin(
                ClauseValidity,
                (ClauseValidity.clause_id == Clause.id)
                & (ClauseValidity.tenant_id == self.tenant_id),
            )
            .where(
                Clause.tenant_id == self.tenant_id,
                Document.tenant_id == self.tenant_id,
                DocumentVersion.tenant_id == self.tenant_id,
                Document.project_id == project_id,
            )
        )
        if document_ids:
            stmt = stmt.where(Clause.document_id.in_(list(document_ids)))
        if version_ids:
            stmt = stmt.where(Clause.version_id.in_(list(version_ids)))
        if clause_types:
            stmt = stmt.where(Clause.clause_type.in_(list(clause_types)))
        status = (validity_status or "ALL").upper()
        if status == "ACTIVE":
            stmt = stmt.where(
                or_(ClauseValidity.id.is_(None), ClauseValidity.status == "ACTIVE")
            )
        elif status == "REPEALED":
            stmt = stmt.where(ClauseValidity.status == "REPEALED")
        stmt = stmt.order_by(
            Document.created_at, DocumentVersion.version_no, Clause.ordinal
        ).limit(limit)
        return list(self.session.execute(stmt).all())

    def get_context(
        self, clause_id: str
    ) -> tuple[Clause, Document, DocumentVersion] | None:
        stmt = (
            select(Clause, Document, DocumentVersion)
            .join(Document, Document.id == Clause.document_id)
            .join(DocumentVersion, DocumentVersion.id == Clause.version_id)
            .where(
                Clause.tenant_id == self.tenant_id,
                Document.tenant_id == self.tenant_id,
                DocumentVersion.tenant_id == self.tenant_id,
                Clause.id == clause_id,
            )
        )
        return self.session.execute(stmt).one_or_none()

    def find_by_clause_no(
        self, *, document_id: str, clause_no: str, version_id: str | None = None
    ) -> tuple[Clause, Document, DocumentVersion] | None:
        stmt = (
            select(Clause, Document, DocumentVersion)
            .join(Document, Document.id == Clause.document_id)
            .join(DocumentVersion, DocumentVersion.id == Clause.version_id)
            .where(
                Clause.tenant_id == self.tenant_id,
                Document.tenant_id == self.tenant_id,
                DocumentVersion.tenant_id == self.tenant_id,
                Clause.document_id == document_id,
                Clause.clause_no == clause_no,
            )
        )
        if version_id:
            stmt = stmt.where(Clause.version_id == version_id)
        stmt = stmt.order_by(DocumentVersion.version_no.desc(), Clause.ordinal)
        return self.session.execute(stmt).first()


class ScreeningRunRepository(TenantScopedRepository):
    def create(self, **fields: Any) -> ScreeningRun:
        run = ScreeningRun(tenant_id=self.tenant_id, **fields)
        self.session.add(run)
        self.session.flush()
        return run

    def get(self, run_id: str) -> ScreeningRun | None:
        stmt = self._scoped(ScreeningRun).where(ScreeningRun.id == run_id)
        return self.session.scalars(stmt).one_or_none()

    def latest_for_job(self, job_id: str) -> ScreeningRun | None:
        stmt = (
            self._scoped(ScreeningRun)
            .where(ScreeningRun.job_id == job_id)
            .order_by(ScreeningRun.created_at.desc())
            .limit(1)
        )
        return self.session.scalars(stmt).first()

    def list_for_project(
        self,
        project_id: str,
        *,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ScreeningRun]:
        stmt = self._scoped(ScreeningRun).where(ScreeningRun.project_id == project_id)
        if status:
            stmt = stmt.where(ScreeningRun.status == status)
        stmt = (
            stmt.order_by(ScreeningRun.created_at.desc()).limit(limit).offset(offset)
        )
        return list(self.session.scalars(stmt))

    def update(self, run: ScreeningRun, **fields: Any) -> ScreeningRun:
        for key, value in fields.items():
            setattr(run, key, value)
        self.session.flush()
        return run


class ModelFindingRepository(TenantScopedRepository):
    def bulk_create(self, rows: Sequence[dict[str, Any]]) -> list[ModelFinding]:
        findings = [ModelFinding(tenant_id=self.tenant_id, **row) for row in rows]
        self.session.add_all(findings)
        self.session.flush()
        return findings

    def get(self, finding_id: str) -> ModelFinding | None:
        stmt = self._scoped(ModelFinding).where(ModelFinding.id == finding_id)
        return self.session.scalars(stmt).one_or_none()

    def list_for_run(self, run_id: str) -> list[ModelFinding]:
        stmt = (
            self._scoped(ModelFinding)
            .where(ModelFinding.screening_run_id == run_id)
            .order_by(ModelFinding.created_at)
        )
        return list(self.session.scalars(stmt))

    def list_for_project(
        self, project_id: str, *, limit: int = 200, offset: int = 0
    ) -> list[ModelFinding]:
        stmt = (
            self._scoped(ModelFinding)
            .where(ModelFinding.project_id == project_id)
            .order_by(ModelFinding.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(self.session.scalars(stmt))


class CitationCheckRepository(TenantScopedRepository):
    def bulk_create(self, rows: Sequence[dict[str, Any]]) -> list[CitationCheck]:
        checks = [CitationCheck(tenant_id=self.tenant_id, **row) for row in rows]
        self.session.add_all(checks)
        self.session.flush()
        return checks

    def list_for_run(self, run_id: str) -> list[CitationCheck]:
        stmt = (
            self._scoped(CitationCheck)
            .where(CitationCheck.screening_run_id == run_id)
            .order_by(CitationCheck.created_at)
        )
        return list(self.session.scalars(stmt))

    def list_for_fused(self, fused_finding_id: str) -> list[CitationCheck]:
        stmt = (
            self._scoped(CitationCheck)
            .where(CitationCheck.fused_finding_id == fused_finding_id)
            .order_by(CitationCheck.created_at)
        )
        return list(self.session.scalars(stmt))

    def count_for_run(self, run_id: str) -> int:
        stmt = (
            select(func.count())
            .select_from(CitationCheck)
            .where(
                CitationCheck.tenant_id == self.tenant_id,
                CitationCheck.screening_run_id == run_id,
            )
        )
        return int(self.session.scalar(stmt) or 0)


class FusedFindingRepository(TenantScopedRepository):
    def bulk_create(self, rows: Sequence[dict[str, Any]]) -> list[FusedFinding]:
        findings = [FusedFinding(tenant_id=self.tenant_id, **row) for row in rows]
        self.session.add_all(findings)
        self.session.flush()
        return findings

    def get(self, finding_id: str) -> FusedFinding | None:
        stmt = self._scoped(FusedFinding).where(FusedFinding.id == finding_id)
        return self.session.scalars(stmt).one_or_none()

    def list_for_run(self, run_id: str) -> list[FusedFinding]:
        stmt = (
            self._scoped(FusedFinding)
            .where(FusedFinding.screening_run_id == run_id)
            .order_by(FusedFinding.created_at)
        )
        return list(self.session.scalars(stmt))

    def list_for_project(
        self,
        project_id: str,
        *,
        status: str | None = None,
        risk_level: str | None = None,
        requires_review: bool | None = None,
        run_id: str | None = None,
        stage: str | None = None,
        review_decision: str | None = None,
        keyword: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[FusedFinding]:
        stmt = self._scoped(FusedFinding).where(FusedFinding.project_id == project_id)
        if status:
            stmt = stmt.where(FusedFinding.status == status)
        if risk_level:
            stmt = stmt.where(FusedFinding.risk_level == risk_level)
        if requires_review is not None:
            stmt = stmt.where(FusedFinding.requires_review.is_(requires_review))
        if run_id:
            stmt = stmt.where(FusedFinding.screening_run_id == run_id)
        if stage:
            stmt = stmt.where(FusedFinding.stage == stage)
        if review_decision:
            stmt = stmt.where(FusedFinding.review_decision == review_decision)
        if keyword:
            like = f"%{keyword}%"
            stmt = stmt.where(
                or_(
                    FusedFinding.object_key.like(like),
                    FusedFinding.finding_type.like(like),
                    FusedFinding.description.like(like),
                )
            )
        stmt = (
            stmt.order_by(FusedFinding.created_at.desc()).limit(limit).offset(offset)
        )
        return list(self.session.scalars(stmt))

    def update(self, finding: FusedFinding, **fields: Any) -> FusedFinding:
        for key, value in fields.items():
            setattr(finding, key, value)
        self.session.flush()
        return finding
