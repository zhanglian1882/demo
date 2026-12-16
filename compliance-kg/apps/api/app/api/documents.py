"""文档接入、解析状态、条款树与条款详情接口。

上传语义：
- 计算 SHA-256 指纹；同租户内已存在相同指纹 → 200 + duplicate=true，不新建版本、不建任务；
- 新文件 → 存对象存储 → 建 DocumentVersion → 建 `ingestion.pipeline` 任务 → **202 + jobId**；
- 指定 documentId 时按版本链追加新版本（version_no+1，supersedes 上一版本）。
"""

from __future__ import annotations

import hashlib
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.deps import (
    TenantContext,
    get_session,
    get_settings_dep,
    get_store,
    require_permission,
    require_tenant,
)
from app.errors import ApiError
from app.schemas import (
    ClauseDetailOut,
    ClauseOut,
    ClauseTreeNode,
    DocumentDetailOut,
    DocumentOut,
    DocumentVersionOut,
    EntityOut,
    TripleOut,
    UploadAccepted,
)
from compliance_core.config import Settings
from compliance_core.models import Clause, Document, DocumentVersion
from compliance_core.repositories import (
    AuditLogRepository,
    ClauseRepository,
    DocumentRepository,
    DocumentVersionRepository,
    EntityRepository,
    JobRepository,
    ProjectRepository,
    TripleRepository,
)
from compliance_ingestion.objectstore import ObjectStore, ObjectStoreError, build_storage_key
from compliance_ingestion.parsing import ParseError, detect_kind

router = APIRouter(prefix="/v1", tags=["documents"])

ALLOWED_DOC_TYPES = {"LAW", "REGULATION", "POLICY", "CONTRACT", "SPEC", "OTHER"}


def _version_out(version: DocumentVersion) -> DocumentVersionOut:
    return DocumentVersionOut.model_validate(version)


def _document_out(
    document: Document, current: DocumentVersion | None, version_count: int = 0
) -> DocumentOut:
    data = DocumentOut.model_validate(document)
    data.current_version = _version_out(current) if current else None
    data.version_count = version_count
    return data


def _pick_current(
    document: Document, versions: list[DocumentVersion]
) -> DocumentVersion | None:
    """优先返回 currentVersionId 指向的版本；解析失败尚未设置时回退到最新版本。

    这样"解析失败"的文档也能在详情里看到失败的版本与错误原因，而不是 currentVersion=null。
    """
    for version in versions:
        if version.id == document.current_version_id:
            return version
    return versions[-1] if versions else None


def _clause_out(clause: Clause) -> ClauseOut:
    return ClauseOut.model_validate(clause)


def _build_tree(clauses: list[Clause]) -> list[ClauseTreeNode]:
    nodes: dict[str, ClauseTreeNode] = {}
    for clause in clauses:
        node = ClauseTreeNode(**_clause_out(clause).model_dump())
        nodes[clause.id] = node
    roots: list[ClauseTreeNode] = []
    for clause in clauses:
        node = nodes[clause.id]
        parent = nodes.get(clause.parent_id) if clause.parent_id else None
        if parent is None:
            roots.append(node)
        else:
            parent.children.append(node)
    return roots


@router.post(
    "/projects/{project_id}/documents",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=UploadAccepted,
    summary="上传文档并发起解析任务（重复文件返回 200 且不重复建版本）",
)
async def upload_document(
    project_id: str,
    response: Response,
    file: UploadFile = File(..., description="PDF 或 DOCX 文件"),
    doc_type: str = Form(default="LAW", alias="docType"),
    title: str | None = Form(default=None),
    document_id: str | None = Form(
        default=None, alias="documentId", description="追加为新版本时传入已有文档 ID"
    ),
    ctx: TenantContext = Depends(require_permission("document.manage")),
    session: Session = Depends(get_session),
    store: ObjectStore = Depends(get_store),
    settings: Settings = Depends(get_settings_dep),
) -> UploadAccepted:
    if doc_type not in ALLOWED_DOC_TYPES:
        raise ApiError(422, "INVALID_DOC_TYPE", f"docType 必须是 {sorted(ALLOWED_DOC_TYPES)} 之一")

    project = ProjectRepository(session, ctx.tenant_id).get(project_id)
    if project is None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "项目不存在")

    filename = file.filename or "upload.bin"
    try:
        kind = detect_kind(filename, file.content_type)
    except ParseError as exc:
        raise ApiError(415, "UNSUPPORTED_FILE_TYPE", str(exc)) from exc

    data = await file.read()
    if not data:
        raise ApiError(422, "EMPTY_FILE", "上传文件为空")
    if len(data) > settings.max_upload_bytes:
        raise ApiError(
            413,
            "FILE_TOO_LARGE",
            f"文件大小 {len(data)} 字节超过上限 {settings.max_upload_bytes} 字节",
        )

    sha256 = hashlib.sha256(data).hexdigest()

    versions_repo = DocumentVersionRepository(session, ctx.tenant_id)
    documents_repo = DocumentRepository(session, ctx.tenant_id)

    existing = versions_repo.find_by_sha256(sha256)
    if existing is not None:
        existing_document = documents_repo.get(existing.document_id)
        response.status_code = status.HTTP_200_OK
        return UploadAccepted(
            document_id=existing.document_id,
            version_id=existing.id,
            version_no=existing.version_no,
            job_id=None,
            parse_status=existing.parse_status,
            duplicate=True,
            links={
                "document": f"/v1/documents/{existing.document_id}",
                "version": f"/v1/documents/{existing.document_id}/versions/{existing.id}",
                "note": "同一租户内已存在相同 SHA-256 的文件"
                + (f"（{existing_document.title}）" if existing_document else ""),
            },
        )

    if document_id:
        document = documents_repo.get(document_id)
        if document is None:
            raise ApiError(404, "DOCUMENT_NOT_FOUND", "文档不存在")
        if document.project_id != project.id:
            raise ApiError(409, "DOCUMENT_PROJECT_MISMATCH", "文档不属于当前项目")
    else:
        document = documents_repo.create(
            project_id=project.id,
            title=(title or filename).strip()[:300],
            doc_type=doc_type,
            created_by=ctx.actor_id,
        )

    version_no = versions_repo.next_version_no(document.id)
    storage_key = build_storage_key(
        tenant_id=ctx.tenant_id,
        document_id=document.id,
        version_no=version_no,
        sha256=sha256,
        filename=filename,
    )
    try:
        store.put(storage_key, data, content_type=file.content_type)
    except ObjectStoreError as exc:
        raise ApiError(502, "OBJECT_STORE_ERROR", f"对象存储写入失败: {exc}") from exc

    version, previous = versions_repo.create(
        document_id=document.id,
        sha256=sha256,
        size_bytes=len(data),
        mime_type=file.content_type or f"application/{kind}",
        original_filename=filename,
        storage_key=storage_key,
        created_by=ctx.actor_id,
    )

    job = JobRepository(session, ctx.tenant_id).create(
        job_type="ingestion.pipeline",
        project_id=project.id,
        payload={"documentId": document.id, "versionId": version.id},
        created_by=ctx.actor_id,
    )
    AuditLogRepository(session, ctx.tenant_id).record(
        action="document.uploaded",
        object_type="Document",
        object_id=document.id,
        actor_id=ctx.actor_id,
        detail={
            "versionId": version.id,
            "versionNo": version.version_no,
            "sha256": sha256,
            "sizeBytes": len(data),
            "jobId": job.id,
            "supersedes": previous.id if previous else None,
        },
    )

    return UploadAccepted(
        document_id=document.id,
        version_id=version.id,
        version_no=version.version_no,
        job_id=job.id,
        parse_status=version.parse_status,
        duplicate=False,
        links={
            "document": f"/v1/documents/{document.id}",
            "clauses": f"/v1/documents/{document.id}/clauses?versionId={version.id}",
            "job": f"/v1/jobs/{job.id}",
        },
    )


@router.get("/documents", response_model=list[DocumentOut], summary="按租户/项目查询文档")
def list_documents(
    project_id: str | None = Query(default=None, alias="projectId"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> list[DocumentOut]:
    documents = DocumentRepository(session, ctx.tenant_id).list(
        project_id=project_id, limit=limit, offset=offset
    )
    versions_repo = DocumentVersionRepository(session, ctx.tenant_id)
    result: list[DocumentOut] = []
    for document in documents:
        versions = versions_repo.list_for_document(document.id)
        current = _pick_current(document, versions)
        result.append(_document_out(document, current, len(versions)))
    return result


@router.get(
    "/documents/{document_id}",
    response_model=DocumentDetailOut,
    summary="文档详情与版本链",
)
def get_document(
    document_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> DocumentDetailOut:
    document = DocumentRepository(session, ctx.tenant_id).get(document_id)
    if document is None:
        raise ApiError(404, "DOCUMENT_NOT_FOUND", "文档不存在")
    versions = DocumentVersionRepository(session, ctx.tenant_id).list_for_document(document.id)
    current = _pick_current(document, versions)
    data = DocumentDetailOut.model_validate(document)
    data.versions = [_version_out(v) for v in versions]
    data.current_version = _version_out(current) if current else None
    data.version_count = len(versions)
    return data


@router.get(
    "/documents/{document_id}/clauses",
    response_model=list[ClauseTreeNode],
    summary="条款树（默认取当前版本）",
)
def get_clause_tree(
    document_id: str,
    version_id: str | None = Query(default=None, alias="versionId"),
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> list[ClauseTreeNode]:
    document = DocumentRepository(session, ctx.tenant_id).get(document_id)
    if document is None:
        raise ApiError(404, "DOCUMENT_NOT_FOUND", "文档不存在")
    versions_repo = DocumentVersionRepository(session, ctx.tenant_id)
    if version_id:
        version = versions_repo.get(version_id)
        if version is None or version.document_id != document.id:
            raise ApiError(404, "VERSION_NOT_FOUND", "文档版本不存在")
    else:
        version = versions_repo.latest_for_document(document.id)
        if version is None:
            raise ApiError(404, "VERSION_NOT_FOUND", "文档尚无版本")
    clauses = ClauseRepository(session, ctx.tenant_id).list_for_version(version.id)
    if not clauses and version.parse_status != "SUCCEEDED":
        # 未解析出条款时给出明确状态，而不是返回空数组让人误以为是空文档
        raise ApiError(
            409,
            "DOCUMENT_NOT_PARSED",
            f"文档版本尚未解析成功（parseStatus={version.parse_status}）",
        )
    return _build_tree(clauses)


@router.get(
    "/clauses/{clause_id}",
    response_model=ClauseDetailOut,
    summary="条款详情（正文 + 坐标 + 实体 + 三元组）",
)
def get_clause(
    clause_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> ClauseDetailOut:
    clause = ClauseRepository(session, ctx.tenant_id).get(clause_id)
    if clause is None:
        raise ApiError(404, "CLAUSE_NOT_FOUND", "条款不存在")
    entities = EntityRepository(session, ctx.tenant_id).list_for_clause(clause.id)
    triples_repo = TripleRepository(session, ctx.tenant_id)
    data = ClauseDetailOut(**_clause_out(clause).model_dump())
    data.entities = [
        EntityOut(
            entity_type=e.entity_type,
            value=e.value,
            normalized_value=e.normalized_value,
            start_offset=e.start_offset,
            end_offset=e.end_offset,
            page=e.page,
            bbox=e.bbox,
            extractor=e.extractor,
            confidence=e.confidence,
        )
        for e in entities
    ]
    data.candidate_triples = [
        TripleOut.model_validate(t)
        for t in triples_repo.list_for_clause(clause.id, status="CANDIDATE")
    ]
    data.fused_triples = [
        TripleOut.model_validate(t)
        for t in triples_repo.list_for_clause(clause.id, status="FUSED")
    ]
    return data


@router.post(
    "/documents/{document_id}/versions/{version_id}/retry",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=UploadAccepted,
    summary="重试解析（异常队列：FAILED 版本重新入队）",
)
def retry_version(
    document_id: str,
    version_id: str,
    ctx: TenantContext = Depends(require_permission("document.manage")),
    session: Session = Depends(get_session),
) -> UploadAccepted:
    documents_repo = DocumentRepository(session, ctx.tenant_id)
    document = documents_repo.get(document_id)
    if document is None:
        raise ApiError(404, "DOCUMENT_NOT_FOUND", "文档不存在")
    versions_repo = DocumentVersionRepository(session, ctx.tenant_id)
    version = versions_repo.get(version_id)
    if version is None or version.document_id != document.id:
        raise ApiError(404, "VERSION_NOT_FOUND", "文档版本不存在")
    if version.parse_status == "RUNNING":
        raise ApiError(409, "VERSION_BUSY", "该版本正在解析中，暂不可重试")

    job = JobRepository(session, ctx.tenant_id).create(
        job_type="ingestion.pipeline",
        project_id=document.project_id,
        payload={"documentId": document.id, "versionId": version.id, "retry": True},
        created_by=ctx.actor_id,
    )
    previous_status = version.parse_status
    versions_repo.mark(version, parse_status="QUEUED", error_message=None)
    AuditLogRepository(session, ctx.tenant_id).record(
        action="document.retried",
        object_type="DocumentVersion",
        object_id=version.id,
        actor_id=ctx.actor_id,
        detail={"jobId": job.id, "previousStatus": previous_status},
    )
    return UploadAccepted(
        document_id=document.id,
        version_id=version.id,
        version_no=version.version_no,
        job_id=job.id,
        parse_status=version.parse_status,
        duplicate=False,
        links={"job": f"/v1/jobs/{job.id}"},
    )


__all__ = ["router", "_build_tree"]
