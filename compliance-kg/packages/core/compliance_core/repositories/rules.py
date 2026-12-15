"""规则域仓储（租户隔离）：规则定义/版本、项目事实、疑点、推理链。

规则版本内容不可变：本层不提供修改 DSL 字段的方法，只有 `set_status` 用于启用/禁用。
"""

from __future__ import annotations

from typing import Any, Sequence

from sqlalchemy import delete, func, select

from compliance_core.enums import RuleStatus
from compliance_core.models import (
    Finding,
    InferenceTrace,
    ProjectFact,
    RuleDefinition,
    RuleVersion,
)
from compliance_core.repositories.base import TenantScopedRepository


class RuleDefinitionRepository(TenantScopedRepository):
    def create(
        self,
        *,
        rule_id: str,
        name: str,
        domain_pack: str,
        status: str,
        latest_version: str,
        created_by: str | None = None,
    ) -> RuleDefinition:
        definition = RuleDefinition(
            tenant_id=self.tenant_id,
            rule_id=rule_id,
            name=name,
            domain_pack=domain_pack,
            status=status,
            latest_version=latest_version,
            created_by=created_by,
        )
        self.session.add(definition)
        self.session.flush()
        return definition

    def get(self, definition_id: str) -> RuleDefinition | None:
        stmt = self._scoped(RuleDefinition).where(RuleDefinition.id == definition_id)
        return self.session.scalars(stmt).one_or_none()

    def get_by_rule_id(self, rule_id: str) -> RuleDefinition | None:
        stmt = self._scoped(RuleDefinition).where(RuleDefinition.rule_id == rule_id)
        return self.session.scalars(stmt).one_or_none()

    def list(
        self,
        *,
        domain_pack: str | None = None,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[RuleDefinition]:
        stmt = self._scoped(RuleDefinition)
        if domain_pack:
            stmt = stmt.where(RuleDefinition.domain_pack == domain_pack)
        if status:
            stmt = stmt.where(RuleDefinition.status == status)
        stmt = stmt.order_by(RuleDefinition.rule_id).limit(limit).offset(offset)
        return list(self.session.scalars(stmt))

    def update_summary(
        self, definition: RuleDefinition, *, status: str, latest_version: str | None = None
    ) -> RuleDefinition:
        definition.status = status
        if latest_version is not None:
            definition.latest_version = latest_version
        self.session.flush()
        return definition


class RuleVersionRepository(TenantScopedRepository):
    def create(
        self,
        *,
        definition_id: str,
        rule_id: str,
        version: str,
        name: str,
        domain_pack: str,
        applicable_condition: dict[str, Any],
        judgement_logic: dict[str, Any],
        conclusion: dict[str, Any],
        legal_basis: dict[str, Any],
        priority: int,
        effective_from: Any,
        effective_to: Any,
        status: str,
        checksum: str,
        validation: dict[str, Any],
        created_by: str | None = None,
    ) -> RuleVersion:
        row = RuleVersion(
            tenant_id=self.tenant_id,
            definition_id=definition_id,
            rule_id=rule_id,
            version=version,
            name=name,
            domain_pack=domain_pack,
            applicable_condition=applicable_condition,
            judgement_logic=judgement_logic,
            conclusion=conclusion,
            legal_basis=legal_basis,
            priority=priority,
            effective_from=effective_from,
            effective_to=effective_to,
            status=status,
            checksum=checksum,
            validation=validation,
            created_by=created_by,
        )
        self.session.add(row)
        self.session.flush()
        return row

    def get(self, version_id: str) -> RuleVersion | None:
        stmt = self._scoped(RuleVersion).where(RuleVersion.id == version_id)
        return self.session.scalars(stmt).one_or_none()

    def get_by_rule_version(self, rule_id: str, version: str) -> RuleVersion | None:
        stmt = self._scoped(RuleVersion).where(
            RuleVersion.rule_id == rule_id, RuleVersion.version == version
        )
        return self.session.scalars(stmt).one_or_none()

    def list_for_definition(self, definition_id: str) -> list[RuleVersion]:
        stmt = (
            self._scoped(RuleVersion)
            .where(RuleVersion.definition_id == definition_id)
            .order_by(RuleVersion.created_at)
        )
        return list(self.session.scalars(stmt))

    def list(
        self,
        *,
        domain_pack: str | None = None,
        statuses: Sequence[str] | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> list[RuleVersion]:
        stmt = self._scoped(RuleVersion)
        if domain_pack:
            stmt = stmt.where(RuleVersion.domain_pack == domain_pack)
        if statuses:
            stmt = stmt.where(RuleVersion.status.in_(list(statuses)))
        stmt = stmt.order_by(RuleVersion.rule_id, RuleVersion.created_at).limit(limit).offset(offset)
        return list(self.session.scalars(stmt))

    def latest_active_for_rule(self, rule_id: str) -> RuleVersion | None:
        stmt = (
            self._scoped(RuleVersion)
            .where(RuleVersion.rule_id == rule_id, RuleVersion.status == RuleStatus.ACTIVE.value)
            .order_by(RuleVersion.created_at.desc())
            .limit(1)
        )
        return self.session.scalars(stmt).first()

    def set_status(self, version: RuleVersion, status: str) -> RuleVersion:
        """只允许改状态；DSL 内容不可修改（改内容必须新建版本）。"""
        version.status = status
        self.session.flush()
        return version


class ProjectFactRepository(TenantScopedRepository):
    def upsert_many(
        self,
        *,
        project_id: str,
        facts: Sequence[dict[str, Any]],
        created_by: str | None = None,
        replace: bool = False,
        source: str = "api",
    ) -> list[ProjectFact]:
        if replace:
            self.session.execute(
                delete(ProjectFact).where(
                    ProjectFact.tenant_id == self.tenant_id,
                    ProjectFact.project_id == project_id,
                )
            )
            self.session.flush()
        existing = {
            (row.object_type, row.object_key): row
            for row in self.list_for_project(project_id)
        }
        result: list[ProjectFact] = []
        for item in facts:
            object_type = str(item["objectType"])
            object_key = str(item["objectKey"])
            row = existing.get((object_type, object_key))
            if row is None:
                row = ProjectFact(
                    tenant_id=self.tenant_id,
                    project_id=project_id,
                    object_type=object_type,
                    object_key=object_key,
                    created_by=created_by,
                )
                self.session.add(row)
            row.stage = item.get("stage")
            row.project_type = item.get("projectType")
            row.attributes = item.get("attributes") or {}
            row.evidence = item.get("evidence") or []
            row.source = item.get("source") or source
            result.append(row)
        self.session.flush()
        return result

    def get(self, fact_id: str) -> ProjectFact | None:
        stmt = self._scoped(ProjectFact).where(ProjectFact.id == fact_id)
        return self.session.scalars(stmt).one_or_none()

    def list_for_project(
        self, project_id: str, *, object_type: str | None = None
    ) -> list[ProjectFact]:
        stmt = self._scoped(ProjectFact).where(ProjectFact.project_id == project_id)
        if object_type:
            stmt = stmt.where(ProjectFact.object_type == object_type)
        stmt = stmt.order_by(ProjectFact.object_type, ProjectFact.object_key)
        return list(self.session.scalars(stmt))

    def delete_for_project(self, project_id: str) -> int:
        result = self.session.execute(
            delete(ProjectFact).where(
                ProjectFact.tenant_id == self.tenant_id,
                ProjectFact.project_id == project_id,
            )
        )
        self.session.flush()
        return int(result.rowcount or 0)

    def count_for_project(self, project_id: str) -> int:
        stmt = (
            select(func.count())
            .select_from(ProjectFact)
            .where(
                ProjectFact.tenant_id == self.tenant_id,
                ProjectFact.project_id == project_id,
            )
        )
        return int(self.session.scalar(stmt) or 0)


class FindingRepository(TenantScopedRepository):
    def create(self, **fields: Any) -> Finding:
        finding = Finding(tenant_id=self.tenant_id, **fields)
        self.session.add(finding)
        self.session.flush()
        return finding

    def get(self, finding_id: str) -> Finding | None:
        stmt = self._scoped(Finding).where(Finding.id == finding_id)
        return self.session.scalars(stmt).one_or_none()

    def list(
        self,
        *,
        project_id: str | None = None,
        job_id: str | None = None,
        object_type: str | None = None,
        object_key: str | None = None,
        risk_level: str | None = None,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Finding]:
        stmt = self._scoped(Finding)
        if project_id:
            stmt = stmt.where(Finding.project_id == project_id)
        if job_id:
            stmt = stmt.where(Finding.screening_job_id == job_id)
        if object_type:
            stmt = stmt.where(Finding.object_type == object_type)
        if object_key:
            stmt = stmt.where(Finding.object_key == object_key)
        if risk_level:
            stmt = stmt.where(Finding.risk_level == risk_level)
        if status:
            stmt = stmt.where(Finding.status == status)
        stmt = stmt.order_by(Finding.created_at.desc()).limit(limit).offset(offset)
        return list(self.session.scalars(stmt))

    def count_for_job(self, job_id: str) -> int:
        stmt = (
            select(func.count())
            .select_from(Finding)
            .where(Finding.tenant_id == self.tenant_id, Finding.screening_job_id == job_id)
        )
        return int(self.session.scalar(stmt) or 0)


class InferenceTraceRepository(TenantScopedRepository):
    def create(self, **fields: Any) -> InferenceTrace:
        trace = InferenceTrace(tenant_id=self.tenant_id, **fields)
        self.session.add(trace)
        self.session.flush()
        return trace

    def get(self, trace_id: str) -> InferenceTrace | None:
        stmt = self._scoped(InferenceTrace).where(InferenceTrace.id == trace_id)
        return self.session.scalars(stmt).one_or_none()

    def list_for_finding(self, finding_id: str) -> list[InferenceTrace]:
        stmt = (
            self._scoped(InferenceTrace)
            .where(InferenceTrace.finding_id == finding_id)
            .order_by(InferenceTrace.created_at)
        )
        return list(self.session.scalars(stmt))

    def list_for_object(
        self,
        *,
        object_type: str,
        object_key: str,
        finding_type: str | None = None,
        job_id: str | None = None,
    ) -> list[InferenceTrace]:
        stmt = self._scoped(InferenceTrace).where(
            InferenceTrace.object_type == object_type,
            InferenceTrace.object_key == object_key,
        )
        if finding_type:
            stmt = stmt.where(InferenceTrace.finding_type == finding_type)
        if job_id:
            stmt = stmt.where(InferenceTrace.screening_job_id == job_id)
        stmt = stmt.order_by(InferenceTrace.created_at)
        return list(self.session.scalars(stmt))
