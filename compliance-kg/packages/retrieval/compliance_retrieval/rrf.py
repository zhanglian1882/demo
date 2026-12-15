"""RRF（Reciprocal Rank Fusion）：多路结果去重、融合与截断。

    score(d) = Σ_channel weight(channel) / (k + rank(d, channel))

同一条款在多路命中时只保留一条，记录各通道排名与原始分数；
最终按融合分降序、条款 ID 升序稳定排序并截断 top_k。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

DEFAULT_RRF_K = 60


@dataclass(frozen=True)
class RRFHit:
    clause_id: str
    score: float
    rank: int
    channels: dict[str, dict[str, Any]] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "clauseId": self.clause_id,
            "rrfScore": round(self.score, 8),
            "rank": self.rank,
            "channels": self.channels,
        }


def reciprocal_rank_fusion(
    channel_results: dict[str, list[Any]],
    *,
    k: int = DEFAULT_RRF_K,
    top_k: int = 10,
    weights: dict[str, float] | None = None,
) -> list[RRFHit]:
    weights = weights or {}
    scores: dict[str, float] = {}
    details: dict[str, dict[str, dict[str, Any]]] = {}
    for channel, results in channel_results.items():
        weight = float(weights.get(channel, 1.0))
        for item in results:
            clause_id = str(getattr(item, "clause_id"))
            rank = int(getattr(item, "rank"))
            score = float(getattr(item, "score", 0.0))
            scores[clause_id] = scores.get(clause_id, 0.0) + weight / (k + rank)
            details.setdefault(clause_id, {})[channel] = {
                "rank": rank,
                "score": round(score, 6),
            }
    ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    trimmed = ordered[: max(0, top_k)]
    return [
        RRFHit(
            clause_id=clause_id,
            score=score,
            rank=index + 1,
            channels=details.get(clause_id, {}),
        )
        for index, (clause_id, score) in enumerate(trimmed)
    ]


__all__ = ["DEFAULT_RRF_K", "RRFHit", "reciprocal_rank_fusion"]
