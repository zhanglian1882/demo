"""本体、批次、质量报告与融合裁决仓储。

本体是全局契约（不按租户过滤）；批次/报告/融合结果继承 TenantScopedRepository，
所有查询强制带 tenant_id，跨租户表现为"找不到"。
"""

from __future__ import annotations

from typing import Any, Sequence

from sqlalchemy import delete, func, select

from compliance_core.models import (
    BuildBatch,
    EntityAlias,
    EntityMergeRecord,
    FusionCandidate,
    FusionDecision,
    OntologyConstraintDefinition,
    OntologyEntityType,
    OntologyPropertyDefinition,
    OntologyRelationType,
    OntologyVersion,
    ValidationIssue,
    ValidationReport,
)
from compliance_core.models.base import utcnow
from compliance_core.repositories.base import TenantScopedRepository
from compliance_quality.ontology import OntologyDefinition


class OntologyRepository:
    """本体版本仓储（全局，不分租户）。"""

    def __init__(self, session) -> None:
        self.session = session

    def get(self, version_id: str) -> OntologyVersion | None:
        return self.session.get(OntologyVersion, version_id)

    def find(self, domain_pack: str, version: str) -> OntologyVersion | None:
        stmt = select(OntologyVersion).where(
            OntologyVersion.domain_pack == domain_pack,
            OntologyVersion.version == version,
        )
        return self.session.scalars(stmt).one_or_none()

    def latest_published(self, domain_pack: str) -> OntologyVersion | None:
        stmt = (
            select(OntologyVersion)
            .where(
                OntologyVersion.domain_pack == domain_pack,
                OntologyVersion.status == "published",
            )
            .order_by(OntologyVersion.published_at.desc(), OntologyVersion.created_at.desc())
            .limit(1)
        )
        return self.session.scalars(stmt).first()

    def list_versions(self, domain_pack: str, *, limit: int = 50) -> list[OntologyVersion]:
        stmt = (
            select(OntologyVersion)
            .where(OntologyVersion.domain_pack == domain_pack)
            .order_by(OntologyVersion.created_at.desc())
            .limit(limit)
        )
        return list(self.session.scalars(stmt))

    def entity_types(self, version_id: str) -> list[OntologyEntityType]:
        stmt = (
            select(OntologyEntityType)
            .where(OntologyEntityType.ontology_version_id == version_id)
            .order_by(OntologyEntityType.name)
        )
        return list(self.session.scalars(stmt))

    def properties(self, version_id: str) -> list[OntologyPropertyDefinition]:
        stmt = (
            select(OntologyPropertyDefinition)
            .where(OntologyPropertyDefinition.ontology_version_id == version_id)
            .order_by(
                OntologyPropertyDefinition.entity_type,
                OntologyPropertyDefinition.name,
            )
        )
        return list(self.session.scalars(stmt))

    def relation_types(self, version_id: str) -> list[OntologyRelationType]:
        stmt = (
            select(OntologyRelationType)
            .where(OntologyRelationType.ontology_version_id == version_id)
            .order_by(OntologyRelationType.name)
        )
        return list(self.session.scalars(stmt))

    def constraints(self, version_id: str) -> list[OntologyConstraintDefinition]:
        stmt = (
            select(OntologyConstraintDefinition)
            .where(OntologyConstraintDefinition.ontology_version_id == version_id)
            .order_by(OntologyConstraintDefinition.code)
        )
        return list(self.session.scalars(stmt))

    def create_version(
        self,
        definition: OntologyDefinition,
        *,
        status: str = "draft",
        compatibility: dict[str, Any] | None = None,
        note: str | None = None,
        actor_id: str | None = None,
    ) -> OntologyVersion:
        """写入一份完整本体定义（版本 + 实体类型 + 属性 + 关系 + 约束）。"""
        version = OntologyVersion(
            domain_pack=definition.domain_pack,
            version=definition.version,
            status=status,
            checksum=definition.checksum,
            definition=definition.to_dict(),
            compatibility=compatibility or {},
            note=note,
            published_at=utcnow() if status == "published" else None,
            published_by=actor_id if status == "published" else None,
        )
        self.session.add(version)
        self.session.flush()

        for entity in definition.entity_types.values():
            self.session.add(
                OntologyEntityType(
                    ontology_version_id=version.id,
                    name=entity.name,
                    display_name=entity.display_name,
                    profile=entity.profile,
                    business_key=entity.business_key,
                    business_key_pattern=entity.business_key_pattern,
                    required_properties=list(entity.required_properties),
                    description=entity.description,
                )
            )
            for prop in entity.properties.values():
                self.session.add(
                    OntologyPropertyDefinition(
                        ontology_version_id=version.id,
                        entity_type=entity.name,
                        name=prop.name,
                        display_name=prop.display_name,
                        data_type=prop.data_type,
                        required=prop.required,
                        enum_values=list(prop.enum_values),
                        pattern=prop.pattern,
                        min_value=prop.min_value,
                        max_value=prop.max_value,
                        description=prop.description,
                    )
                )
        for relation in definition.relation_types.values():
            self.session.add(
                OntologyRelationType(
                    ontology_version_id=version.id,
                    name=relation.name,
                    display_name=relation.display_name,
                    source_type=relation.source_type,
                    target_type=relation.target_type,
                    cardinality=relation.cardinality,
                    required_properties=list(relation.required_properties),
                )
            )
        for constraint in definition.constraints:
            self.session.add(
                OntologyConstraintDefinition(
                    ontology_version_id=version.id,
                    code=constraint.code,
                    target_type=constraint.target_type,
                    kind=constraint.kind,
                    field=constraint.field,
                    expression=constraint.expression,
                    severity=constraint.severity,
                    message=constraint.message,
                )
            )
        self.session.flush()
        return version


class BuildBatchRepository(TenantScopedRepository):
    def create(
        self,
        *,
        project_id: str,
        source: str,
        source_name: str | None = None,
        document_id: str | None = None,
        version_id: str | None = None,
        ontology_version_id: str | None = None,
        job_id: str | None = None,
        payload: dict[str, Any] | None = None,
        created_by: str | None = None,
    ) -> BuildBatch:
        batch = BuildBatch(
            tenant_id=self.tenant_id,
            project_id=project_id,
            source=source,
            source_name=source_name,
            document_id=document_id,
            version_id=version_id,
            ontology_version_id=ontology_version_id,
            job_id=job_id,
            status="RECEIVED",
            payload=payload,
            created_by=created_by,
        )
        self.session.add(batch)
        self.session.flush()
        return batch

    def get(self, batch_id: str) -> BuildBatch | None:
        stmt = self._scoped(BuildBatch).where(BuildBatch.id == batch_id)
        return self.session.scalars(stmt).one_or_none()

    def list_for_project(
        self,
        project_id: str,
        *,
        status: str | None = None,
        document_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[BuildBatch]:
        stmt = self._scoped(BuildBatch).where(BuildBatch.project_id == project_id)
        if status:
            stmt = stmt.where(BuildBatch.status == status)
        if document_id:
            stmt = stmt.where(BuildBatch.document_id == document_id)
        stmt = stmt.order_by(BuildBatch.created_at.desc()).limit(limit).offset(offset)
        return list(self.session.scalars(stmt))

    def latest_for_version(self, version_id: str) -> BuildBatch | None:
        stmt = (
            self._scoped(BuildBatch)
            .where(BuildBatch.version_id == version_id)
            .order_by(BuildBatch.created_at.desc())
            .limit(1)
        )
        return self.session.scalars(stmt).first()

    def update(self, batch: BuildBatch, **fields: Any) -> BuildBatch:
        for key, value in fields.items():
            setattr(batch, key, value)
        self.session.flush()
        return batch

    def count_for_project(self, project_id: str) -> int:
        stmt = (
            select(func.count())
            .select_from(BuildBatch)
            .where(BuildBatch.tenant_id == self.tenant_id, BuildBatch.project_id == project_id)
        )
        return int(self.session.scalar(stmt) or 0)


class ValidationReportRepository(TenantScopedRepository):
    def create(
        self,
        *,
        project_id: str,
        status: str,
        ontology_version_id: str | None,
        attempt: int,
        error_count: int,
        warning_count: int,
        summary: dict[str, Any],
        batch_id: str | None = None,
    ) -> ValidationReport:
        report = ValidationReport(
            tenant_id=self.tenant_id,
            project_id=project_id,
            batch_id=batch_id,
            ontology_version_id=ontology_version_id,
            attempt=attempt,
            status=status,
            error_count=error_count,
            warning_count=warning_count,
            issue_count=0,
            summary=summary,
        )
        self.session.add(report)
        self.session.flush()
        return report

    def add_issues(self, report: ValidationReport, issues: Sequence[dict[str, Any]]) -> int:
        for item in issues:
            locator = item.get("locator") or {}
            self.session.add(
                ValidationIssue(
                    tenant_id=self.tenant_id,
                    report_id=report.id,
                    category=item["category"],
                    severity=item.get("severity", "ERROR"),
                    error_code=item["errorCode"],
                    candidate_index=item.get("candidateIndex"),
                    candidate_kind=item.get("candidateKind"),
                    entity_type=item.get("entityType"),
                    entity_key=item.get("entityKey"),
                    predicate=item.get("predicate"),
                    field=item.get("field"),
                    locator=locator,
                    message=item["message"],
                    suggestion=item.get("suggestion") or "",
                )
            )
        report.issue_count = len(issues)
        self.session.flush()
        return len(issues)

    def get(self, report_id: str) -> ValidationReport | None:
        stmt = self._scoped(ValidationReport).where(ValidationReport.id == report_id)
        return self.session.scalars(stmt).one_or_none()

    def latest_for_batch(self, batch_id: str) -> ValidationReport | None:
        stmt = (
            self._scoped(ValidationReport)
            .where(ValidationReport.batch_id == batch_id)
            .order_by(ValidationReport.attempt.desc(), ValidationReport.created_at.desc())
            .limit(1)
        )
        return self.session.scalars(stmt).first()

    def list_for_batch(self, batch_id: str) -> list[ValidationReport]:
        stmt = (
            self._scoped(ValidationReport)
            .where(ValidationReport.batch_id == batch_id)
            .order_by(ValidationReport.attempt)
        )
        return list(self.session.scalars(stmt))

    def issues(self, report_id: str) -> list[ValidationIssue]:
        stmt = (
            self._scoped(ValidationIssue)
            .where(ValidationIssue.report_id == report_id)
            .order_by(ValidationIssue.category, ValidationIssue.candidate_index)
        )
        return list(self.session.scalars(stmt))


class FusionCandidateRepository(TenantScopedRepository):
    def bulk_create(self, rows: Sequence[dict[str, Any]]) -> list[FusionCandidate]:
        candidates = [
            FusionCandidate(tenant_id=self.tenant_id, **{**row, "status": row.get("status", "PENDING")})
            for row in rows
        ]
        self.session.add_all(candidates)
        self.session.flush()
        return candidates

    def get(self, candidate_id: str) -> FusionCandidate | None:
        stmt = self._scoped(FusionCandidate).where(FusionCandidate.id == candidate_id)
        return self.session.scalars(stmt).one_or_none()

    def list_for_project(
        self,
        project_id: str,
        *,
        status: str | None = None,
        candidate_type: str | None = None,
        batch_id: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[FusionCandidate]:
        stmt = self._scoped(FusionCandidate).where(FusionCandidate.project_id == project_id)
        if status:
            stmt = stmt.where(FusionCandidate.status == status)
        if candidate_type:
            stmt = stmt.where(FusionCandidate.candidate_type == candidate_type)
        if batch_id:
            stmt = stmt.where(FusionCandidate.batch_id == batch_id)
        stmt = stmt.order_by(FusionCandidate.created_at.desc()).limit(limit).offset(offset)
        return list(self.session.scalars(stmt))

    def mark_decided(
        self, candidate: FusionCandidate, *, status: str, actor_id: str | None
    ) -> FusionCandidate:
        candidate.status = status
        candidate.decided_by = actor_id
        candidate.decided_at = utcnow()
        self.session.flush()
        return candidate


class FusionDecisionRepository(TenantScopedRepository):
    def create(
        self,
        *,
        project_id: str,
        candidate_id: str,
        decision: str,
        reason: str | None,
        actor_id: str | None,
    ) -> FusionDecision:
        row = FusionDecision(
            tenant_id=self.tenant_id,
            project_id=project_id,
            candidate_id=candidate_id,
            decision=decision,
            reason=reason,
            decided_by=actor_id,
        )
        self.session.add(row)
        self.session.flush()
        return row

    def list_for_candidate(self, candidate_id: str) -> list[FusionDecision]:
        stmt = (
            self._scoped(FusionDecision)
            .where(FusionDecision.candidate_id == candidate_id)
            .order_by(FusionDecision.created_at)
        )
        return list(self.session.scalars(stmt))

    def list_for_project(self, project_id: str, *, limit: int = 100) -> list[FusionDecision]:
        stmt = (
            self._scoped(FusionDecision)
            .where(FusionDecision.project_id == project_id)
            .order_by(FusionDecision.created_at.desc())
            .limit(limit)
        )
        return list(self.session.scalars(stmt))


class EntityAliasRepository(TenantScopedRepository):
    def bulk_upsert(self, rows: Sequence[dict[str, Any]]) -> list[EntityAlias]:
        created: list[EntityAlias] = []
        for row in rows:
            stmt = select(EntityAlias).where(
                EntityAlias.tenant_id == self.tenant_id,
                EntityAlias.project_id == row["projectId"],
                EntityAlias.entity_type == row["entityType"],
                EntityAlias.canonical_key == row["canonicalKey"],
                EntityAlias.alias_value == row["aliasValue"],
            )
            existing = self.session.scalars(stmt).first()
            if existing is not None:
                existing.normalized_alias = row["normalizedAlias"]
                existing.source = row.get("source", existing.source)
                existing.batch_id = row.get("batchId", existing.batch_id)
                existing.decision_id = row.get("decisionId", existing.decision_id)
                created.append(existing)
                continue
            alias = EntityAlias(
                tenant_id=self.tenant_id,
                project_id=row["projectId"],
                entity_type=row["entityType"],
                canonical_key=row["canonicalKey"],
                alias_value=row["aliasValue"],
                normalized_alias=row["normalizedAlias"],
                source=row.get("source", "AUTO"),
                batch_id=row.get("batchId"),
                decision_id=row.get("decisionId"),
            )
            self.session.add(alias)
            created.append(alias)
        self.session.flush()
        return created

    def list_for_project(
        self,
        project_id: str,
        *,
        entity_type: str | None = None,
        canonical_key: str | None = None,
        limit: int = 200,
    ) -> list[EntityAlias]:
        stmt = self._scoped(EntityAlias).where(EntityAlias.project_id == project_id)
        if entity_type:
            stmt = stmt.where(EntityAlias.entity_type == entity_type)
        if canonical_key:
            stmt = stmt.where(EntityAlias.canonical_key == canonical_key)
        stmt = stmt.order_by(EntityAlias.created_at.desc()).limit(limit)
        return list(self.session.scalars(stmt))


class EntityMergeRecordRepository(TenantScopedRepository):
    def create(self, rows: Sequence[dict[str, Any]]) -> list[EntityMergeRecord]:
        records = [
            EntityMergeRecord(
                tenant_id=self.tenant_id,
                project_id=row["projectId"],
                entity_type=row["entityType"],
                canonical_key=row["canonicalKey"],
                canonical_label=row.get("canonicalLabel", ""),
                merged_count=row.get("mergedCount", 1),
                merged_values=list(row.get("mergedValues") or []),
                match_reason=row.get("matchReason", "STRONG_ID"),
                batch_id=row.get("batchId"),
                decision_id=row.get("decisionId"),
                status=row.get("status", "AUTO"),
            )
            for row in rows
        ]
        self.session.add_all(records)
        self.session.flush()
        return records

    def list_for_project(
        self,
        project_id: str,
        *,
        entity_type: str | None = None,
        canonical_key: str | None = None,
        limit: int = 200,
    ) -> list[EntityMergeRecord]:
        stmt = self._scoped(EntityMergeRecord).where(
            EntityMergeRecord.project_id == project_id
        )
        if entity_type:
            stmt = stmt.where(EntityMergeRecord.entity_type == entity_type)
        if canonical_key:
            stmt = stmt.where(EntityMergeRecord.canonical_key == canonical_key)
        stmt = stmt.order_by(EntityMergeRecord.created_at.desc()).limit(limit)
        return list(self.session.scalars(stmt))

    def delete_for_batch(self, batch_id: str) -> int:
        result = self.session.execute(
            delete(EntityMergeRecord).where(
                EntityMergeRecord.tenant_id == self.tenant_id,
                EntityMergeRecord.batch_id == batch_id,
            )
        )
        self.session.flush()
        return int(result.rowcount or 0)


__all__ = [
    "BuildBatchRepository",
    "EntityAliasRepository",
    "EntityMergeRecordRepository",
    "FusionCandidateRepository",
    "FusionDecisionRepository",
    "OntologyRepository",
    "ValidationReportRepository",
]
