"""关系召回：从图谱按 Clause / Entity 关系扩展召回条款。

路径：
1. 实体节点命中查询词 → 沿 MENTIONS 边找到提及该实体的 Clause；
2. 条款节点自身命中查询词（编号/摘要）→ 作为直接命中；
3. 沿 CONTAINS 边扩展到父子条款（较低权重）。

图谱不可用时返回空结果并在 diagnostics 标记，不中断混合检索。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from compliance_core.graph import GraphStore
from compliance_retrieval.tokenize import normalize_text, tokenize

ENTITY_LABEL = "Entity"
CLAUSE_LABEL = "Clause"


@dataclass(frozen=True)
class RelationResult:
    clause_id: str
    score: float
    rank: int
    matched_entities: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "clauseId": self.clause_id,
            "score": round(self.score, 6),
            "rank": self.rank,
            "matchedEntities": self.matched_entities,
        }


def _overlap(query_tokens: set[str], text: str) -> int:
    return len(query_tokens & set(tokenize(text)))


class RelationRecall:
    def __init__(
        self,
        graph: GraphStore | None,
        clause_ids: set[str],
        *,
        node_limit: int = 5000,
    ) -> None:
        self.graph = graph
        self.clause_ids = clause_ids
        self.node_limit = node_limit

    def search(
        self, query: str, top_k: int = 10, *, tenant_id: str
    ) -> tuple[list[RelationResult], dict]:
        diagnostics: dict = {
            "backend": self.graph.name if self.graph is not None else "none",
            "entityNodesScanned": 0,
            "clauseNodesScanned": 0,
            "directClauseHits": 0,
            "entityHits": 0,
            "expandedClauses": 0,
            "error": None,
        }
        if self.graph is None:
            diagnostics["error"] = "未配置图存储，关系召回返回空"
            return [], diagnostics

        query_tokens = set(tokenize(query))
        if not query_tokens:
            return [], diagnostics

        scores: dict[str, float] = {}
        matched_entities: dict[str, set[str]] = {}

        try:
            entity_nodes = self.graph.list_nodes(
                tenant_id=tenant_id, label=ENTITY_LABEL, limit=self.node_limit
            )
            clause_nodes = self.graph.list_nodes(
                tenant_id=tenant_id, label=CLAUSE_LABEL, limit=self.node_limit
            )
        except Exception as exc:  # 图库故障不应中断其他两路检索
            diagnostics["error"] = f"{type(exc).__name__}: {exc}"
            return [], diagnostics

        diagnostics["entityNodesScanned"] = len(entity_nodes)
        diagnostics["clauseNodesScanned"] = len(clause_nodes)

        entity_scores: dict[tuple[str, str], float] = {}
        for node in entity_nodes:
            value = str(
                node.properties.get("value")
                or node.properties.get("normalized_value")
                or ""
            )
            hits = _overlap(query_tokens, value)
            if hits <= 0:
                continue
            entity_scores[(node.label, node.key)] = float(hits)
            diagnostics["entityHits"] += 1

        for node in clause_nodes:
            text = " ".join(
                str(node.properties.get(name) or "")
                for name in ("clause_no", "excerpt", "title")
            )
            hits = _overlap(query_tokens, text)
            if hits <= 0:
                continue
            if node.key in self.clause_ids:
                scores[node.key] = max(scores.get(node.key, 0.0), float(hits) * 1.2)
                diagnostics["directClauseHits"] += 1

        for (label, key), score in entity_scores.items():
            try:
                edges = self.graph.neighbors(tenant_id=tenant_id, label=label, key=key)
            except Exception:
                continue
            for edge in edges:
                if edge.rel_type != "MENTIONS":
                    continue
                if edge.src_label == CLAUSE_LABEL and edge.src_key in self.clause_ids:
                    clause_id = edge.src_key
                elif edge.dst_label == CLAUSE_LABEL and edge.dst_key in self.clause_ids:
                    clause_id = edge.dst_key
                else:
                    continue
                scores[clause_id] = scores.get(clause_id, 0.0) + score * 0.8
                value = normalize_text(str(edge.properties.get("value") or ""))
                matched_entities.setdefault(clause_id, set()).add(value or key)
                diagnostics["expandedClauses"] += 1

        direct_clause_ids = [clause_id for clause_id in scores if scores[clause_id] > 0]
        for clause_id in list(direct_clause_ids):
            try:
                edges = self.graph.neighbors(
                    tenant_id=tenant_id, label=CLAUSE_LABEL, key=clause_id
                )
            except Exception:
                continue
            for edge in edges:
                if edge.rel_type != "CONTAINS":
                    continue
                neighbors = [
                    (edge.src_label, edge.src_key),
                    (edge.dst_label, edge.dst_key),
                ]
                for label, key in neighbors:
                    if label != CLAUSE_LABEL or key == clause_id:
                        continue
                    if key not in self.clause_ids:
                        continue
                    scores[key] = scores.get(key, 0.0) + scores[clause_id] * 0.3
                    diagnostics["expandedClauses"] += 1

        ranked = sorted(
            ((clause_id, score) for clause_id, score in scores.items() if score > 0),
            key=lambda item: (-item[1], item[0]),
        )[: max(0, top_k)]
        if not ranked:
            return [], diagnostics
        maximum = ranked[0][1] or 1.0
        results = [
            RelationResult(
                clause_id=clause_id,
                score=score / maximum,
                rank=index + 1,
                matched_entities=sorted(matched_entities.get(clause_id, set())),
            )
            for index, (clause_id, score) in enumerate(ranked)
        ]
        return results, diagnostics


__all__ = ["RelationRecall", "RelationResult"]
