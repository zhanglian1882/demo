"""规则引擎：从 PostgreSQL 读取项目事实，按规则版本执行并输出 Finding + InferenceTrace。

执行顺序：
1. 选择规则版本（默认每个 ruleId 取最新版本），校验状态与生效窗口；
2. 读取项目事实，按 applicableCondition 过滤对象；
3. 逐个对象执行白名单算子，命中即形成候选；
4. 同一 (对象, 疑点类型) 多条命中时按 priority 降序裁决，其余标记 SUPPRESSED；
5. 落库 Finding（冻结规则版本与快照）与推理链（规则版本、事实、步骤、条款坐标）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable

from sqlalchemy.orm import Session

from compliance_core.enums import RuleStatus, TraceDecision
from compliance_core.graph import GraphStore
from compliance_core.models import Project, RuleVersion
from compliance_core.repositories import (
    ClauseRepository,
    FindingRepository,
    InferenceTraceRepository,
    ProjectFactRepository,
    RuleVersionRepository,
)
from compliance_rules.dsl import RuleDSL, ensure_utc, render_template, rule_from_version_row
from compliance_rules.operators import FactView, Step, evaluate_operator, evaluate_predicates

ENGINE_NAME = "rule-engine:v1"
SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


@dataclass
class SkippedRule:
    rule_id: str
    version: str | None
    reason: str
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ruleId": self.rule_id,
            "version": self.version,
            "reason": self.reason,
            "detail": self.detail,
        }


@dataclass
class Candidate:
    version: RuleVersion
    dsl: RuleDSL
    fact: FactView
    description: str
    values: dict[str, Any]
    steps: list[dict[str, Any]]
    legal_basis: list[dict[str, Any]] = field(default_factory=list)

    @property
    def object_type(self) -> str:
        return self.fact.object_type

    @property
    def object_key(self) -> str:
        return self.fact.object_key

    @property
    def finding_type(self) -> str:
        return self.dsl.conclusion.finding_type

    @property
    def priority(self) -> int:
        return self.dsl.priority


def _semver_key(version: str) -> tuple[int, int, int]:
    match = SEMVER_RE.match(version or "")
    if not match:
        return (0, 0, 0)
    return tuple(int(part) for part in match.groups())  # type: ignore[return-value]


def _is_effective(version: RuleVersion, as_of: datetime) -> tuple[bool, str]:
    effective_from = ensure_utc(version.effective_from)
    effective_to = ensure_utc(version.effective_to)
    if effective_from and as_of < effective_from:
        return False, "RULE_NOT_YET_EFFECTIVE"
    if effective_to and as_of > effective_to:
        return False, "RULE_EXPIRED"
    return True, "EFFECTIVE"


def _version_sort_key(version: RuleVersion) -> tuple[datetime, tuple[int, int, int], str]:
    created = ensure_utc(version.created_at) or datetime(1970, 1, 1, tzinfo=timezone.utc)
    return (created, _semver_key(version.version), version.id)


class RuleEngine:
    engine = ENGINE_NAME

    def __init__(self, session: Session, graph: GraphStore | None, tenant_id: str) -> None:
        self.session = session
        self.graph = graph
        self.tenant_id = tenant_id
        self.versions = RuleVersionRepository(session, tenant_id)
        self.facts = ProjectFactRepository(session, tenant_id)
        self.findings = FindingRepository(session, tenant_id)
        self.traces = InferenceTraceRepository(session, tenant_id)
        self.clauses = ClauseRepository(session, tenant_id)
        self._legal_cache: dict[str, list[dict[str, Any]]] = {}

    # ---- 规则选择 ---------------------------------------------------
    def _select_versions(
        self,
        *,
        project: Project,
        as_of: datetime,
        rule_ids: Iterable[str] | None,
        rule_version_ids: Iterable[str] | None,
    ) -> tuple[list[tuple[RuleVersion, RuleDSL]], list[SkippedRule]]:
        skipped: list[SkippedRule] = []
        wanted_rule_ids = set(rule_ids or [])

        if rule_version_ids:
            rows: list[RuleVersion] = []
            for version_id in rule_version_ids:
                row = self.versions.get(version_id)
                if row is None:
                    skipped.append(SkippedRule("<unknown>", None, "RULE_VERSION_NOT_FOUND", version_id))
                    continue
                if wanted_rule_ids and row.rule_id not in wanted_rule_ids:
                    continue
                rows.append(row)
        else:
            all_rows = self.versions.list(domain_pack=project.domain_pack_id, limit=1000)
            latest: dict[str, RuleVersion] = {}
            for row in all_rows:
                if wanted_rule_ids and row.rule_id not in wanted_rule_ids:
                    continue
                current = latest.get(row.rule_id)
                if current is None or _version_sort_key(row) > _version_sort_key(current):
                    latest[row.rule_id] = row
            rows = [latest[key] for key in sorted(latest)]

        runnable: list[tuple[RuleVersion, RuleDSL]] = []
        for row in sorted(rows, key=lambda item: (item.rule_id, _semver_key(item.version))):
            if row.status == RuleStatus.DRAFT.value:
                skipped.append(SkippedRule(row.rule_id, row.version, "RULE_DRAFT", "草稿规则不参与筛查"))
                continue
            if row.status == RuleStatus.DISABLED.value:
                skipped.append(SkippedRule(row.rule_id, row.version, "RULE_DISABLED", "规则已被人工禁用"))
                continue
            if row.status != RuleStatus.ACTIVE.value:
                skipped.append(SkippedRule(row.rule_id, row.version, "RULE_STATUS_UNKNOWN", row.status))
                continue
            effective, reason = _is_effective(row, as_of)
            if not effective:
                skipped.append(
                    SkippedRule(
                        row.rule_id,
                        row.version,
                        reason,
                        f"生效窗口 {row.effective_from} ~ {row.effective_to or '长期'}，筛查时点 {as_of.isoformat()}",
                    )
                )
                continue
            try:
                dsl = rule_from_version_row(row)
            except Exception as exc:  # 历史脏数据不应中断整个筛查
                skipped.append(
                    SkippedRule(row.rule_id, row.version, "RULE_INVALID", f"{type(exc).__name__}: {exc}")
                )
                continue
            runnable.append((row, dsl))
        return runnable, skipped

    # ---- 法律依据 ---------------------------------------------------
    def _resolve_legal_basis(self, refs: list[str]) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for ref in refs:
            if ref in self._legal_cache:
                entries.extend(self._legal_cache[ref])
                continue
            title, separator, clause_no = ref.partition("#")
            title = title.strip()
            clause_no = clause_no.strip()
            resolved: list[dict[str, Any]] = []
            if not separator or not clause_no:
                resolved.append(
                    {
                        "ref": ref,
                        "resolved": False,
                        "note": "条款引用缺少「文档标题#条款编号」格式，无法定位坐标",
                    }
                )
            else:
                rows = self.clauses.resolve_clause_ref(clause_no=clause_no, document_title=title)
                for clause, document in rows[:1]:
                    resolved.append(
                        {
                            "ref": ref,
                            "resolved": True,
                            "documentId": document.id,
                            "documentTitle": document.title,
                            "clauseId": clause.id,
                            "clauseNo": clause.clause_no,
                            "page": clause.page,
                            "bbox": clause.bbox,
                            "contentPreview": clause.content[:160],
                        }
                    )
                if not resolved:
                    resolved.append(
                        {
                            "ref": ref,
                            "resolved": False,
                            "note": "当前租户条款库未找到该条款（可能尚未上传或属于外部法规）",
                        }
                    )
            self._legal_cache[ref] = resolved
            entries.extend(resolved)
        return entries

    # ---- 执行 -------------------------------------------------------
    def run(
        self,
        *,
        project: Project,
        job_id: str | None = None,
        as_of: datetime | None = None,
        rule_ids: Iterable[str] | None = None,
        rule_version_ids: Iterable[str] | None = None,
    ) -> dict[str, Any]:
        as_of = ensure_utc(as_of) or datetime.now(timezone.utc)
        runnable, skipped = self._select_versions(
            project=project,
            as_of=as_of,
            rule_ids=rule_ids,
            rule_version_ids=rule_version_ids,
        )

        fact_rows = self.facts.list_for_project(project.id)
        fact_views = [FactView.from_row(row) for row in fact_rows]

        candidates: list[Candidate] = []
        evaluated_objects = 0
        for version, dsl in runnable:
            for fact in fact_views:
                if fact.object_type != dsl.applicable_condition.object_type:
                    continue
                condition = dsl.applicable_condition
                if condition.stages and fact.stage not in condition.stages:
                    continue
                if condition.project_types and fact.project_type not in condition.project_types:
                    continue
                matched, predicate_steps = evaluate_predicates(dsl, fact)
                if not matched:
                    continue
                evaluated_objects += 1
                outcome = evaluate_operator(
                    dsl, fact, graph=self.graph, tenant_id=self.tenant_id
                )
                if not outcome.hit:
                    continue
                steps = [
                    {
                        "index": 1,
                        "action": "applicability",
                        "detail": {
                            "objectType": fact.object_type,
                            "stage": fact.stage,
                            "projectType": fact.project_type,
                            "predicates": predicate_steps,
                        },
                        "result": "MATCH",
                    }
                ]
                for index, step in enumerate(outcome.steps, start=2):
                    steps.append(step.to_dict(index))
                legal_basis = self._resolve_legal_basis(dsl.legal_basis.clause_refs)
                candidates.append(
                    Candidate(
                        version=version,
                        dsl=dsl,
                        fact=fact,
                        description=render_template(
                            dsl.conclusion.description_template, outcome.values
                        ),
                        values=outcome.values,
                        steps=steps,
                        legal_basis=legal_basis,
                    )
                )

        groups: dict[tuple[str, str, str], list[Candidate]] = {}
        for candidate in candidates:
            groups.setdefault(
                (candidate.object_type, candidate.object_key, candidate.finding_type), []
            ).append(candidate)

        arbitration: list[dict[str, Any]] = []
        finding_count = 0
        suppressed_count = 0
        trace_count = 0

        for key in sorted(groups):
            group = groups[key]
            group.sort(key=lambda item: (-item.priority, item.dsl.rule_id, item.version.version))
            selected = group[0]
            others = group[1:]

            finding = self.findings.create(
                project_id=project.id,
                screening_job_id=job_id,
                object_type=selected.object_type,
                object_key=selected.object_key,
                finding_type=selected.finding_type,
                risk_level=selected.dsl.conclusion.risk_level,
                description=selected.description,
                rule_definition_id=selected.version.definition_id,
                rule_version_id=selected.version.id,
                rule_id=selected.dsl.rule_id,
                rule_version=selected.version.version,
                rule_checksum=selected.version.checksum,
                priority=selected.priority,
                rule_snapshot=selected.dsl.to_dict(),
                evidence=self._finding_evidence(selected),
            )
            finding_count += 1

            selected_trace = self.traces.create(
                project_id=project.id,
                screening_job_id=job_id,
                finding_id=finding.id,
                rule_definition_id=selected.version.definition_id,
                rule_version_id=selected.version.id,
                rule_id=selected.dsl.rule_id,
                rule_version=selected.version.version,
                rule_checksum=selected.version.checksum,
                object_type=selected.object_type,
                object_key=selected.object_key,
                finding_type=selected.finding_type,
                decision=TraceDecision.SELECTED.value,
                reason="同对象同疑点类型命中多条规则时按 priority 降序裁决，本条被采纳",
                step_count=len(selected.steps),
                steps=selected.steps,
                fact_snapshot=selected.fact.snapshot(),
                legal_basis=selected.legal_basis,
                engine=self.engine,
            )
            trace_count += 1

            for other in others:
                priority_step = Step(
                    action="priority_arbitration",
                    detail={
                        "selectedRuleId": selected.dsl.rule_id,
                        "selectedRuleVersion": selected.version.version,
                        "selectedPriority": selected.priority,
                        "suppressedRuleId": other.dsl.rule_id,
                        "suppressedPriority": other.priority,
                        "reason": "同一对象同一疑点类型已有更高优先级规则命中",
                    },
                    result="SUPPRESSED",
                ).to_dict(len(other.steps) + 1)
                self.traces.create(
                    project_id=project.id,
                    screening_job_id=job_id,
                    finding_id=finding.id,
                    rule_definition_id=other.version.definition_id,
                    rule_version_id=other.version.id,
                    rule_id=other.dsl.rule_id,
                    rule_version=other.version.version,
                    rule_checksum=other.version.checksum,
                    object_type=other.object_type,
                    object_key=other.object_key,
                    finding_type=other.finding_type,
                    decision=TraceDecision.SUPPRESSED.value,
                    reason=(
                        f"被 {selected.dsl.rule_id}@{selected.version.version}"
                        f"（priority={selected.priority}）取代"
                    ),
                    suppressed_by_trace_id=selected_trace.id,
                    step_count=len(other.steps) + 1,
                    steps=[*other.steps, priority_step],
                    fact_snapshot=other.fact.snapshot(),
                    legal_basis=other.legal_basis,
                    engine=self.engine,
                )
                trace_count += 1
                suppressed_count += 1

            arbitration.append(
                {
                    "objectType": selected.object_type,
                    "objectKey": selected.object_key,
                    "findingType": selected.finding_type,
                    "selected": {
                        "ruleId": selected.dsl.rule_id,
                        "version": selected.version.version,
                        "priority": selected.priority,
                        "findingId": finding.id,
                    },
                    "suppressed": [
                        {
                            "ruleId": item.dsl.rule_id,
                            "version": item.version.version,
                            "priority": item.priority,
                        }
                        for item in others
                    ],
                }
            )

        return {
            "projectId": project.id,
            "screeningJobId": job_id,
            "asOf": as_of.isoformat(),
            "engine": self.engine,
            "graphBackend": self.graph.name if self.graph is not None else "none",
            "factObjects": len(fact_views),
            "ruleVersions": [
                {
                    "ruleId": row.rule_id,
                    "version": row.version,
                    "priority": row.priority,
                    "checksum": row.checksum,
                }
                for row, _ in runnable
            ],
            "skippedRules": [item.to_dict() for item in skipped],
            "summary": {
                "evaluatedRules": len(runnable),
                "evaluatedObjectRulePairs": evaluated_objects,
                "hits": len(candidates),
                "findings": finding_count,
                "suppressed": suppressed_count,
                "traces": trace_count,
            },
            "arbitration": arbitration,
            "warnings": (
                ["项目没有事实数据（project_facts 为空），筛查不会产生疑点"]
                if not fact_views
                else []
            ),
        }

    def _finding_evidence(self, candidate: Candidate) -> list[dict[str, Any]]:
        evidence: list[dict[str, Any]] = [
            {
                "type": "fact",
                "objectType": candidate.fact.object_type,
                "objectKey": candidate.fact.object_key,
                "stage": candidate.fact.stage,
                "projectType": candidate.fact.project_type,
                "attributes": candidate.fact.attributes,
                "source": candidate.fact.source,
            },
            {"type": "matchedValues", "values": candidate.values},
        ]
        if candidate.fact.evidence:
            evidence.append({"type": "objectEvidence", "items": candidate.fact.evidence})
        for entry in candidate.legal_basis:
            evidence.append({"type": "clause", **entry})
        return evidence


def run_screening(
    session: Session,
    graph: GraphStore | None,
    *,
    tenant_id: str,
    project: Project,
    job_id: str | None = None,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = payload or {}
    as_of = payload.get("asOf")
    as_of_dt: datetime | None = None
    if isinstance(as_of, str) and as_of:
        as_of_dt = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
    elif isinstance(as_of, datetime):
        as_of_dt = as_of
    engine = RuleEngine(session, graph, tenant_id)
    return engine.run(
        project=project,
        job_id=job_id,
        as_of=as_of_dt,
        rule_ids=payload.get("ruleIds"),
        rule_version_ids=payload.get("ruleVersionIds"),
    )


__all__ = ["ENGINE_NAME", "Candidate", "RuleEngine", "SkippedRule", "run_screening"]
