"""检索分词：中文二元组 + 拉丁词/数字，确定性且无需外部模型。

说明：
- 中文按「单字 + 相邻二元组」切分，既能召回双字词，也能召回单字查询；
- 拉丁文与数字保留完整词元（含 `_ . -` 连接），全部转小写并做 NFKC 归一；
- 本模块不依赖任何分词模型，结果可复现。
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

_CJK_RUN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")
_LATIN_RUN = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*")


def normalize_text(text: str | None) -> str:
    if not text:
        return ""
    normalized = unicodedata.normalize("NFKC", str(text)).lower()
    return re.sub(r"\s+", " ", normalized).strip()


def tokenize(text: str | None) -> list[str]:
    normalized = normalize_text(text)
    if not normalized:
        return []
    tokens: list[str] = []
    for match in _CJK_RUN.finditer(normalized):
        run = match.group()
        tokens.extend(run)
        if len(run) > 1:
            tokens.extend(run[index : index + 2] for index in range(len(run) - 1))
    for match in _LATIN_RUN.finditer(normalized):
        tokens.append(match.group())
    return tokens


def token_set(text: str | None) -> set[str]:
    return set(tokenize(text))


def highlight_terms(query: str | None) -> list[str]:
    """前端高亮用的词元：去重后按长度降序，优先展示长词。"""
    terms = {token for token in tokenize(query) if len(token) >= 2}
    return sorted(terms, key=lambda item: (-len(item), item))


def matched_terms(query: str | None, text: str | None) -> list[str]:
    haystack = normalize_text(text)
    if not haystack:
        return []
    return [term for term in highlight_terms(query) if term in haystack]


def token_counts(tokens: Iterable[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for token in tokens:
        counts[token] = counts.get(token, 0) + 1
    return counts
