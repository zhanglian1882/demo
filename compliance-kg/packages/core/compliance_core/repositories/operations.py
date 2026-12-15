"""复核、报告、审批与导出记录仓储（均强制租户隔离）。"""

from __future__ import annotations

from typing import Any, Sequence

from sqlalchemy import func, select

from compliance_core.models import (
    Report,
    ReportApproval,
    ReportExport,
    ReportVersion,
    ReviewBatch,
    ReviewRecord,
)
from compliance_core.repositories.base import TenantScopedRepository


class ReviewBatchRepository(TenantScopedRepository):
    def create(self, **fields: Any) -> ReviewBatch:
        row = ReviewBatch(tenant_id=self.tenant_id, **fields)
        self.session.add(row)
        self.session.flush()
        return row

    def get(self, batch_id: str) -> ReviewBatch | None:
        stmt = self._scoped(ReviewBatch).where(ReviewBatch.id == batch_id)
        return self.session.scalars(stmt).one_or_none()

    def list_for_project(
        self, project_id: str, *, limit: int = 50, offset: int = 0
    ) -> list[ReviewBatch]:
        stmt = (
            self._scoped(ReviewBatch)
            .where(ReviewBatch.project_id == project_id)
            .order_by(ReviewBatch.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(self.session.scalars(stmt))


class ReviewRecordRepository(TenantScopedRepository):
    def create(self, **fields: Any) -> ReviewRecord:
        row = ReviewRecord(tenant_id=self.tenant_id, **fields)
        self.session.add(row)
        self.session.flush()
        return row

    def list_for_target(self, target_type: str, target_id: str) -> list[ReviewRecord]:
        stmt = (
            self._scoped(ReviewRecord)
            .where(
                ReviewRecord.target_type == target_type,
                ReviewRecord.target_id == target_id,
            )
            .order_by(ReviewRecord.created_at)
        )
        return list(self.session.scalars(stmt))

    def latest_for_target(self, target_type: str, target_id: str) -> ReviewRecord | None:
        stmt = (
            self._scoped(ReviewRecord)
            .where(
                ReviewRecord.target_type == target_type,
                ReviewRecord.target_id == target_id,
            )
            .order_by(ReviewRecord.created_at.desc())
            .limit(1)
        )
        return self.session.scalars(stmt).first()

    def list_for_batch(self, batch_id: str) -> list[ReviewRecord]:
        stmt = (
            self._scoped(ReviewRecord)
            .where(ReviewRecord.batch_id == batch_id)
            .order_by(ReviewRecord.created_at)
        )
        return list(self.session.scalars(stmt))

    def list_for_project(
        self,
        project_id: str,
        *,
        action: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[ReviewRecord]:
        stmt = self._scoped(ReviewRecord).where(ReviewRecord.project_id == project_id)
        if action:
            stmt = stmt.where(ReviewRecord.action == action)
        stmt = stmt.order_by(ReviewRecord.created_at.desc()).limit(limit).offset(offset)
        return list(self.session.scalars(stmt))

    def count_for_project(self, project_id: str) -> int:
        stmt = (
            select(func.count())
            .select_from(ReviewRecord)
            .where(
                ReviewRecord.tenant_id == self.tenant_id,
                ReviewRecord.project_id == project_id,
            )
        )
        return int(self.session.scalar(stmt) or 0)


class ReportRepository(TenantScopedRepository):
    def create(self, **fields: Any) -> Report:
        row = Report(tenant_id=self.tenant_id, **fields)
        self.session.add(row)
        self.session.flush()
        return row

    def get(self, report_id: str) -> Report | None:
        stmt = self._scoped(Report).where(Report.id == report_id)
        return self.session.scalars(stmt).one_or_none()

    def list_for_project(
        self,
        project_id: str,
        *,
        status: str | None = None,
        template_id: str | None = None,
        report_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Report]:
        stmt = self._scoped(Report).where(Report.project_id == project_id)
        if status:
            stmt = stmt.where(Report.status == status)
        if template_id:
            stmt = stmt.where(Report.template_id == template_id)
        if report_type:
            stmt = stmt.where(Report.report_type == report_type)
        stmt = stmt.order_by(Report.created_at.desc()).limit(limit).offset(offset)
        return list(self.session.scalars(stmt))

    def update(self, report: Report, **fields: Any) -> Report:
        for key, value in fields.items():
            setattr(report, key, value)
        self.session.flush()
        return report

    def next_version_no(self, report_id: str) -> int:
        stmt = select(func.max(ReportVersion.version_no)).where(
            ReportVersion.tenant_id == self.tenant_id,
            ReportVersion.report_id == report_id,
        )
        return int(self.session.scalar(stmt) or 0) + 1


class ReportVersionRepository(TenantScopedRepository):
    def create(self, **fields: Any) -> ReportVersion:
        row = ReportVersion(tenant_id=self.tenant_id, **fields)
        self.session.add(row)
        self.session.flush()
        return row

    def get(self, version_id: str) -> ReportVersion | None:
        stmt = self._scoped(ReportVersion).where(ReportVersion.id == version_id)
        return self.session.scalars(stmt).one_or_none()

    def list_for_report(self, report_id: str) -> list[ReportVersion]:
        stmt = (
            self._scoped(ReportVersion)
            .where(ReportVersion.report_id == report_id)
            .order_by(ReportVersion.version_no.desc())
        )
        return list(self.session.scalars(stmt))

    def latest_for_report(self, report_id: str) -> ReportVersion | None:
        stmt = (
            self._scoped(ReportVersion)
            .where(ReportVersion.report_id == report_id)
            .order_by(ReportVersion.version_no.desc())
            .limit(1)
        )
        return self.session.scalars(stmt).first()


class ReportApprovalRepository(TenantScopedRepository):
    def create(self, **fields: Any) -> ReportApproval:
        row = ReportApproval(tenant_id=self.tenant_id, **fields)
        self.session.add(row)
        self.session.flush()
        return row

    def list_for_report(self, report_id: str) -> list[ReportApproval]:
        stmt = (
            self._scoped(ReportApproval)
            .where(ReportApproval.report_id == report_id)
            .order_by(ReportApproval.created_at)
        )
        return list(self.session.scalars(stmt))


class ReportExportRepository(TenantScopedRepository):
    def create(self, **fields: Any) -> ReportExport:
        row = ReportExport(tenant_id=self.tenant_id, **fields)
        self.session.add(row)
        self.session.flush()
        return row

    def get(self, export_id: str) -> ReportExport | None:
        stmt = self._scoped(ReportExport).where(ReportExport.id == export_id)
        return self.session.scalars(stmt).one_or_none()

    def list_for_report(self, report_id: str) -> list[ReportExport]:
        stmt = (
            self._scoped(ReportExport)
            .where(ReportExport.report_id == report_id)
            .order_by(ReportExport.created_at.desc())
        )
        return list(self.session.scalars(stmt))

    def list_for_project(
        self,
        project_id: str,
        *,
        report_id: str | None = None,
        export_format: str | None = None,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[ReportExport]:
        stmt = self._scoped(ReportExport).where(ReportExport.project_id == project_id)
        if report_id:
            stmt = stmt.where(ReportExport.report_id == report_id)
        if export_format:
            stmt = stmt.where(ReportExport.format == export_format)
        if status:
            stmt = stmt.where(ReportExport.status == status)
        stmt = stmt.order_by(ReportExport.created_at.desc()).limit(limit).offset(offset)
        return list(self.session.scalars(stmt))

    def bulk_create(self, rows: Sequence[dict[str, Any]]) -> list[ReportExport]:
        items = [ReportExport(tenant_id=self.tenant_id, **row) for row in rows]
        self.session.add_all(items)
        self.session.flush()
        return items
