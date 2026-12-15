"""检索语料：把条款、文档、版本与条款效力组装成可索引的条目。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from compliance_core.models import Clause, ClauseValidity, Document, DocumentVersion
from compliance_core.repositories import RetrievalCorpusRepository


@dataclass(frozen=True)
class RetrievalFilters:
    document_ids: tuple[str, ...] = ()
    version_ids: tuple[str, ...] = ()
    clause_types: tuple[str, ...] = ()
    validity_status: str = "ACTIVE"

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "RetrievalFilters":
        data = data or {}
        return cls(
            document_ids=tuple(str(item) for item in data.get("documentIds") or []),
            version_ids=tuple(str(item) for item in data.get("versionIds") or []),
            clause_types=tuple(str(item) for item in data.get("clauseTypes") or []),
            validity_status=str(data.get("validityStatus") or "ACTIVE"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "documentIds": list(self.document_ids),
            "versionIds": list(self.version_ids),
            "clauseTypes": list(self.clause_types),
            "validityStatus": self.validity_status,
        }


@dataclass
class CorpusItem:
    clause_id: str
    document_id: str
    version_id: str
    version_no: int
    document_title: str
    doc_type: str
    clause_no: str
    clause_type: str
    title: str | None
    content: str
    page: int | None
    bbox: list[float] | None
    paragraph_index: int | None
    validity_status: str
    mime_type: str
    parser: str | None
    page_count: int | None
    paragraph_count: int | None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def search_text(self) -> str:
        return " ".join(
            part for part in (self.clause_no, self.title or "", self.content) if part
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "clauseId": self.clause_id,
            "documentId": self.document_id,
            "documentTitle": self.document_title,
            "versionId": self.version_id,
            "versionNo": self.version_no,
            "docType": self.doc_type,
            "clauseNo": self.clause_no,
            "clauseType": self.clause_type,
            "title": self.title,
            "content": self.content,
            "page": self.page,
            "bbox": self.bbox,
            "paragraphIndex": self.paragraph_index,
            "validityStatus": self.validity_status,
            "mimeType": self.mime_type,
            "parser": self.parser,
            "pageCount": self.page_count,
            "paragraphCount": self.paragraph_count,
            "metadata": self.metadata,
        }


def _item_from_row(
    row: tuple[Clause, Document, DocumentVersion, ClauseValidity | None]
) -> CorpusItem:
    clause, document, version, validity = row
    return CorpusItem(
        clause_id=clause.id,
        document_id=document.id,
        version_id=version.id,
        version_no=version.version_no,
        document_title=document.title,
        doc_type=document.doc_type,
        clause_no=clause.clause_no,
        clause_type=clause.clause_type,
        title=clause.title,
        content=clause.content,
        page=clause.page,
        bbox=list(clause.bbox) if clause.bbox else None,
        paragraph_index=clause.paragraph_index,
        validity_status=(validity.status if validity is not None else "ACTIVE"),
        mime_type=version.mime_type,
        parser=version.parser,
        page_count=version.page_count,
        paragraph_count=version.paragraph_count,
        metadata={
            "ordinal": clause.ordinal,
            "level": clause.level,
            "path": clause.path,
        },
    )


def load_corpus(
    session: Session,
    *,
    tenant_id: str,
    project_id: str,
    filters: RetrievalFilters | None = None,
) -> list[CorpusItem]:
    filters = filters or RetrievalFilters()
    rows = RetrievalCorpusRepository(session, tenant_id).list_clauses(
        project_id=project_id,
        document_ids=filters.document_ids or None,
        version_ids=filters.version_ids or None,
        clause_types=filters.clause_types or None,
        validity_status=filters.validity_status,
    )
    return [_item_from_row(row) for row in rows]


__all__ = ["CorpusItem", "RetrievalFilters", "load_corpus"]
