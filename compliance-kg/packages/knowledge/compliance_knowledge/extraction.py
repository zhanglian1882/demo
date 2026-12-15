"""确定性规则抽取（不调用任何模型）。

抽取目标（设计文档 Task 2/3 的最小确定性部分）：
- REGULATION：法规名称《……》
- CLAUSE_REF：条款编号「第X条」
- SUBJECT：机构主体（公司/集团/委员会/…）
- AMOUNT：金额与比例（万元/亿元/元/%）
- DATE：日期（YYYY年M月D日 / YYYY-MM-DD）
- OBLIGATION / PROHIBITION：义务与禁止表述所在句子

产出两级结果：
- CandidateTriple：单条规则的一次命中，带 offset、页码、bbox 与原文引文；
- FusedTriple：同一 (subject, predicate, object) 归并后的结果，证据合并、置信度取最大。

模型抽取接口预留：`Extractor` 协议 + `NullModelExtractor`，后续接入本地模型时实现该协议即可，
核心流水线不需要改动。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from compliance_ingestion.parsing import ParsedDocument

RULE_EXTRACTOR = "rule:v1"
MODEL_EXTRACTOR = "model:disabled"

REGULATION_RE = re.compile(r"《([^》]{2,60})》")
CLAUSE_REF_RE = re.compile(r"第[一二三四五六七八九十百千零〇两0-9]{1,6}条(?:之[一二三四五六七八九十0-9]{1,3})?")
AMOUNT_RE = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(亿元|万元|元|%|％)")
DATE_CN_RE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
DATE_ISO_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
SUBJECT_RE = re.compile(
    r"[\u4e00-\u9fa5]{2,20}(?:有限责任公司|股份有限公司|有限公司|集团公司|集团|公司|"
    r"管理委员会|委员会|人民政府|管理局|管理办公室|研究院|设计院|事务所|银行|中心)"
)
OBLIGATION_RE = re.compile(r"[^。；\n]{0,40}(?:应当|必须|须)[^。；\n]{0,80}")
PROHIBITION_RE = re.compile(r"[^。；\n]{0,40}(?:不得|禁止|严禁)[^。；\n]{0,80}")

# 中文机构名前常见的动词/介词，规则抽取时先剥掉，避免把"为规范XX公司"整段当成主体
_SUBJECT_PREFIXES = (
    "为规范",
    "规范",
    "根据",
    "依据",
    "按照",
    "由",
    "经",
    "对",
    "向",
    "在",
    "和",
    "与",
    "及",
)

# 指代自身/文件的词不是机构主体（例如"本办法适用于本公司"），命中后直接丢弃
_SUBJECT_SKIP_PREFIXES = ("本办法", "本规定", "本条例", "本公司", "本单位", "本部门")

ENTITY_TYPES = (
    "REGULATION",
    "CLAUSE_REF",
    "SUBJECT",
    "AMOUNT",
    "DATE",
    "OBLIGATION",
    "PROHIBITION",
)


@dataclass(frozen=True)
class ClauseView:
    """抽取输入：条款正文 + 在文档全文中的绝对偏移。"""

    id: str
    clause_no: str
    content: str
    abs_offset: int
    page: int | None
    bbox: list[float] | None


@dataclass
class EntityHit:
    clause_id: str
    entity_type: str
    value: str
    normalized_value: str
    start_offset: int
    end_offset: int
    page: int | None
    bbox: list[float] | None
    extractor: str = RULE_EXTRACTOR
    confidence: float = 1.0


@dataclass
class CandidateTriple:
    clause_id: str
    subject_type: str
    subject_value: str
    predicate: str
    object_type: str
    object_value: str
    confidence: float
    evidence: list[dict] = field(default_factory=list)
    extractor: str = RULE_EXTRACTOR


@dataclass
class FusedTriple:
    clause_id: str
    subject_type: str
    subject_value: str
    predicate: str
    object_type: str
    object_value: str
    confidence: float
    evidence: list[dict] = field(default_factory=list)
    extractor: str = RULE_EXTRACTOR
    merged_count: int = 1


@runtime_checkable
class Extractor(Protocol):
    """抽取器协议；模型抽取器按同一签名实现即可接入流水线。"""

    name: str

    def extract(
        self, clause: ClauseView, parsed: ParsedDocument
    ) -> tuple[list[EntityHit], list[CandidateTriple]]: ...


def _normalize_amount(number: str, unit: str) -> str:
    return f"{number.replace(',', '')}{'%' if unit == '％' else unit}"


def _strip_whitespace(text: str) -> str:
    """PDF 换行会把《……》或机构名切断，展示值需要去掉空白。"""
    return re.sub(r"\s+", "", text)


def _trim_subject(value: str) -> str:
    trimmed = value
    changed = True
    while changed:
        changed = False
        for prefix in _SUBJECT_PREFIXES:
            if trimmed.startswith(prefix) and len(trimmed) - len(prefix) >= 4:
                trimmed = trimmed[len(prefix):]
                changed = True
    return trimmed


def _normalize_date(year: str, month: str, day: str) -> str:
    return f"{int(year):04d}-{int(month):02d}-{int(day):02d}"


class RuleExtractor:
    """正则/规则抽取器：结果确定、可复现，作为模型抽取的基线与兜底。"""

    name = RULE_EXTRACTOR

    def extract(
        self, clause: ClauseView, parsed: ParsedDocument
    ) -> tuple[list[EntityHit], list[CandidateTriple]]:
        content = clause.content
        hits: list[EntityHit] = []
        triples: list[CandidateTriple] = []

        def _hit(entity_type: str, value: str, normalized: str, start: int, end: int) -> EntityHit:
            abs_start = clause.abs_offset + start
            abs_end = clause.abs_offset + end
            page, bbox = parsed.locate(abs_start, abs_end)
            return EntityHit(
                clause_id=clause.id,
                entity_type=entity_type,
                value=value,
                normalized_value=normalized,
                start_offset=start,
                end_offset=end,
                page=page if page is not None else clause.page,
                bbox=bbox,
            )

        def _evidence(start: int, end: int) -> dict:
            page, bbox = parsed.locate(clause.abs_offset + start, clause.abs_offset + end)
            return {
                "clauseId": clause.id,
                "clauseNo": clause.clause_no,
                "page": page if page is not None else clause.page,
                "bbox": bbox,
                "quote": content[start:end][:200],
            }

        for match in REGULATION_RE.finditer(content):
            # 展示值去掉 PDF 折行带来的空白；offset/bbox 仍指向原文区间
            name = _strip_whitespace(match.group(1))
            if len(name) < 2:
                continue
            hits.append(_hit("REGULATION", name, name, match.start(), match.end()))
            triples.append(
                CandidateTriple(
                    clause_id=clause.id,
                    subject_type="CLAUSE",
                    subject_value=clause.clause_no,
                    predicate="CITES_REGULATION",
                    object_type="REGULATION",
                    object_value=name,
                    confidence=0.98,
                    evidence=[_evidence(match.start(), match.end())],
                )
            )

        for match in CLAUSE_REF_RE.finditer(content):
            ref = match.group(0)
            hits.append(_hit("CLAUSE_REF", ref, ref, match.start(), match.end()))
            triples.append(
                CandidateTriple(
                    clause_id=clause.id,
                    subject_type="CLAUSE",
                    subject_value=clause.clause_no,
                    predicate="REFERENCES_CLAUSE",
                    object_type="CLAUSE_REF",
                    object_value=ref,
                    confidence=0.95,
                    evidence=[_evidence(match.start(), match.end())],
                )
            )

        for match in AMOUNT_RE.finditer(content):
            number, unit = match.group(1), match.group(2)
            normalized = _normalize_amount(number, unit)
            hits.append(_hit("AMOUNT", match.group(0), normalized, match.start(), match.end()))
            triples.append(
                CandidateTriple(
                    clause_id=clause.id,
                    subject_type="CLAUSE",
                    subject_value=clause.clause_no,
                    predicate="SPECIFIES_AMOUNT",
                    object_type="AMOUNT",
                    object_value=normalized,
                    confidence=0.9,
                    evidence=[_evidence(match.start(), match.end())],
                )
            )

        for match in DATE_CN_RE.finditer(content):
            normalized = _normalize_date(match.group(1), match.group(2), match.group(3))
            hits.append(_hit("DATE", match.group(0), normalized, match.start(), match.end()))
            triples.append(
                CandidateTriple(
                    clause_id=clause.id,
                    subject_type="CLAUSE",
                    subject_value=clause.clause_no,
                    predicate="SPECIFIES_DATE",
                    object_type="DATE",
                    object_value=normalized,
                    confidence=0.95,
                    evidence=[_evidence(match.start(), match.end())],
                )
            )

        for match in DATE_ISO_RE.finditer(content):
            normalized = _normalize_date(match.group(1), match.group(2), match.group(3))
            hits.append(_hit("DATE", match.group(0), normalized, match.start(), match.end()))
            triples.append(
                CandidateTriple(
                    clause_id=clause.id,
                    subject_type="CLAUSE",
                    subject_value=clause.clause_no,
                    predicate="SPECIFIES_DATE",
                    object_type="DATE",
                    object_value=normalized,
                    confidence=0.95,
                    evidence=[_evidence(match.start(), match.end())],
                )
            )

        for match in SUBJECT_RE.finditer(content):
            raw_subject = match.group(0)
            if raw_subject.startswith(_SUBJECT_SKIP_PREFIXES):
                continue
            subject = _trim_subject(raw_subject)
            shift = len(raw_subject) - len(subject)
            hits.append(
                _hit(
                    "SUBJECT",
                    subject,
                    subject,
                    match.start() + shift,
                    match.end(),
                )
            )
            triples.append(
                CandidateTriple(
                    clause_id=clause.id,
                    subject_type="CLAUSE",
                    subject_value=clause.clause_no,
                    predicate="MENTIONS_SUBJECT",
                    object_type="SUBJECT",
                    object_value=subject,
                    confidence=0.85,
                    evidence=[_evidence(match.start(), match.end())],
                )
            )

        for match in OBLIGATION_RE.finditer(content):
            snippet = match.group(0).strip()
            hits.append(
                _hit("OBLIGATION", snippet, snippet, match.start(), match.start() + len(snippet))
            )
            triples.append(
                CandidateTriple(
                    clause_id=clause.id,
                    subject_type="CLAUSE",
                    subject_value=clause.clause_no,
                    predicate="HAS_OBLIGATION",
                    object_type="OBLIGATION",
                    object_value=snippet,
                    confidence=0.8,
                    evidence=[_evidence(match.start(), match.start() + len(snippet))],
                )
            )

        for match in PROHIBITION_RE.finditer(content):
            snippet = match.group(0).strip()
            hits.append(
                _hit("PROHIBITION", snippet, snippet, match.start(), match.start() + len(snippet))
            )
            triples.append(
                CandidateTriple(
                    clause_id=clause.id,
                    subject_type="CLAUSE",
                    subject_value=clause.clause_no,
                    predicate="PROHIBITS",
                    object_type="PROHIBITION",
                    object_value=snippet,
                    confidence=0.8,
                    evidence=[_evidence(match.start(), match.start() + len(snippet))],
                )
            )

        return hits, triples


class NullModelExtractor:
    """模型抽取占位实现：本阶段不接入任何模型，调用即明确失败。"""

    name = MODEL_EXTRACTOR

    def extract(
        self, clause: ClauseView, parsed: ParsedDocument
    ) -> tuple[list[EntityHit], list[CandidateTriple]]:
        raise NotImplementedError(
            "模型抽取尚未接入：本阶段只允许规则抽取，禁止调用公网大模型"
        )


def fuse(candidates: list[CandidateTriple]) -> list[FusedTriple]:
    """按 (subject_type, subject_value, predicate, object_type, object_value) 归并。"""
    merged: dict[tuple[str, str, str, str, str], FusedTriple] = {}
    for item in candidates:
        key = (
            item.subject_type,
            item.subject_value,
            item.predicate,
            item.object_type,
            item.object_value,
        )
        existing = merged.get(key)
        if existing is None:
            merged[key] = FusedTriple(
                clause_id=item.clause_id,
                subject_type=item.subject_type,
                subject_value=item.subject_value,
                predicate=item.predicate,
                object_type=item.object_type,
                object_value=item.object_value,
                confidence=item.confidence,
                evidence=list(item.evidence),
                extractor=item.extractor,
                merged_count=1,
            )
            continue
        existing.confidence = max(existing.confidence, item.confidence)
        existing.merged_count += 1
        for evidence in item.evidence:
            if evidence not in existing.evidence:
                existing.evidence.append(evidence)
    return list(merged.values())


def build_clause_view(clause: object, text: str) -> ClauseView:
    """由 ORM Clause + 文档全文构造抽取视图（修正 strip 导致的偏移）。"""
    raw = text[clause.char_start:clause.char_end]  # type: ignore[attr-defined]
    lead = len(raw) - len(raw.lstrip())
    return ClauseView(
        id=clause.id,  # type: ignore[attr-defined]
        clause_no=clause.clause_no,  # type: ignore[attr-defined]
        content=clause.content,  # type: ignore[attr-defined]
        abs_offset=clause.char_start + lead,  # type: ignore[attr-defined]
        page=clause.page,  # type: ignore[attr-defined]
        bbox=clause.bbox,  # type: ignore[attr-defined]
    )
