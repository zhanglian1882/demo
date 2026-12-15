"""名称规范化、字符串相似度与 Embedding 候选接口。

融合第一阶段只使用确定性的字符串相似度（difflib），不接任何模型；
`EmbeddingProvider` 预留接口，后续接入向量服务时由调用方注入，核心融合流程不变。
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Protocol, runtime_checkable

_WHITESPACE_RE = re.compile(r"\s+")


def normalize_name(value: object) -> str:
    """名称规范化：全半角统一、大小写、空白、标点符号。

    - NFKC：全角字母/数字/标点转半角（ＡＢＣ→ABC，１２３→123）
    - casefold：大小写不敏感（英文、希腊字母等）
    - 去空白：PDF 折行、姓名中的空格不影响同一实体
    - 去标点：括号、顿号、引号、连字符等不参与比较
    """
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value))
    text = text.casefold()
    text = _WHITESPACE_RE.sub("", text)
    return "".join(
        ch for ch in text if not unicodedata.category(ch).startswith(("P", "S"))
    )


def string_similarity(left: str, right: str) -> float:
    """规范化后的字符串相似度（0~1），用于低置信人工裁决候选。"""
    a = normalize_name(left)
    b = normalize_name(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return round(difflib.SequenceMatcher(None, a, b).ratio(), 4)


@runtime_checkable
class EmbeddingProvider(Protocol):
    """向量相似度接口（本阶段不实现，仅保留调用点）。"""

    name: str

    def similarity(self, left: str, right: str) -> float: ...


class DisabledEmbeddingProvider:
    name = "disabled"

    def similarity(self, left: str, right: str) -> float:  # pragma: no cover - 防御性
        raise NotImplementedError("Embedding 候选尚未接入：本阶段只使用字符串相似度")


__all__ = [
    "DisabledEmbeddingProvider",
    "EmbeddingProvider",
    "normalize_name",
    "string_similarity",
]
