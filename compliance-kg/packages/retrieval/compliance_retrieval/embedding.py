"""向量检索：EmbeddingProvider 接口 + 本地确定性 hash/TF-IDF 实现。

明确边界：
- 默认 provider 是 `local-hashing-tfidf-v1`，`is_model=false`；
- 它**不是 BGE、不是 sentence-transformers、不是任何神经网络模型**，
  只是把词元哈希到固定维度并乘以语料 IDF 的确定性向量；
- 接入真实向量模型时，实现同一个 EmbeddingProvider 协议即可替换。
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterable
from typing import Protocol, runtime_checkable

from compliance_retrieval.tokenize import token_counts, tokenize

DEFAULT_DIMENSION = 256
EMBEDDING_NOTE = "本地确定性 hash/TF-IDF 向量，不是 BGE 或任何神经网络模型"


@runtime_checkable
class EmbeddingProvider(Protocol):
    name: str
    is_model: bool
    dimension: int
    note: str

    def fit(self, texts: Iterable[str]) -> None: ...

    def embed(self, text: str) -> list[float]: ...


def _hash(token: str, dimension: int) -> tuple[int, float]:
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
    value = int.from_bytes(digest, "big")
    index = value % dimension
    sign = 1.0 if (value >> 63) & 1 else -1.0
    return index, sign


def cosine(left: list[float], right: list[float]) -> float:
    if not left or not right:
        return 0.0
    return float(sum(a * b for a, b in zip(left, right)))


class HashingTfidfEmbeddingProvider:
    name = "local-hashing-tfidf-v1"
    is_model = False
    note = EMBEDDING_NOTE

    def __init__(self, dimension: int = DEFAULT_DIMENSION) -> None:
        self.dimension = dimension
        self._idf: dict[str, float] = {}
        self._fitted = False

    def fit(self, texts: Iterable[str]) -> None:
        document_count = 0
        df: dict[str, int] = {}
        for text in texts:
            document_count += 1
            for token in set(tokenize(text)):
                df[token] = df.get(token, 0) + 1
        self._idf = {
            token: math.log((1 + document_count) / (1 + freq)) + 1.0
            for token, freq in df.items()
        }
        self._fitted = True

    def embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dimension
        counts = token_counts(tokenize(text))
        if not counts:
            return vector
        for token, freq in counts.items():
            index, sign = _hash(token, self.dimension)
            weight = (1.0 + math.log(freq)) * self._idf.get(token, 1.0)
            vector[index] += sign * weight
        norm = math.sqrt(sum(value * value for value in vector))
        if norm <= 0:
            return vector
        return [value / norm for value in vector]


__all__ = [
    "DEFAULT_DIMENSION",
    "EMBEDDING_NOTE",
    "EmbeddingProvider",
    "HashingTfidfEmbeddingProvider",
    "cosine",
]
