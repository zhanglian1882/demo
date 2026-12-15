"""复核与报告共用的证据解析：把条款引用还原成正本正文与坐标。"""

from __future__ import annotations

from typing import Any, Iterable

from sqlalchemy.orm import Session

from compliance_core.models import Clause, Document, DocumentVersion, Finding
from compliance_core.repositories import (
    FindingRepository,
    RetrievalCorpusRepository,
)

RISK_LABELS = {
    "critical": "严重",
    "high": "高",
    "medium": "中",
    "low": "低",
}
DECISION_LABELS = {
    "NOT_REQUIRED": "无需复核",
    "PENDING": "待复核",
    "CONFIRMED": "确认疑点",
    "FALSE_POSITIVE": "误报",
}


def _pick(item: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if item.get(key) not in (None, ""):
            return item[key]
    return None


def _merge_quote(existing: dict[str, Any], quote: Any) -> None:
    if not quote:
        return
    quotes = existing.setdefault("quotes", [])
    if quote not in quotes:
        quotes.append(quote)
        existing["quote"] = quote


def resolve_clause_sources(
    session: Session,
    *,
    tenant_id: str,
    project_id: str,
    evidence_items: Iterable[dict[str, Any] | None],
) -> list[dict[str, Any]]:
    """按 clauseId 或 clauseNo+documentId 还原条款正文、页码/bbox/段落。"""
    corpus = RetrievalCorpusRepository(session, tenant_id)
    resolved: dict[str, dict[str, Any]] = {}
    unresolved: list[dict[str, Any]] = []

    for raw in evidence_items:
        item = raw or {}
        if not isinstance(item, dict):
            continue
        clause_id = _pick(item, "clauseId", "clause_id")
        clause_no = _pick(item, "clauseNo", "clause_no")
        document_id = _pick(item, "documentId", "document_id")
        quote = _pick(item, "quote", "contentPreview", "snippet")
        page = _pick(item, "page")
        bbox = _pick(item, "bbox")
        paragraph = _pick(item, "paragraphIndex", "paragraph_index")

        context: tuple[Clause, Document, DocumentVersion] | None = None
        if clause_id:
            context = corpus.get_context(str(clause_id))
        elif clause_no and document_id:
            context = corpus.find_by_clause_no(
                document_id=str(document_id), clause_no=str(clause_no)
            )
        if context is None:
            if clause_no or clause_id:
                unresolved.append(
                    {
                        "clauseId": str(clause_id) if clause_id else None,
                        "clauseNo": str(clause_no) if clause_no else None,
                        "page": page,
                        "bbox": bbox,
                        "paragraphIndex": paragraph,
                        "quote": quote,
                        "content": None,
                        "resolved": False,
                        "reason": "条款正本不存在或不属于当前项目",
                    }
                )
            continue

        clause, document, version = context
        if document.project_id != project_id:
            unresolved.append(
                {
                    "clauseId": clause.id,
                    "clauseNo": clause.clause_no,
                    "page": page,
                    "bbox": bbox,
                    "paragraphIndex": paragraph,
                    "quote": quote,
                    "content": None,
                    "resolved": False,
                    "reason": "条款不属于当前项目",
                }
            )
            continue

        entry = resolved.get(clause.id)
        if entry is None:
            entry = {
                "clauseId": clause.id,
                "clauseNo": clause.clause_no,
                "title": clause.title,
                "content": clause.content,
                "page": clause.page,
                "bbox": clause.bbox,
                "paragraphIndex": clause.paragraph_index,
                "documentId": document.id,
                "documentTitle": document.title,
                "versionNo": version.version_no,
                "quote": quote,
                "resolved": True,
            }
            resolved[clause.id] = entry
        else:
            _merge_quote(entry, quote)
            if entry.get("page") is None and page is not None:
                entry["page"] = page
            if entry.get("bbox") is None and bbox is not None:
                entry["bbox"] = bbox
            if entry.get("paragraphIndex") is None and paragraph is not None:
                entry["paragraphIndex"] = paragraph

    return [*resolved.values(), *unresolved]


def clause_source_text(sources: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for item in sources:
        clause_no = item.get("clauseNo") or item.get("clauseId") or "未知条款"
        locator = ""
        if item.get("page"):
            locator = f"第 {item['page']} 页"
        elif item.get("paragraphIndex"):
            locator = f"段落 {item['paragraphIndex']}"
        parts.append(f"{clause_no}{f'（{locator}）' if locator else ''}")
    return "；".join(parts)


def legal_basis_text(rule_findings: list[Finding]) -> str:
    refs: list[str] = []
    for finding in rule_findings:
        basis = (finding.rule_snapshot or {}).get("legalBasis") or {}
        for ref in basis.get("clauseRefs") or []:
            text = str(ref)
            if text not in refs:
                refs.append(text)
    return "；".join(refs)


def rule_basis(
    session: Session, *, tenant_id: str, rule_finding_ids: Iterable[str]
) -> list[dict[str, Any]]:
    repo = FindingRepository(session, tenant_id)
    basis: list[dict[str, Any]] = []
    for finding_id in rule_finding_ids or []:
        finding = repo.get(str(finding_id))
        if finding is None:
            continue
        basis.append(
            {
                "findingId": finding.id,
                "ruleId": finding.rule_id,
                "ruleVersion": finding.rule_version,
                "ruleName": (finding.rule_snapshot or {}).get("name"),
                "checksum": finding.rule_checksum,
                "riskLevel": finding.risk_level,
                "findingType": finding.finding_type,
                "legalBasisText": legal_basis_text([finding]),
                "ruleSnapshot": finding.rule_snapshot,
                "evidence": finding.evidence,
            }
        )
    return basis


def rule_version_summary(rule_findings: list[Finding]) -> list[dict[str, Any]]:
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    for finding in rule_findings:
        key = (finding.rule_id, finding.rule_version)
        if key in seen:
            continue
        seen[key] = {
            "ruleId": finding.rule_id,
            "version": finding.rule_version,
            "name": (finding.rule_snapshot or {}).get("name"),
            "checksum": finding.rule_checksum,
            "status": (finding.rule_snapshot or {}).get("status"),
        }
    return list(seen.values())


__all__ = [
    "DECISION_LABELS",
    "RISK_LABELS",
    "clause_source_text",
    "legal_basis_text",
    "resolve_clause_sources",
    "rule_basis",
    "rule_version_summary",
]
