"""纯 Python BM25（可替换为 OpenSearch，当前实现不依赖外部服务）。

打分公式：
    score(q, d) = Σ idf(t) * tf(t,d)*(k1+1) / (tf(t,d) + k1*(1-b+b*|d|/avgdl))
    idf(t) = ln(1 + (N - df(t) + 0.5) / (df(t) + 0.5))

只使用词频与文档频率，不接大模型；语料在内存中构建，规模受项目条款数限制。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from compliance_retrieval.tokenize import token_counts, tokenize


@dataclass(frozen=True)
class BM25Result:
    clause_id: str
    score: float
    rank: int
    matched_terms: list[str]

    def to_dict(self) -> dict:
        return {
            "clauseId": self.clause_id,
            "score": round(self.score, 6),
            "rank": self.rank,
            "matchedTerms": self.matched_terms,
        }


class BM25Index:
    def __init__(
        self,
        documents: list[tuple[str, str]],
        *,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        self.k1 = k1
        self.b = b
        self.documents = documents
        self._counts: dict[str, dict[str, int]] = {}
        self._lengths: dict[str, int] = {}
        df: dict[str, int] = {}
        total = 0
        for clause_id, text in documents:
            counts = token_counts(tokenize(text))
            self._counts[clause_id] = counts
            self._lengths[clause_id] = sum(counts.values())
            total += self._lengths[clause_id]
            for token in counts:
                df[token] = df.get(token, 0) + 1
        self._df = df
        self._n = len(documents)
        self._avgdl = (total / self._n) if self._n else 0.0
        self._idf = {
            token: math.log(1 + (self._n - freq + 0.5) / (freq + 0.5))
            for token, freq in df.items()
        }

    def search(self, query: str, top_k: int = 10) -> list[BM25Result]:
        query_tokens = set(tokenize(query))
        if not query_tokens or not self._n:
            return []
        results: list[BM25Result] = []
        for clause_id, counts in self._counts.items():
            length = self._lengths[clause_id]
            score = 0.0
            matched: list[str] = []
            for token in query_tokens:
                tf = counts.get(token)
                if not tf:
                    continue
                matched.append(token)
                idf = self._idf.get(token, 0.0)
                denominator = tf + self.k1 * (
                    1 - self.b + self.b * (length / self._avgdl if self._avgdl else 0)
                )
                score += idf * (tf * (self.k1 + 1)) / denominator
            if score > 0:
                results.append(
                    BM25Result(
                        clause_id=clause_id,
                        score=score,
                        rank=0,
                        matched_terms=sorted(matched),
                    )
                )
        results.sort(key=lambda item: (-item.score, item.clause_id))
        trimmed = results[: max(0, top_k)]
        return [
            BM25Result(
                clause_id=item.clause_id,
                score=item.score,
                rank=index + 1,
                matched_terms=item.matched_terms,
            )
            for index, item in enumerate(trimmed)
        ]


__all__ = ["BM25Index", "BM25Result"]
