"""影响分析：从变更条款沿「条款 → 实体/关系 → 规则（legalBasis 引用）→ 历史 Finding → 索引」遍历。

输出是影响清单（对象、类型、数量、是否受保护）：
- 条款、实体、三元组、索引占位：可再生，protected=false；
- 历史 Finding：正本结论，protected=true，只读并标记引用旧版本，任何变更集都不得改写。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from sqlalchemy.orm import Session

from compliance_core.models import Clause, Document
from compliance_core.repositories import (
    ClauseRepository,
    EntityRepository,
    FindingRepository,
    RuleVersionRepository,
    TripleRepository,
)
from compliance_changes.diff import DiffResult

IMPACT_TYPES = ("CLAUSE", "ENTITY", "TRIPLE", "RULE", "FINDING", "INDEX")


@dataclass
class ImpactItem:
    item_type: str
    object_type: str
    object_id: str | None
    label: str
    count: int = 1
    protected: bool = False
    action: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)

    def to_row(self) -> dict[str, Any]:
        return {
            "item_type": self.item_type,
            "object_type": self.object_type,
            "object_id": self.object_id,
            "label": self.label,
            "count": self.count,
            "protected": self.protected,
            "action": self.action,
            "detail": self.detail,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "itemType": self.item_type,
            "objectType": self.object_type,
            "objectId": self.object_id,
            "label": self.label,
            "count": self.count,
            "protected": self.protected,
            "action": self.action,
            "detail": self.detail,
        }


def _document_aliases(document: Document) -> list[str]:
    title = (document.title or "").strip()
    aliases = {title}
    if "（" in title:
        aliases.add(title.split("（")[0].strip())
    if "(" in title:
        aliases.add(title.split("(")[0].strip())
    return [item for item in aliases if item]


def _ref_matches(ref: str, document: Document) -> tuple[bool, str | None]:
    title, separator, clause_no = ref.partition("#")
    clause_no = clause_no.strip()
    if not separator or not clause_no:
        return False, None
    title = title.strip()
    aliases = _document_aliases(document)
    matched_title = any(
        alias and (alias in title or title in alias) for alias in aliases
    )
    return matched_title, clause_no


def _finding_matches(
    finding: Any,
    *,
    changed_clause_ids: set[str],
    changed_clause_nos: set[str],
    impacted_rule_version_ids: set[str],
) -> bool:
    if finding.rule_version_id in impacted_rule_version_ids:
        return True
    for entry in finding.evidence or []:
        if not isinstance(entry, dict):
            continue
        if entry.get("clauseId") in changed_clause_ids:
            return True
        if entry.get("clauseNo") in changed_clause_nos:
            return True
    return False


def analyze_impact(
    session: Session,
    tenant_id: str,
    *,
    document: Document,
    diffs: Iterable[DiffResult],
    changed_clauses: dict[str, Clause] | None = None,
) -> dict[str, Any]:
    """返回 {items, summary}；items 可直接落 change_set_items。"""
    diff_list = list(diffs)
    from_ids: list[str] = []
    to_ids: list[str] = []
    for diff in diff_list:
        from_ids.extend(item.clause_id for item in diff.from_clauses)
        to_ids.extend(item.clause_id for item in diff.to_clauses)
    from_ids = list(dict.fromkeys(from_ids))
    to_ids = list(dict.fromkeys(to_ids))
    all_ids = list(dict.fromkeys([*from_ids, *to_ids]))

    clauses_repo = ClauseRepository(session, tenant_id)
    clause_map: dict[str, Clause] = dict(changed_clauses or {})
    for clause_id in all_ids:
        if clause_id in clause_map:
            continue
        row = clauses_repo.get(clause_id)
        if row is not None:
            clause_map[clause_id] = row

    changed_clause_nos = {row.clause_no for row in clause_map.values()}
    from_clause_nos = {
        clause_map[clause_id].clause_no for clause_id in from_ids if clause_id in clause_map
    }
    to_clause_nos = {
        clause_map[clause_id].clause_no for clause_id in to_ids if clause_id in clause_map
    }

    items: list[ImpactItem] = []

    # 1) 条款
    items.append(
        ImpactItem(
            item_type="CLAUSE",
            object_type="Clause",
            object_id=None,
            label=f"受影响条款 {len(all_ids)} 条",
            count=len(all_ids),
            detail={
                "fromClauseNos": sorted(from_clause_nos),
                "toClauseNos": sorted(to_clause_nos),
                "changeTypes": _count_change_types(diff_list),
            },
        )
    )

    # 2) 实体 / 三元组
    entities_repo = EntityRepository(session, tenant_id)
    triples_repo = TripleRepository(session, tenant_id)
    entity_rows = []
    triple_rows = []
    for clause_id in all_ids:
        entity_rows.extend(entities_repo.list_for_clause(clause_id))
        triple_rows.extend(triples_repo.list_for_clause(clause_id))
    entity_rows = _dedupe(entity_rows)
    triple_rows = _dedupe(triple_rows)
    items.append(
        ImpactItem(
            item_type="ENTITY",
            object_type="Entity",
            object_id=None,
            label=f"条款实体 {len(entity_rows)} 个（派生，可重建）",
            count=len(entity_rows),
            detail={
                "byType": _count_by(entity_rows, "entity_type"),
                "sample": [
                    {"entityType": row.entity_type, "value": row.value}
                    for row in entity_rows[:20]
                ],
            },
        )
    )
    items.append(
        ImpactItem(
            item_type="TRIPLE",
            object_type="ExtractedTriple",
            object_id=None,
            label=f"条款三元组 {len(triple_rows)} 条（派生，可重建）",
            count=len(triple_rows),
            detail={
                "sample": [
                    {
                        "subject": row.subject_value,
                        "predicate": row.predicate,
                        "object": row.object_value,
                        "tripleStatus": row.triple_status,
                    }
                    for row in triple_rows[:20]
                ]
            },
        )
    )

    # 3) 规则：legalBasis.clauseRefs 形如「文档标题#条款编号」
    impacted_rules = []
    for version in RuleVersionRepository(session, tenant_id).list(limit=2000):
        refs = (version.legal_basis or {}).get("clauseRefs") or []
        matched_refs = []
        for ref in refs:
            if not isinstance(ref, str):
                continue
            matched, clause_no = _ref_matches(ref, document)
            if matched and clause_no in changed_clause_nos:
                matched_refs.append(ref)
        if matched_refs:
            impacted_rules.append((version, matched_refs))
    for version, matched_refs in impacted_rules:
        items.append(
            ImpactItem(
                item_type="RULE",
                object_type="RuleVersion",
                object_id=version.id,
                label=f"{version.rule_id}@{version.version}",
                count=1,
                detail={
                    "ruleId": version.rule_id,
                    "version": version.version,
                    "status": version.status,
                    "priority": version.priority,
                    "findingType": (version.conclusion or {}).get("findingType"),
                    "matchedClauseRefs": matched_refs,
                },
            )
        )

    # 4) 历史 Finding：只读，冻结在旧规则版本，不受变更集影响
    impacted_version_ids = {version.id for version, _ in impacted_rules}
    findings_repo = FindingRepository(session, tenant_id)
    findings = [
        row
        for row in findings_repo.list(project_id=document.project_id, limit=2000)
        if _finding_matches(
            row,
            changed_clause_ids=set(all_ids),
            changed_clause_nos=changed_clause_nos,
            impacted_rule_version_ids=impacted_version_ids,
        )
    ]
    for finding in findings:
        items.append(
            ImpactItem(
                item_type="FINDING",
                object_type="Finding",
                object_id=finding.id,
                label=f"{finding.finding_type} · {finding.object_type}/{finding.object_key}",
                count=1,
                protected=True,
                action="READ_ONLY",
                detail={
                    "status": finding.status,
                    "riskLevel": finding.risk_level,
                    "ruleId": finding.rule_id,
                    "ruleVersion": finding.rule_version,
                    "ruleVersionId": finding.rule_version_id,
                    "ruleChecksum": finding.rule_checksum,
                    "referencesOldVersion": True,
                    "note": "历史结论冻结，变更集只标记引用旧版本，不修改 Finding",
                },
            )
        )

    # 5) 索引占位
    items.append(
        ImpactItem(
            item_type="INDEX",
            object_type="IndexRecord",
            object_id=None,
            label=f"索引占位：重建 {len(to_ids)} 条、删除 {len(from_ids)} 条",
            count=len(to_ids),
            action="REINDEX",
            detail={
                "upsertClauseNos": sorted(to_clause_nos),
                "deleteClauseNos": sorted(from_clause_nos),
                "target": "opensearch（未接入，写 index_outbox 占位）",
            },
        )
    )

    summary = {
        "items": len(items),
        "clauses": len(all_ids),
        "entities": len(entity_rows),
        "triples": len(triple_rows),
        "rules": len(impacted_rules),
        "findings": len(findings),
        "findingsProtected": len(findings),
        "indexUpserts": len(to_ids),
        "indexDeletes": len(from_ids),
    }
    return {
        "items": [item.to_dict() for item in items],
        "rows": [item.to_row() for item in items],
        "summary": summary,
    }


def _count_change_types(diffs: list[DiffResult]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in diffs:
        counts[item.change_type] = counts.get(item.change_type, 0) + 1
    return counts


def _count_by(rows: Iterable[Any], attr: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        key = str(getattr(row, attr, "unknown"))
        counts[key] = counts.get(key, 0) + 1
    return counts


def _dedupe(rows: Iterable[Any]) -> list[Any]:
    seen: set[str] = set()
    result = []
    for row in rows:
        if row.id in seen:
            continue
        seen.add(row.id)
        result.append(row)
    return result


__all__ = ["IMPACT_TYPES", "ImpactItem", "analyze_impact"]
