"""条款比对、影响分析、变更集、快照与回退接口。

流程与设计文档「动态更新流程」对齐：
1. 新版本文件接入并绑定原版本链（第二阶段已实现）；
2. 版本比对 → 新增/修改/废止/拆分/合并差异；
3. 影响预览 → 条款/实体/关系/规则/历史 Finding/索引；
4. 创建变更集（生成图谱快照，draft）；
5. 人工确认无法锚定的拆分/合并差异；
6. 应用变更集（条款效力 + 图谱投影 + 索引占位，失败整体回滚）；
7. 回退变更集（按快照恢复，历史 Finding 不变）。
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.deps import TenantContext, get_graph, get_session, require_tenant
from app.errors import ApiError
from app.schemas import (
    ChangeSetApplyOut,
    ChangeSetApplyRequest,
    ChangeSetCreate,
    ChangeSetDetailOut,
    ChangeSetOut,
    ChangeSetRollbackOut,
    ClauseDiffOut,
    ClauseDiffReviewOut,
    ClauseDiffReviewRequest,
    DocumentVersionOut,
    GraphSnapshotOut,
    ImpactItemOut,
    ImpactPreviewOut,
    VersionCompareOut,
)
from compliance_core.enums import ReviewStatus
from compliance_core.graph import GraphStore
from compliance_core.models import ChangeSet, Clause, ClauseDiff, Document, DocumentVersion
from compliance_core.repositories import (
    AuditLogRepository,
    ChangeSetItemRepository,
    ChangeSetRepository,
    ClauseDiffRepository,
    ClauseRepository,
    DocumentRepository,
    DocumentVersionRepository,
    GraphSnapshotRepository,
    IndexOutboxRepository,
)
from compliance_changes.changeset import (
    ChangeSetError,
    apply_change_set,
    rollback_change_set,
)
from compliance_changes.impact import analyze_impact
from compliance_changes.service import (
    compare_versions,
    create_change_set,
    serialize_diff,
)
from compliance_changes.diff import summarize

router = APIRouter(prefix="/v1", tags=["changes"])


# ---- 公共读取 -----------------------------------------------------
def _get_document(session: Session, tenant_id: str, document_id: str) -> Document:
    document = DocumentRepository(session, tenant_id).get(document_id)
    if document is None:
        raise ApiError(404, "DOCUMENT_NOT_FOUND", "文档不存在")
    return document


def _get_version(
    session: Session, tenant_id: str, document: Document, version_id: str
) -> DocumentVersion:
    version = DocumentVersionRepository(session, tenant_id).get(version_id)
    if version is None or version.document_id != document.id:
        raise ApiError(404, "VERSION_NOT_FOUND", "文档版本不存在")
    return version


def _resolve_versions(
    session: Session,
    tenant_id: str,
    document: Document,
    from_version_id: str | None,
    to_version_id: str | None,
) -> tuple[DocumentVersion, DocumentVersion]:
    repo = DocumentVersionRepository(session, tenant_id)
    versions = repo.list_for_document(document.id)
    if not versions:
        raise ApiError(404, "VERSION_NOT_FOUND", "文档尚无版本")

    if to_version_id:
        to_version = _get_version(session, tenant_id, document, to_version_id)
    else:
        to_version = versions[-1]

    if from_version_id:
        from_version = _get_version(session, tenant_id, document, from_version_id)
    else:
        index = next(
            (i for i, item in enumerate(versions) if item.id == to_version.id), None
        )
        if index is None or index == 0:
            raise ApiError(
                422,
                "FROM_VERSION_REQUIRED",
                "无法自动推断起始版本：请显式传入 fromVersionId",
            )
        from_version = versions[index - 1]

    if from_version.id == to_version.id:
        raise ApiError(422, "VERSION_SAME", "fromVersionId 与 toVersionId 不能相同")
    if from_version.parse_status != "SUCCEEDED" or to_version.parse_status != "SUCCEEDED":
        raise ApiError(
            409,
            "VERSION_NOT_PARSED",
            "参与比对的版本必须解析成功"
            f"（from={from_version.parse_status}, to={to_version.parse_status}）",
        )
    return from_version, to_version


def _diff_out(row: ClauseDiff) -> ClauseDiffOut:
    data = ClauseDiffOut.model_validate(row)
    detail = row.detail or {}
    data.from_title = detail.get("fromClauseNos") or []
    data.to_title = detail.get("toClauseNos") or []
    data.from_content = detail.get("fromContent") or []
    data.to_content = detail.get("toContent") or []
    return data


def _snapshot_out(row: GraphSnapshot) -> GraphSnapshotOut:
    return GraphSnapshotOut.model_validate(row)


def _change_set_detail(
    session: Session, tenant_id: str, change_set: ChangeSet
) -> ChangeSetDetailOut:
    data = ChangeSetDetailOut.model_validate(change_set)
    data.diffs = [
        _diff_out(row)
        for row in ClauseDiffRepository(session, tenant_id).list(
            change_set_id=change_set.id,
            limit=2000,
        )
    ]
    data.items = [
        ImpactItemOut.model_validate(row)
        for row in ChangeSetItemRepository(session, tenant_id).list_for_set(change_set.id)
    ]
    data.snapshots = [
        _snapshot_out(row)
        for row in GraphSnapshotRepository(session, tenant_id).list(
            change_set_id=change_set.id
        )
    ]
    data.index_outbox = [
        {
            "id": row.id,
            "action": row.action,
            "status": row.status,
            "clauseId": row.clause_id,
            "versionId": row.version_id,
            "target": row.target,
        }
        for row in IndexOutboxRepository(session, tenant_id).list_for_set(change_set.id)
    ]
    return data


# ---- 版本比对 / 影响预览 -----------------------------------------
@router.get(
    "/documents/{document_id}/versions/compare",
    response_model=VersionCompareOut,
    summary="同一文档两个版本的条款比对（五类差异 + 待人工锚定队列）",
)
def compare_document_versions(
    document_id: str,
    from_version_id: str | None = Query(default=None, alias="fromVersionId"),
    to_version_id: str | None = Query(default=None, alias="toVersionId"),
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> VersionCompareOut:
    document = _get_document(session, ctx.tenant_id, document_id)
    from_version, to_version = _resolve_versions(
        session, ctx.tenant_id, document, from_version_id, to_version_id
    )
    results = compare_versions(
        session,
        ctx.tenant_id,
        document=document,
        from_version=from_version,
        to_version=to_version,
    )
    diffs = [serialize_diff(item) for item in results]
    return VersionCompareOut(
        document_id=document.id,
        from_version=DocumentVersionOut.model_validate(from_version),
        to_version=DocumentVersionOut.model_validate(to_version),
        summary=summarize(results),
        diffs=diffs,
        needs_review=[item for item in diffs if item["needsReview"]],
    )


@router.get(
    "/documents/{document_id}/impact-preview",
    response_model=ImpactPreviewOut,
    summary="影响预览：条款 → 实体/关系 → 规则 → 历史 Finding → 索引",
)
def preview_impact(
    document_id: str,
    from_version_id: str | None = Query(default=None, alias="fromVersionId"),
    to_version_id: str | None = Query(default=None, alias="toVersionId"),
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> ImpactPreviewOut:
    document = _get_document(session, ctx.tenant_id, document_id)
    from_version, to_version = _resolve_versions(
        session, ctx.tenant_id, document, from_version_id, to_version_id
    )
    results = compare_versions(
        session,
        ctx.tenant_id,
        document=document,
        from_version=from_version,
        to_version=to_version,
    )
    impact = analyze_impact(session, ctx.tenant_id, document=document, diffs=results)
    return ImpactPreviewOut(
        document_id=document.id,
        from_version_id=from_version.id,
        to_version_id=to_version.id,
        summary=impact["summary"],
        items=[ImpactItemOut(**item) for item in impact["items"]],
    )


# ---- 变更集 -------------------------------------------------------
@router.post(
    "/documents/{document_id}/change-sets",
    status_code=status.HTTP_201_CREATED,
    response_model=ChangeSetDetailOut,
    summary="创建变更集（差异 + 影响清单 + 图谱快照，状态 draft）",
)
def create_document_change_set(
    document_id: str,
    payload: ChangeSetCreate,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
    graph: GraphStore = Depends(get_graph),
) -> ChangeSetDetailOut:
    document = _get_document(session, ctx.tenant_id, document_id)
    from_version = _get_version(session, ctx.tenant_id, document, payload.from_version_id)
    to_version = _get_version(session, ctx.tenant_id, document, payload.to_version_id)
    if from_version.id == to_version.id:
        raise ApiError(422, "VERSION_SAME", "fromVersionId 与 toVersionId 不能相同")
    if from_version.parse_status != "SUCCEEDED" or to_version.parse_status != "SUCCEEDED":
        raise ApiError(409, "VERSION_NOT_PARSED", "参与比对的版本必须解析成功")
    created = create_change_set(
        session,
        graph,
        ctx.tenant_id,
        document=document,
        from_version=from_version,
        to_version=to_version,
        title=payload.title,
        actor_id=ctx.actor_id,
    )
    detail = ChangeSetDetailOut.model_validate(created.change_set)
    detail.diffs = [_diff_out(row) for row in created.diffs]
    detail.items = [ImpactItemOut.model_validate(row) for row in created.items]
    detail.snapshots = [_snapshot_out(created.snapshot)]
    detail.index_outbox = []
    return detail


@router.get("/change-sets", response_model=list[ChangeSetOut], summary="变更集列表")
def list_change_sets(
    document_id: str | None = Query(default=None, alias="documentId"),
    project_id: str | None = Query(default=None, alias="projectId"),
    change_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> list[ChangeSetOut]:
    rows = ChangeSetRepository(session, ctx.tenant_id).list(
        document_id=document_id,
        project_id=project_id,
        status=change_status,
        limit=limit,
        offset=offset,
    )
    return [ChangeSetOut.model_validate(row) for row in rows]


@router.get(
    "/change-sets/{change_set_id}",
    response_model=ChangeSetDetailOut,
    summary="变更集详情（差异、影响、快照、索引占位）",
)
def get_change_set(
    change_set_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> ChangeSetDetailOut:
    change_set = ChangeSetRepository(session, ctx.tenant_id).get(change_set_id)
    if change_set is None:
        raise ApiError(404, "CHANGE_SET_NOT_FOUND", "变更集不存在")
    return _change_set_detail(session, ctx.tenant_id, change_set)


def _load_clause_map(
    session: Session, tenant_id: str, diffs: list[ClauseDiff]
) -> dict[str, Clause]:
    repo = ClauseRepository(session, tenant_id)
    clause_map: dict[str, Clause] = {}
    for diff in diffs:
        for clause_id in [*diff.from_clause_ids, *diff.to_clause_ids]:
            if clause_id in clause_map:
                continue
            row = repo.get(clause_id)
            if row is not None:
                clause_map[clause_id] = row
    return clause_map


@router.post(
    "/change-sets/{change_set_id}/apply",
    response_model=ChangeSetApplyOut,
    summary="应用变更集（条款效力 + 图谱投影 + 索引占位；失败整体回滚，幂等）",
)
def apply_change_set_api(
    change_set_id: str,
    payload: ChangeSetApplyRequest | None = None,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
    graph: GraphStore = Depends(get_graph),
) -> ChangeSetApplyOut:
    change_set = ChangeSetRepository(session, ctx.tenant_id).get(change_set_id)
    if change_set is None:
        raise ApiError(404, "CHANGE_SET_NOT_FOUND", "变更集不存在")
    diffs = ClauseDiffRepository(session, ctx.tenant_id).list(
        change_set_id=change_set.id,
        limit=2000,
    )
    snapshot = GraphSnapshotRepository(session, ctx.tenant_id).latest_for_set(change_set.id)
    if snapshot is None:
        raise ApiError(409, "SNAPSHOT_MISSING", "变更集缺少图谱快照，不能应用")
    version_nos = {
        change_set.from_version_id: _version_no(session, ctx.tenant_id, change_set.from_version_id),
        change_set.to_version_id: _version_no(session, ctx.tenant_id, change_set.to_version_id),
    }
    try:
        result = apply_change_set(
            session,
            graph,
            ctx.tenant_id,
            change_set=change_set,
            diffs=diffs,
            snapshot=snapshot,
            clause_map=_load_clause_map(session, ctx.tenant_id, diffs),
            version_nos=version_nos,
            actor_id=ctx.actor_id,
            force=bool(payload.force) if payload else False,
        )
    except ChangeSetError as exc:
        raise ApiError(exc.status, exc.code, exc.message, exc.details) from exc
    return ChangeSetApplyOut(
        already_applied=bool(result.get("alreadyApplied")),
        change_set_id=change_set.id,
        status=str(result.get("status")),
        snapshot_id=result.get("snapshotId"),
        stats={
            key: value
            for key, value in result.items()
            if key
            not in {
                "alreadyApplied",
                "changeSetId",
                "status",
                "snapshotId",
            }
        },
    )


@router.post(
    "/change-sets/{change_set_id}/rollback",
    response_model=ChangeSetRollbackOut,
    summary="回退变更集（按快照恢复图谱与条款效力，历史 Finding 不变，幂等）",
)
def rollback_change_set_api(
    change_set_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
    graph: GraphStore = Depends(get_graph),
) -> ChangeSetRollbackOut:
    change_set = ChangeSetRepository(session, ctx.tenant_id).get(change_set_id)
    if change_set is None:
        raise ApiError(404, "CHANGE_SET_NOT_FOUND", "变更集不存在")
    snapshot = GraphSnapshotRepository(session, ctx.tenant_id).latest_for_set(change_set.id)
    try:
        result = rollback_change_set(
            session,
            graph,
            ctx.tenant_id,
            change_set=change_set,
            snapshot=snapshot,
            actor_id=ctx.actor_id,
        )
    except ChangeSetError as exc:
        raise ApiError(exc.status, exc.code, exc.message, exc.details) from exc
    return ChangeSetRollbackOut(
        already_rolled_back=bool(result.get("alreadyRolledBack")),
        change_set_id=change_set.id,
        status=str(result.get("status")),
        snapshot_id=result.get("snapshotId"),
        restored=result.get("restored") or {},
        validity_rows_removed=int(result.get("validityRowsRemoved") or 0),
        validity_states_restored=int(result.get("validityStatesRestored") or 0),
        indexes_reverted=int(result.get("indexesReverted") or 0),
        findings_changed=int(result.get("findingsChanged") or 0),
    )


@router.get(
    "/change-sets/{change_set_id}/snapshots",
    response_model=list[GraphSnapshotOut],
    summary="变更集的图谱快照列表",
)
def list_snapshots(
    change_set_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> list[GraphSnapshotOut]:
    change_set = ChangeSetRepository(session, ctx.tenant_id).get(change_set_id)
    if change_set is None:
        raise ApiError(404, "CHANGE_SET_NOT_FOUND", "变更集不存在")
    rows = GraphSnapshotRepository(session, ctx.tenant_id).list(change_set_id=change_set_id)
    return [_snapshot_out(row) for row in rows]


# ---- 人工锚定确认 -------------------------------------------------
@router.get(
    "/clause-diffs",
    response_model=list[ClauseDiffOut],
    summary="条款差异 / 人工确认队列（needsReview=true）",
)
def list_clause_diffs(
    document_id: str | None = Query(default=None, alias="documentId"),
    change_set_id: str | None = Query(default=None, alias="changeSetId"),
    needs_review: bool | None = Query(default=None, alias="needsReview"),
    review_status: str | None = Query(default=None, alias="reviewStatus"),
    change_type: str | None = Query(default=None, alias="changeType"),
    limit: int = Query(default=500, ge=1, le=2000),
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> list[ClauseDiffOut]:
    if change_set_id:
        change_set = ChangeSetRepository(session, ctx.tenant_id).get(change_set_id)
        if change_set is None:
            raise ApiError(404, "CHANGE_SET_NOT_FOUND", "变更集不存在")
        document_id = change_set.document_id
    rows = ClauseDiffRepository(session, ctx.tenant_id).list(
        change_set_id=change_set_id,
        document_id=document_id,
        needs_review=needs_review,
        review_status=review_status,
        change_type=change_type,
        limit=limit,
    )
    return [_diff_out(row) for row in rows]


@router.post(
    "/clause-diffs/{diff_id}/review",
    response_model=ClauseDiffReviewOut,
    summary="人工确认无法自动锚定的差异（锚定确认 / 驳回）",
)
def review_clause_diff(
    diff_id: str,
    payload: ClauseDiffReviewRequest,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> ClauseDiffReviewOut:
    repo = ClauseDiffRepository(session, ctx.tenant_id)
    row = repo.get(diff_id)
    if row is None:
        raise ApiError(404, "CLAUSE_DIFF_NOT_FOUND", "条款差异不存在")
    if row.review_status != ReviewStatus.PENDING.value:
        raise ApiError(
            409,
            "DIFF_ALREADY_REVIEWED",
            f"该差异已处理（reviewStatus={row.review_status}），不能重复确认",
        )
    detail = dict(row.detail or {})
    if payload.target_clause_ids:
        detail["reviewTargetClauseIds"] = payload.target_clause_ids
    row.detail = detail
    repo.mark_reviewed(
        row,
        decision=payload.decision.lower(),
        note=payload.note,
        actor_id=ctx.actor_id,
        reviewed_at=datetime.now(timezone.utc),
    )
    AuditLogRepository(session, ctx.tenant_id).record(
        action="clause_diff.reviewed",
        object_type="ClauseDiff",
        object_id=row.id,
        actor_id=ctx.actor_id,
        detail={
            "decision": payload.decision,
            "note": payload.note,
            "clauseNo": row.clause_no,
            "changeType": row.change_type,
            "targetClauseIds": payload.target_clause_ids,
        },
    )
    return ClauseDiffReviewOut(**_diff_out(row).model_dump())


def _version_no(session: Session, tenant_id: str, version_id: str) -> int:
    version = DocumentVersionRepository(session, tenant_id).get(version_id)
    return version.version_no if version is not None else 0


__all__ = ["router"]
