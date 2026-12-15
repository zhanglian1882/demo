"""引用校验：存在性、引文一致性、坐标有效性。

规则：
- 存在性：`clause_id + version_no` 必须能在当前租户、当前项目的条款正本中取到；
- 一致性：引文（quote / contentPreview）必须能在条款正文中按归一化文本匹配；
- 坐标有效性：
  - PDF：页码必须在 `1..page_count`，bbox 必须落在页面尺寸内；
  - DOCX：段落序号必须在 `1..paragraph_count` 且与条款锚定的段落一致；
  - 任一失败即 `accepted=false`，该证据不能作为放行依据。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from compliance_core.models import Clause, Document, DocumentVersion
from compliance_core.repositories import RetrievalCorpusRepository
from compliance_retrieval.tokenize import normalize_text

PageSizeResolver = Callable[[DocumentVersion, int], tuple[float, float] | None]

KIND_PDF = "pdf"
KIND_DOCX = "docx"
KIND_UNKNOWN = "unknown"


@dataclass(frozen=True)
class CitationIssue:
    code: str
    message: str
    field: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "field": self.field}


@dataclass
class CitationResult:
    clause_id: str | None
    clause_no: str | None
    document_id: str | None
    version_no: int | None
    page: int | None
    bbox: list[float] | None
    paragraph_index: int | None
    quote: str | None
    existence_ok: bool = False
    consistency_ok: bool = False
    coordinate_ok: bool = False
    accepted: bool = False
    issues: list[CitationIssue] = field(default_factory=list)

    def add(self, code: str, message: str, field: str | None = None) -> None:
        self.issues.append(CitationIssue(code=code, message=message, field=field))

    def to_dict(self) -> dict[str, Any]:
        return {
            "clauseId": self.clause_id,
            "clauseNo": self.clause_no,
            "documentId": self.document_id,
            "versionNo": self.version_no,
            "page": self.page,
            "bbox": self.bbox,
            "paragraphIndex": self.paragraph_index,
            "quote": self.quote,
            "existenceOk": self.existence_ok,
            "consistencyOk": self.consistency_ok,
            "coordinateOk": self.coordinate_ok,
            "accepted": self.accepted,
            "issues": [issue.to_dict() for issue in self.issues],
        }

    def to_row(self, *, target_type: str, target_id: str, fused_finding_id: str | None) -> dict[str, Any]:
        return {
            "fused_finding_id": fused_finding_id,
            "target_type": target_type,
            "target_id": target_id,
            "clause_id": self.clause_id,
            "clause_no": self.clause_no,
            "document_id": self.document_id,
            "version_no": self.version_no,
            "page": self.page,
            "bbox": self.bbox,
            "paragraph_index": self.paragraph_index,
            "quote": self.quote,
            "existence_ok": self.existence_ok,
            "consistency_ok": self.consistency_ok,
            "coordinate_ok": self.coordinate_ok,
            "accepted": self.accepted,
            "issues": [issue.to_dict() for issue in self.issues],
        }


def summarize_checks(results: list[CitationResult]) -> dict[str, Any]:
    if not results:
        return {
            "status": "UNCHECKED",
            "total": 0,
            "accepted": 0,
            "rejected": 0,
            "byCode": {},
            "existenceFailed": 0,
            "consistencyFailed": 0,
            "coordinateFailed": 0,
        }
    accepted = sum(1 for item in results if item.accepted)
    by_code: dict[str, int] = {}
    for item in results:
        for issue in item.issues:
            by_code[issue.code] = by_code.get(issue.code, 0) + 1
    if accepted == len(results):
        status = "ACCEPTED"
    elif accepted == 0:
        status = "REJECTED"
    else:
        status = "PARTIAL"
    return {
        "status": status,
        "total": len(results),
        "accepted": accepted,
        "rejected": len(results) - accepted,
        "byCode": by_code,
        "existenceFailed": sum(1 for item in results if not item.existence_ok),
        "consistencyFailed": sum(1 for item in results if not item.consistency_ok),
        "coordinateFailed": sum(1 for item in results if not item.coordinate_ok),
    }


def document_kind(document: Document, version: DocumentVersion) -> str:
    name = (version.original_filename or "").lower()
    mime = (version.mime_type or "").lower()
    if name.endswith(".pdf") or "pdf" in mime:
        return KIND_PDF
    if name.endswith(".docx") or "wordprocessingml" in mime or "msword" in mime:
        return KIND_DOCX
    return KIND_UNKNOWN


def _as_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _bbox_ok(bbox: Any) -> tuple[bool, list[float] | None]:
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return False, None
    values: list[float] = []
    for item in bbox:
        if isinstance(item, bool):
            return False, None
        try:
            number = float(item)
        except (TypeError, ValueError):
            return False, None
        if number != number:  # NaN
            return False, None
        values.append(number)
    if values[0] < 0 or values[1] < 0:
        return False, values
    if values[0] >= values[2] or values[1] >= values[3]:
        return False, values
    return True, values


class CitationValidator:
    def __init__(
        self,
        session: Session,
        *,
        tenant_id: str,
        project_id: str,
        page_size_resolver: PageSizeResolver | None = None,
    ) -> None:
        self.session = session
        self.tenant_id = tenant_id
        self.project_id = project_id
        self.page_size_resolver = page_size_resolver
        self.corpus = RetrievalCorpusRepository(session, tenant_id)
        self._page_size_cache: dict[tuple[str, int], tuple[float, float] | None] = {}

    def _page_size(
        self, version: DocumentVersion, page_no: int
    ) -> tuple[float, float] | None:
        key = (version.id, page_no)
        if key in self._page_size_cache:
            return self._page_size_cache[key]
        size = None
        if self.page_size_resolver is not None:
            try:
                size = self.page_size_resolver(version, page_no)
            except Exception:
                size = None
        self._page_size_cache[key] = size
        return size

    def _resolve_context(
        self, evidence: dict[str, Any]
    ) -> tuple[Clause, Document, DocumentVersion] | None:
        clause_id = evidence.get("clauseId") or evidence.get("clause_id")
        if clause_id:
            return self.corpus.get_context(str(clause_id))
        clause_no = evidence.get("clauseNo") or evidence.get("clause_no")
        document_id = evidence.get("documentId") or evidence.get("document_id")
        if clause_no and document_id:
            return self.corpus.find_by_clause_no(
                document_id=str(document_id),
                clause_no=str(clause_no),
                version_id=evidence.get("versionId") or evidence.get("version_id"),
            )
        return None

    def validate_evidence(self, evidence: dict[str, Any]) -> CitationResult:
        evidence = evidence or {}
        provided_paragraph = _as_int(
            evidence.get("paragraphIndex") or evidence.get("paragraph_index")
        )
        result = CitationResult(
            clause_id=evidence.get("clauseId") or evidence.get("clause_id"),
            clause_no=evidence.get("clauseNo") or evidence.get("clause_no"),
            document_id=evidence.get("documentId") or evidence.get("document_id"),
            version_no=_as_int(evidence.get("versionNo") or evidence.get("version")),
            page=_as_int(evidence.get("page")),
            bbox=list(evidence["bbox"]) if isinstance(evidence.get("bbox"), list) else None,
            paragraph_index=provided_paragraph,
            quote=(
                evidence.get("quote")
                or evidence.get("contentPreview")
                or evidence.get("snippet")
            ),
        )

        context = self._resolve_context(evidence)
        if context is None:
            has_ref = bool(evidence.get("ref"))
            has_locator = bool(
                evidence.get("clauseId")
                or evidence.get("clause_id")
                or (
                    (evidence.get("clauseNo") or evidence.get("clause_no"))
                    and (evidence.get("documentId") or evidence.get("document_id"))
                )
            )
            if has_ref and not has_locator:
                result.add(
                    "CLAUSE_NOT_FOUND",
                    "条款引用无法在正本中解析（外部法规或文档未入库）",
                    "ref",
                )
            elif not (
                evidence.get("clauseId")
                or evidence.get("clause_id")
                or evidence.get("clauseNo")
                or evidence.get("clause_no")
            ):
                result.add("CLAUSE_REF_MISSING", "证据未提供 clauseId 或 clauseNo", "clauseId")
            else:
                result.add(
                    "CLAUSE_NOT_FOUND",
                    "条款正本不存在（或不属于当前租户/项目）",
                    "clauseId",
                )
            return result

        clause, document, version = context
        result.clause_id = clause.id
        result.clause_no = clause.clause_no
        result.document_id = document.id
        result.version_no = version.version_no if result.version_no is None else result.version_no
        result.page = clause.page if result.page is None else result.page
        result.bbox = list(clause.bbox) if result.bbox is None and clause.bbox else result.bbox
        result.paragraph_index = (
            clause.paragraph_index
            if result.paragraph_index is None
            else result.paragraph_index
        )

        result.existence_ok = True
        if document.project_id != self.project_id:
            result.existence_ok = False
            result.add("CLAUSE_OUT_OF_PROJECT", "条款不属于当前项目", "documentId")
        if result.version_no is not None and result.version_no != version.version_no:
            result.existence_ok = False
            result.add(
                "CLAUSE_VERSION_MISMATCH",
                f"证据版本 v{result.version_no} 与条款正本 v{version.version_no} 不一致",
                "versionNo",
            )

        # 引文一致性
        quote = result.quote
        normalized_content = normalize_text(clause.content)
        normalized_quote = normalize_text(quote)
        if not normalized_quote:
            result.add("QUOTE_MISSING", "证据未提供可核对的引文", "quote")
        elif normalized_quote not in normalized_content:
            result.add("QUOTE_MISMATCH", "引文无法在条款正文中匹配", "quote")
        else:
            result.consistency_ok = True

        # 坐标有效性
        kind = document_kind(document, version)
        result.coordinate_ok = self._check_coordinates(
            result, version=version, kind=kind, clause=clause
        )
        result.accepted = (
            result.existence_ok and result.consistency_ok and result.coordinate_ok
        )
        return result

    def _check_coordinates(
        self,
        result: CitationResult,
        *,
        version: DocumentVersion,
        kind: str,
        clause: Clause,
    ) -> bool:
        ok = True
        page = result.page
        bbox = result.bbox
        paragraph = result.paragraph_index
        page_count = version.page_count

        if kind == KIND_DOCX:
            if bbox is not None:
                result.add(
                    "BBOX_UNEXPECTED_FOR_DOCX",
                    "DOCX 无分页坐标，不应提供 bbox",
                    "bbox",
                )
                ok = False
            if paragraph is None:
                result.add("DOCX_PARAGRAPH_MISSING", "DOCX 证据缺少段落序号", "paragraphIndex")
                ok = False
            else:
                if paragraph < 1:
                    result.add(
                        "DOCX_PARAGRAPH_OUT_OF_RANGE",
                        f"段落序号 {paragraph} 小于 1",
                        "paragraphIndex",
                    )
                    ok = False
                elif version.paragraph_count and paragraph > version.paragraph_count:
                    result.add(
                        "DOCX_PARAGRAPH_OUT_OF_RANGE",
                        f"段落序号 {paragraph} 超出文档段落总数 {version.paragraph_count}",
                        "paragraphIndex",
                    )
                    ok = False
                elif clause.paragraph_index is not None and paragraph != clause.paragraph_index:
                    result.add(
                        "DOCX_PARAGRAPH_MISMATCH",
                        f"证据段落 {paragraph} 与条款锚定段落 {clause.paragraph_index} 不一致",
                        "paragraphIndex",
                    )
                    ok = False
            return ok

        # PDF / 未知格式：校验页码与 bbox
        if page is not None and page_count and not (1 <= page <= page_count):
            result.add(
                "PAGE_OUT_OF_RANGE",
                f"页码 {page} 超出文档页码范围 1..{page_count}",
                "page",
            )
            ok = False
        if kind == KIND_PDF and page is None:
            result.add("PDF_PAGE_MISSING", "PDF 证据缺少页码", "page")
            ok = False
        if bbox is not None:
            valid, values = _bbox_ok(bbox)
            result.bbox = values
            if not valid:
                result.add("BBOX_INVALID", "bbox 结构非法（需 4 个数值且 x0<x1, y0<y1）", "bbox")
                return False
            if page is not None and self.page_size_resolver is not None:
                size = self._page_size(version, page)
                if size is None:
                    result.add("PAGE_SIZE_UNKNOWN", "无法读取页面尺寸，bbox 不能验证", "bbox")
                    ok = False
                else:
                    width, height = size
                    if (
                        values[0] < -1
                        or values[1] < -1
                        or values[2] > width + 1
                        or values[3] > height + 1
                    ):
                        result.add(
                            "BBOX_OUT_OF_PAGE",
                            f"bbox {values} 超出页面尺寸 {round(width, 2)}x{round(height, 2)}",
                            "bbox",
                        )
                        ok = False
        return ok


__all__ = [
    "CitationIssue",
    "CitationResult",
    "CitationValidator",
    "PageSizeResolver",
    "document_kind",
    "summarize_checks",
]
