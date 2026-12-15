"""向量索引：用 EmbeddingProvider 把条款与查询编码后做余弦相似度召回。"""

from __future__ import annotations

from dataclasses import dataclass

from compliance_retrieval.embedding import EmbeddingProvider, cosine


@dataclass(frozen=True)
class VectorResult:
    clause_id: str
    score: float
    rank: int

    def to_dict(self) -> dict:
        return {
            "clauseId": self.clause_id,
            "score": round(self.score, 6),
            "rank": self.rank,
        }


class VectorIndex:
    def __init__(
        self, documents: list[tuple[str, str]], provider: EmbeddingProvider
    ) -> None:
        self.provider = provider
        provider.fit(text for _, text in documents)
        self._vectors = {
            clause_id: provider.embed(text) for clause_id, text in documents
        }

    def search(self, query: str, top_k: int = 10) -> list[VectorResult]:
        query_vector = self.provider.embed(query)
        results: list[VectorResult] = []
        for clause_id, vector in self._vectors.items():
            score = cosine(query_vector, vector)
            if score > 0:
                results.append(VectorResult(clause_id=clause_id, score=score, rank=0))
        results.sort(key=lambda item: (-item.score, item.clause_id))
        trimmed = results[: max(0, top_k)]
        return [
            VectorResult(clause_id=item.clause_id, score=item.score, rank=index + 1)
            for index, item in enumerate(trimmed)
        ]


__all__ = ["VectorIndex", "VectorResult"]
