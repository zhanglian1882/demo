"""文档域仓储（租户隔离）。"""

from __future__ import annotations

from typing import Any, Sequence

from sqlalchemy import delete, func, select

from compliance_core.models import Clause, Document, DocumentVersion, Entity, ExtractedTriple
from compliance_core.repositories.base import TenantScopedRepository


class DocumentRepository(TenantScopedRepository):
    def create(
        self,
        *,
        project_id: str,
        title: str,
        doc_type: str = "LAW",
        created_by: str | None = None,
    ) -> Document:
        document = Document(
            tenant_id=self.tenant_id,
            project_id=project_id,
            title=title,
            doc_type=doc_type,
            source_type="upload",
            created_by=created_by,
        )
        self.session.add(document)
        self.session.flush()
        return document

    def get(self, document_id: str) -> Document | None:
        stmt = self._scoped(Document).where(Document.id == document_id)
        return self.session.scalars(stmt).one_or_none()

    def list(self, *, project_id: str | None = None, limit: int = 50, offset: int = 0) -> list[Document]:
        stmt = self._scoped(Document)
        if project_id:
            stmt = stmt.where(Document.project_id == project_id)
        stmt = stmt.order_by(Document.created_at.desc()).limit(limit).offset(offset)
        return list(self.session.scalars(stmt))

    def set_current_version(self, document: Document, version_id: str) -> None:
        document.current_version_id = version_id
        self.session.flush()


class DocumentVersionRepository(TenantScopedRepository):
    def get(self, version_id: str) -> DocumentVersion | None:
        stmt = self._scoped(DocumentVersion).where(DocumentVersion.id == version_id)
        return self.session.scalars(stmt).one_or_none()

    def find_by_sha256(self, sha256: str) -> DocumentVersion | None:
        stmt = self._scoped(DocumentVersion).where(DocumentVersion.sha256 == sha256)
        return self.session.scalars(stmt).one_or_none()

    def list_for_document(self, document_id: str) -> list[DocumentVersion]:
        stmt = (
            self._scoped(DocumentVersion)
            .where(DocumentVersion.document_id == document_id)
            .order_by(DocumentVersion.version_no)
        )
        return list(self.session.scalars(stmt))

    def next_version_no(self, document_id: str) -> int:
        stmt = select(func.max(DocumentVersion.version_no)).where(
            DocumentVersion.tenant_id == self.tenant_id,
            DocumentVersion.document_id == document_id,
        )
        return int(self.session.scalar(stmt) or 0) + 1

    def latest_for_document(self, document_id: str) -> DocumentVersion | None:
        stmt = (
            self._scoped(DocumentVersion)
            .where(DocumentVersion.document_id == document_id)
            .order_by(DocumentVersion.version_no.desc())
            .limit(1)
        )
        return self.session.scalars(stmt).first()

    def create(
        self,
        *,
        document_id: str,
        sha256: str,
        size_bytes: int,
        mime_type: str,
        original_filename: str,
        storage_key: str,
        created_by: str | None = None,
    ) -> tuple[DocumentVersion, DocumentVersion | None]:
        """创建新版本；返回值第二项是被替代的上一版本（用于 SUPERSEDES 关系）。"""
        previous = self.latest_for_document(document_id)
        version = DocumentVersion(
            tenant_id=self.tenant_id,
            document_id=document_id,
            version_no=(previous.version_no + 1) if previous else 1,
            sha256=sha256,
            size_bytes=size_bytes,
            mime_type=mime_type,
            original_filename=original_filename,
            storage_key=storage_key,
            parse_status="QUEUED",
            supersedes_version_id=previous.id if previous else None,
            created_by=created_by,
        )
        self.session.add(version)
        self.session.flush()
        return version, previous

    def mark(self, version: DocumentVersion, **fields: Any) -> DocumentVersion:
        for key, value in fields.items():
            setattr(version, key, value)
        self.session.flush()
        return version


class ClauseRepository(TenantScopedRepository):
    def bulk_create(self, version: DocumentVersion, rows: Sequence[dict[str, Any]]) -> list[Clause]:
        clauses = [
            Clause(
                tenant_id=self.tenant_id,
                document_id=version.document_id,
                version_id=version.id,
                **row,
            )
            for row in rows
        ]
        self.session.add_all(clauses)
        self.session.flush()
        return clauses

    def get(self, clause_id: str) -> Clause | None:
        stmt = self._scoped(Clause).where(Clause.id == clause_id)
        return self.session.scalars(stmt).one_or_none()

    def list_for_version(self, version_id: str) -> list[Clause]:
        stmt = (
            self._scoped(Clause)
            .where(Clause.version_id == version_id)
            .order_by(Clause.ordinal)
        )
        return list(self.session.scalars(stmt))

    def list_for_document(self, document_id: str) -> list[Clause]:
        stmt = (
            self._scoped(Clause)
            .where(Clause.document_id == document_id)
            .order_by(Clause.ordinal)
        )
        return list(self.session.scalars(stmt))

    def count_for_version(self, version_id: str) -> int:
        stmt = (
            select(func.count())
            .select_from(Clause)
            .where(Clause.tenant_id == self.tenant_id, Clause.version_id == version_id)
        )
        return int(self.session.scalar(stmt) or 0)

    def resolve_clause_ref(
        self, *, clause_no: str, document_title: str | None = None, limit: int = 5
    ) -> list[tuple[Clause, Document]]:
        """按「文档标题 + 条款编号」反查条款正本，用于渲染法律依据的页码/坐标。

        同一文档多版本时优先取 version_no 最大的条款，避免历史版本重复命中。
        """
        stmt = (
            select(Clause, Document)
            .join(Document, Document.id == Clause.document_id)
            .join(DocumentVersion, DocumentVersion.id == Clause.version_id)
            .where(
                Clause.tenant_id == self.tenant_id,
                Document.tenant_id == self.tenant_id,
                Clause.clause_no == clause_no,
            )
        )
        if document_title:
            stmt = stmt.where(Document.title.like(f"%{document_title}%"))
        stmt = stmt.order_by(
            Document.created_at.desc(), DocumentVersion.version_no.desc(), Clause.ordinal
        ).limit(limit)
        result: list[tuple[Clause, Document]] = []
        seen_docs: set[str] = set()
        for clause, document in self.session.execute(stmt).all():
            if document.id in seen_docs:
                continue
            seen_docs.add(document.id)
            result.append((clause, document))
        return result

    def delete_for_version(self, version_id: str) -> int:
        """重新解析前清空该版本的派生条款（实体/三元组由外键级联删除）。"""
        stmt = delete(Clause).where(
            Clause.tenant_id == self.tenant_id, Clause.version_id == version_id
        )
        result = self.session.execute(stmt)
        self.session.flush()
        return int(result.rowcount or 0)


class EntityRepository(TenantScopedRepository):
    def bulk_create(self, rows: Sequence[dict[str, Any]]) -> list[Entity]:
        entities = [Entity(tenant_id=self.tenant_id, **row) for row in rows]
        self.session.add_all(entities)
        self.session.flush()
        return entities

    def list_for_clause(self, clause_id: str) -> list[Entity]:
        stmt = (
            self._scoped(Entity)
            .where(Entity.clause_id == clause_id)
            .order_by(Entity.start_offset)
        )
        return list(self.session.scalars(stmt))

    def count_for_version(self, version_id: str) -> int:
        stmt = (
            select(func.count())
            .select_from(Entity)
            .where(Entity.tenant_id == self.tenant_id, Entity.version_id == version_id)
        )
        return int(self.session.scalar(stmt) or 0)


class TripleRepository(TenantScopedRepository):
    def bulk_create(self, rows: Sequence[dict[str, Any]]) -> list[ExtractedTriple]:
        triples = [ExtractedTriple(tenant_id=self.tenant_id, **row) for row in rows]
        self.session.add_all(triples)
        self.session.flush()
        return triples

    def list_for_clause(self, clause_id: str, *, status: str | None = None) -> list[ExtractedTriple]:
        stmt = self._scoped(ExtractedTriple).where(ExtractedTriple.clause_id == clause_id)
        if status:
            stmt = stmt.where(ExtractedTriple.triple_status == status)
        return list(self.session.scalars(stmt.order_by(ExtractedTriple.created_at)))

    def list_for_version(self, version_id: str, *, status: str = "FUSED") -> list[ExtractedTriple]:
        stmt = (
            self._scoped(ExtractedTriple)
            .where(
                ExtractedTriple.version_id == version_id,
                ExtractedTriple.triple_status == status,
            )
            .order_by(ExtractedTriple.created_at)
        )
        return list(self.session.scalars(stmt))

    def count_for_version(self, version_id: str, *, status: str | None = None) -> int:
        stmt = (
            select(func.count())
            .select_from(ExtractedTriple)
            .where(ExtractedTriple.tenant_id == self.tenant_id, ExtractedTriple.version_id == version_id)
        )
        if status:
            stmt = stmt.where(ExtractedTriple.triple_status == status)
        return int(self.session.scalar(stmt) or 0)
