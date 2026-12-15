"""条款切分：把解析后的全文切成「章 / 节 / 条 / 项」四级树。

切分完全基于文本结构与中文序号正则，不依赖模型，结果可复现：
- 章：`第X章`
- 节：`第X节`
- 条：`第X条`（支持 `第X条之Y`）
- 项：`（一）` / `(1)`

每条条款保留 clause_no、正文、字符区间、页码与 bbox；父子关系与物化路径用于前端展开。
找不到任何层级标记时，退化为一条"全文"条款并记录 warning，不静默产出空树。
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from compliance_ingestion.parsing import ParsedDocument

_CN = "一二三四五六七八九十百千零〇两0-9"

CHAPTER_RE = re.compile(rf"^第\s*([{_CN}]+)\s*章[\s:：、]*(.*)$")
SECTION_RE = re.compile(rf"^第\s*([{_CN}]+)\s*节[\s:：、]*(.*)$")
ARTICLE_RE = re.compile(rf"^第\s*([{_CN}]+)\s*条(?:之([{_CN}]+))?[\s:：、]*(.*)$")
ITEM_RE = re.compile(rf"^[（(]\s*([{_CN}]+)\s*[）)][\s:：]*[.、]?\s*(.*)$")

LEVEL_NAMES = {0: "CHAPTER", 1: "SECTION", 2: "ARTICLE", 3: "ITEM"}


@dataclass
class ClauseNode:
    id: str
    level: int
    clause_type: str
    clause_no: str
    title: str | None
    content: str
    ordinal: int
    parent_index: int | None
    path: str
    char_start: int
    char_end: int
    page: int | None
    bbox: list[float] | None
    paragraph_index: int | None = None

    def to_row(self) -> dict:
        return {
            "id": self.id,
            "parent_id": None,  # 由调用方按 parent_index 回填
            "level": self.level,
            "clause_type": self.clause_type,
            "clause_no": self.clause_no,
            "title": self.title,
            "content": self.content,
            "path": self.path,
            "ordinal": self.ordinal,
            "page": self.page,
            "bbox": self.bbox,
            "paragraph_index": self.paragraph_index,
            "char_start": self.char_start,
            "char_end": self.char_end,
        }


@dataclass
class _Marker:
    start: int
    level: int
    clause_no: str
    title: str | None
    parent_index: int | None = None
    path: str = ""


def _iter_lines(text: str):
    """按行返回 (start, end, stripped_text)，保留原始字符偏移。"""
    offset = 0
    for raw in text.splitlines(keepends=True):
        line_end = offset + len(raw)
        yield offset, line_end, raw.strip()
        offset = line_end


def _match_marker(line: str) -> tuple[int, str, str | None] | None:
    match = CHAPTER_RE.match(line)
    if match:
        return 0, f"第{match.group(1)}章", (match.group(2).strip() or None)
    match = SECTION_RE.match(line)
    if match:
        return 1, f"第{match.group(1)}节", (match.group(2).strip() or None)
    match = ARTICLE_RE.match(line)
    if match:
        suffix = f"之{match.group(2)}" if match.group(2) else ""
        return 2, f"第{match.group(1)}条{suffix}", None
    match = ITEM_RE.match(line)
    if match:
        return 3, f"（{match.group(1)}）", None
    return None


def split_clauses(parsed: ParsedDocument, *, document_id: str = "") -> list[ClauseNode]:
    text = parsed.text
    markers: list[_Marker] = []

    for start, _end, line in _iter_lines(text):
        if not line:
            continue
        matched = _match_marker(line)
        if matched is None:
            continue
        level, clause_no, title = matched
        markers.append(_Marker(start=start, level=level, clause_no=clause_no, title=title))

    if not markers:
        clause = ClauseNode(
            id=str(uuid.uuid4()),
            level=2,
            clause_type=LEVEL_NAMES[2],
            clause_no="全文",
            title=None,
            content=text.strip(),
            ordinal=0,
            parent_index=None,
            path="0",
            char_start=0,
            char_end=len(text),
            page=parsed.locate(0, len(text))[0],
            bbox=parsed.locate(0, len(text))[1],
            paragraph_index=parsed.locate_paragraph(0, len(text)),
        )
        return [clause]

    # 父子关系：栈中保留最近的更高级别标记
    stack: list[int] = []
    for index, marker in enumerate(markers):
        while stack and markers[stack[-1]].level >= marker.level:
            stack.pop()
        marker.parent_index = stack[-1] if stack else None
        stack.append(index)

    # 物化路径：父路径 + 同级序号
    child_counts: dict[int | None, int] = {}
    for marker in markers:
        key = marker.parent_index
        seq = child_counts.get(key, 0)
        child_counts[key] = seq + 1
        parent_path = markers[key].path if key is not None else ""
        marker.path = f"{parent_path}/{seq}" if parent_path else str(seq)

    clauses: list[ClauseNode] = []
    for index, marker in enumerate(markers):
        end = markers[index + 1].start if index + 1 < len(markers) else len(text)
        content = text[marker.start:end].strip()
        page, bbox = parsed.locate(marker.start, end)
        clauses.append(
            ClauseNode(
                id=str(uuid.uuid4()),
                level=marker.level,
                clause_type=LEVEL_NAMES[marker.level],
                clause_no=marker.clause_no,
                title=marker.title,
                content=content,
                ordinal=index,
                parent_index=marker.parent_index,
                path=marker.path,
                char_start=marker.start,
                char_end=end,
                page=page,
                bbox=bbox,
                paragraph_index=parsed.locate_paragraph(marker.start, end),
            )
        )
    return clauses


def build_rows(clauses: list[ClauseNode]) -> list[dict]:
    """把 ClauseNode 转成可直接落库的行（parent_id 用真实 id 回填）。"""
    rows: list[dict] = []
    for clause in clauses:
        row = clause.to_row()
        if clause.parent_index is not None:
            row["parent_id"] = clauses[clause.parent_index].id
        rows.append(row)
    return rows
