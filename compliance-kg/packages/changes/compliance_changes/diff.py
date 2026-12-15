"""条款比对：按 clause_no 精确对齐 + 文本相似度锚定，输出五类差异。

对齐策略（可复现、不依赖模型）：
1. 同 clause_no 先配对，文本相似度 ≥ unchanged_threshold 视为未变化（不输出）；
2. 剩余旧条款若被某个已配对的新条款正文覆盖（相似度 ≥ cover_threshold）→ 合并 MERGED；
3. 剩余新条款若被某个已配对的旧条款正文覆盖 → 拆分 SPLIT；
4. 剩余新旧条款按正文相似度 ≥ anchor_threshold 一一锚定 → 修改 MODIFIED（编号可能变化）；
5. 仍未锚定的旧条款 → 废止 REPEALED，新条款 → 新增 ADDED。

拆分/合并属于"无法按条款号直接锚定"的差异，一律标记 needs_review=True 进入人工确认队列。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Iterable

from compliance_core.enums import DiffChangeType

UNCHANGED_THRESHOLD = 0.985
ANCHOR_THRESHOLD = 0.70
COVER_THRESHOLD = 0.45

_WS_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class ClauseSnapshot:
    """比对使用的条款只读视图（与 ORM 解耦，便于单元测试）。"""

    clause_id: str
    clause_no: str
    clause_type: str
    level: int
    title: str | None
    content: str
    ordinal: int
    version_id: str = ""

    @classmethod
    def from_row(cls, row: Any) -> "ClauseSnapshot":
        return cls(
            clause_id=row.id,
            clause_no=row.clause_no,
            clause_type=row.clause_type,
            level=row.level,
            title=row.title,
            content=row.content or "",
            ordinal=row.ordinal,
            version_id=row.version_id,
        )

    @property
    def body(self) -> str:
        """去掉条款号前缀与空白后的正文，用于相似度计算。"""
        text = self.content or ""
        if text.startswith(self.clause_no):
            text = text[len(self.clause_no) :]
        return _WS_RE.sub("", text)


@dataclass
class DiffResult:
    change_type: str
    clause_no: str
    from_clauses: list[ClauseSnapshot] = field(default_factory=list)
    to_clauses: list[ClauseSnapshot] = field(default_factory=list)
    similarity: float = 0.0
    needs_review: bool = False
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "changeType": self.change_type,
            "clauseNo": self.clause_no,
            "fromClauseIds": [item.clause_id for item in self.from_clauses],
            "toClauseIds": [item.clause_id for item in self.to_clauses],
            "fromClauseNos": [item.clause_no for item in self.from_clauses],
            "toClauseNos": [item.clause_no for item in self.to_clauses],
            "similarity": round(self.similarity, 4),
            "needsReview": self.needs_review,
            "detail": self.detail,
        }


@dataclass
class _Pair:
    type: str
    olds: list[ClauseSnapshot]
    news: list[ClauseSnapshot]
    similarity: float
    needs_review: bool = False
    detail: dict[str, Any] = field(default_factory=dict)


def similarity(left: str, right: str) -> float:
    if not left and not right:
        return 1.0
    if not left or not right:
        return 0.0
    return SequenceMatcher(None, left, right).ratio()


def _preview(value: str, limit: int = 200) -> str:
    return value[:limit]


def _result_from_pair(pair: _Pair) -> DiffResult:
    detail = {
        "method": pair.detail.get("method", "similarity_anchor"),
        "fromPreview": _preview(pair.olds[0].body) if pair.olds else "",
        "toPreview": _preview(pair.news[0].body) if pair.news else "",
        **pair.detail,
    }
    return DiffResult(
        change_type=pair.type,
        clause_no=pair.olds[0].clause_no if pair.olds else pair.news[0].clause_no,
        from_clauses=list(pair.olds),
        to_clauses=list(pair.news),
        similarity=pair.similarity,
        needs_review=pair.needs_review,
        detail=detail,
    )


def compute_diffs(
    from_clauses: Iterable[ClauseSnapshot],
    to_clauses: Iterable[ClauseSnapshot],
    *,
    unchanged_threshold: float = UNCHANGED_THRESHOLD,
    anchor_threshold: float = ANCHOR_THRESHOLD,
    cover_threshold: float = COVER_THRESHOLD,
) -> list[DiffResult]:
    """返回五类差异（不含未变化条款），排序：按旧条款 ordinal，其次新条款 ordinal。"""
    olds = sorted(from_clauses, key=lambda item: item.ordinal)
    news = sorted(to_clauses, key=lambda item: item.ordinal)

    news_by_no: dict[str, list[ClauseSnapshot]] = {}
    for item in news:
        news_by_no.setdefault(item.clause_no, []).append(item)

    matched_old: set[str] = set()
    matched_new: set[str] = set()
    pairs: list[_Pair] = []

    # 1) 同编号配对
    for old in olds:
        candidates = [
            item
            for item in news_by_no.get(old.clause_no, [])
            if item.clause_id not in matched_new
        ]
        if not candidates:
            continue
        new = candidates[0]
        matched_old.add(old.clause_id)
        matched_new.add(new.clause_id)
        ratio = similarity(old.body, new.body)
        if ratio >= unchanged_threshold:
            continue
        pairs.append(
            _Pair(
                type=DiffChangeType.MODIFIED.value,
                olds=[old],
                news=[new],
                similarity=ratio,
                detail={"method": "same_clause_no"},
            )
        )

    # 2) 合并：剩余旧条款被已配对的新条款正文覆盖
    for old in olds:
        if old.clause_id in matched_old:
            continue
        best: tuple[_Pair, float] | None = None
        for pair in pairs:
            if pair.type != DiffChangeType.MODIFIED.value:
                continue
            if len(pair.olds) != 1 or len(pair.news) != 1:
                continue
            new = pair.news[0]
            ratio = similarity(old.body, new.body)
            if ratio >= cover_threshold and new.clause_no != old.clause_no:
                if best is None or ratio > best[1]:
                    best = (pair, ratio)
        if best is None:
            continue
        pair, ratio = best
        pair.type = DiffChangeType.MERGED.value
        pair.olds.append(old)
        pair.similarity = min(pair.similarity or ratio, ratio)
        pair.needs_review = True
        pair.detail["method"] = "content_cover"
        pair.detail["mergedClauseNos"] = [item.clause_no for item in pair.olds]
        matched_old.add(old.clause_id)

    # 3) 拆分：剩余新条款被已配对的旧条款正文覆盖
    for new in news:
        if new.clause_id in matched_new:
            continue
        best: tuple[_Pair, float] | None = None
        for pair in pairs:
            if pair.type not in {
                DiffChangeType.MODIFIED.value,
                DiffChangeType.MERGED.value,
            }:
                continue
            if len(pair.news) != 1:
                continue
            for old in pair.olds:
                ratio = similarity(new.body, old.body)
                if ratio >= cover_threshold and new.clause_no != old.clause_no:
                    if best is None or ratio > best[1]:
                        best = (pair, ratio)
        if best is None:
            continue
        pair, ratio = best
        pair.type = (
            DiffChangeType.MERGED.value
            if len(pair.olds) > 1
            else DiffChangeType.SPLIT.value
        )
        pair.news.append(new)
        pair.similarity = min(pair.similarity or ratio, ratio)
        pair.needs_review = True
        pair.detail["method"] = "content_cover"
        pair.detail["splitClauseNos"] = [item.clause_no for item in pair.news]
        matched_new.add(new.clause_id)

    # 4) 剩余条款按正文相似度跨编号锚定
    remaining_news = [item for item in news if item.clause_id not in matched_new]
    for old in olds:
        if old.clause_id in matched_old:
            continue
        best_new: ClauseSnapshot | None = None
        best_ratio = 0.0
        for new in remaining_news:
            if new.clause_id in matched_new:
                continue
            ratio = similarity(old.body, new.body)
            if ratio > best_ratio:
                best_ratio = ratio
                best_new = new
        if best_new is None or best_ratio < anchor_threshold:
            continue
        matched_old.add(old.clause_id)
        matched_new.add(best_new.clause_id)
        pairs.append(
            _Pair(
                type=DiffChangeType.MODIFIED.value,
                olds=[old],
                news=[best_new],
                similarity=best_ratio,
                needs_review=True,
                detail={"method": "similarity_anchor"},
            )
        )

    # 5) 剩余：废止 / 新增
    for old in olds:
        if old.clause_id in matched_old:
            continue
        pairs.append(
            _Pair(
                type=DiffChangeType.REPEALED.value,
                olds=[old],
                news=[],
                similarity=0.0,
                detail={"method": "unmatched"},
            )
        )
    for new in news:
        if new.clause_id in matched_new:
            continue
        pairs.append(
            _Pair(
                type=DiffChangeType.ADDED.value,
                olds=[],
                news=[new],
                similarity=1.0,
                detail={"method": "unmatched"},
            )
        )

    order = {DiffChangeType.ADDED: 0, DiffChangeType.REPEALED: 1}
    results = [_result_from_pair(pair) for pair in pairs]
    results.sort(
        key=lambda item: (
            item.from_clauses[0].ordinal if item.from_clauses else 10**6,
            item.to_clauses[0].ordinal if item.to_clauses else 10**6,
            order.get(DiffChangeType(item.change_type), 2),
        )
    )
    return results


def summarize(diffs: Iterable[DiffResult]) -> dict[str, int]:
    items = list(diffs)
    summary = {item.value.lower(): 0 for item in DiffChangeType}
    summary["total"] = len(items)
    summary["needsReview"] = 0
    for item in items:
        summary[item.change_type.lower()] = summary.get(item.change_type.lower(), 0) + 1
        if item.needs_review:
            summary["needsReview"] += 1
    return summary


__all__ = [
    "ANCHOR_THRESHOLD",
    "COVER_THRESHOLD",
    "UNCHANGED_THRESHOLD",
    "ClauseSnapshot",
    "DiffResult",
    "compute_diffs",
    "similarity",
    "summarize",
]
