"""检索服务：三路召回 + RRF 融合 + 过滤 + 审计落库。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from compliance_core.graph import GraphStore
from compliance_core.repositories import RetrievalRunRepository
from compliance_retrieval.bm25 import BM25Index
from compliance_retrieval.corpus import CorpusItem, RetrievalFilters, load_corpus
from compliance_retrieval.embedding import (
    EMBEDDING_NOTE,
    HashingTfidfEmbeddingProvider,
)
from compliance_retrieval.relation import RelationRecall
from compliance_retrieval.rrf import RRFHit, reciprocal_rank_fusion
from compliance_retrieval.tokenize import matched_terms, tokenize
from compliance_retrieval.vector import VectorIndex

CHANNEL_BM25 = "BM25"
CHANNEL_VECTOR = "VECTOR"
CHANNEL_RELATION = "RELATION"
VALID_MODES = {"bm25", "vector", "relation", "hybrid"}


@dataclass
class RetrievalOutcome:
    run_id: str
    query: str
    mode: str
    hits: list[dict[str, Any]]
    diagnostics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "runId": self.run_id,
            "query": self.query,
            "mode": self.mode,
            "hits": self.hits,
            "diagnostics": self.diagnostics,
        }


def _snippet(content: str, limit: int = 240) -> str:
    text = (content or "").strip().replace("\n", " ")
    return text[:limit]


class RetrievalService:
    def __init__(self, session: Session, graph: GraphStore | None, tenant_id: str) -> None:
        self.session = session
        self.graph = graph
        self.tenant_id = tenant_id

    def search(
        self,
        *,
        project_id: str,
        query: str,
        mode: str = "hybrid",
        top_k: int = 10,
        filters: RetrievalFilters | None = None,
        actor_id: str | None = None,
        persist: bool = True,
    ) -> RetrievalOutcome:
        mode = (mode or "hybrid").lower()
        if mode not in VALID_MODES:
            raise ValueError(f"不支持的检索模式: {mode}")
        filters = filters or RetrievalFilters()
        top_k = max(1, min(int(top_k or 10), 50))
        query = (query or "").strip()

        corpus = load_corpus(
            self.session, tenant_id=self.tenant_id, project_id=project_id, filters=filters
        )
        item_by_id = {item.clause_id: item for item in corpus}
        diagnostics: dict[str, Any] = {
            "mode": mode,
            "corpusSize": len(corpus),
            "queryTokens": tokenize(query),
            "filters": filters.to_dict(),
            "embedding": {
                "provider": HashingTfidfEmbeddingProvider.name,
                "isModel": False,
                "note": EMBEDDING_NOTE,
            },
            "channels": {},
            "warnings": [],
        }

        channel_results: dict[str, list[Any]] = {}
        relation_diagnostics: dict[str, Any] = {}
        if corpus and query:
            documents = [(item.clause_id, item.search_text) for item in corpus]
            if mode in {"bm25", "hybrid"}:
                channel_results[CHANNEL_BM25] = BM25Index(documents).search(
                    query, top_k=top_k * 3
                )
            if mode in {"vector", "hybrid"}:
                provider = HashingTfidfEmbeddingProvider()
                channel_results[CHANNEL_VECTOR] = VectorIndex(documents, provider).search(
                    query, top_k=top_k * 3
                )
            if mode in {"relation", "hybrid"}:
                recall = RelationRecall(self.graph, set(item_by_id))
                relation_hits, relation_diagnostics = recall.search(
                    query, top_k=top_k * 3, tenant_id=self.tenant_id
                )
                channel_results[CHANNEL_RELATION] = relation_hits
                if relation_diagnostics.get("error"):
                    diagnostics["warnings"].append(
                        f"关系召回降级：{relation_diagnostics['error']}"
                    )
        else:
            diagnostics["warnings"].append(
                "没有可检索的条款（项目下无条款或查询词为空）"
            )

        diagnostics["channels"] = {
            channel: len(results) for channel, results in channel_results.items()
        }
        if relation_diagnostics:
            diagnostics["relation"] = relation_diagnostics

        hits: list[dict[str, Any]] = []
        if mode == "hybrid":
            fused = reciprocal_rank_fusion(
                channel_results, top_k=top_k, weights={CHANNEL_BM25: 1.0, CHANNEL_VECTOR: 0.9, CHANNEL_RELATION: 0.8}
            )
            for hit in fused:
                hits.append(self._hit_payload(hit, item_by_id.get(hit.clause_id), query, hybrid=True))
        else:
            channel = {
                "bm25": CHANNEL_BM25,
                "vector": CHANNEL_VECTOR,
                "relation": CHANNEL_RELATION,
            }[mode]
            for item in channel_results.get(channel, [])[:top_k]:
                hit = RRFHit(
                    clause_id=item.clause_id,
                    score=float(item.score),
                    rank=int(item.rank),
                    channels={channel: {"rank": item.rank, "score": round(float(item.score), 6)}},
                )
                hits.append(
                    self._hit_payload(hit, item_by_id.get(item.clause_id), query, hybrid=False)
                )

        hits = [hit for hit in hits if hit is not None]
        for index, hit in enumerate(hits, start=1):
            hit["rank"] = index

        run_id = ""
        if persist:
            repo = RetrievalRunRepository(self.session, self.tenant_id)
            run = repo.create(
                project_id=project_id,
                query=query,
                mode=mode,
                filters=filters.to_dict(),
                top_k=top_k,
                result_count=len(hits),
                embedding_provider=HashingTfidfEmbeddingProvider.name,
                is_model=False,
                elapsed_ms=0,
                diagnostics=diagnostics,
                created_by=actor_id,
            )
            run_id = run.id
            if hits:
                repo.add_hits(
                    run_id,
                    [
                        {
                            "clause_id": hit["clauseId"],
                            "document_id": hit["documentId"],
                            "version_id": hit["versionId"],
                            "clause_no": hit["clauseNo"],
                            "page": hit["page"],
                            "bbox": hit["bbox"],
                            "paragraph_index": hit["paragraphIndex"],
                            "snippet": hit["snippet"],
                            "channels": hit["channels"],
                            "channel_ranks": hit["channelRanks"],
                            "scores": hit["scores"],
                            "rrf_score": float(hit.get("rrfScore") or hit.get("score") or 0.0),
                            "rank": hit["rank"],
                            "metadata_json": {
                                "documentTitle": hit["documentTitle"],
                                "versionNo": hit["versionNo"],
                                "validityStatus": hit["validityStatus"],
                            },
                        }
                        for hit in hits
                    ],
                )
        diagnostics["runId"] = run_id
        return RetrievalOutcome(
            run_id=run_id, query=query, mode=mode, hits=hits, diagnostics=diagnostics
        )

    def _hit_payload(
        self,
        hit: RRFHit,
        item: CorpusItem | None,
        query: str,
        *,
        hybrid: bool,
    ) -> dict[str, Any] | None:
        if item is None:
            return None
        channels = list(hit.channels)
        return {
            "clauseId": item.clause_id,
            "documentId": item.document_id,
            "documentTitle": item.document_title,
            "versionId": item.version_id,
            "versionNo": item.version_no,
            "clauseNo": item.clause_no,
            "clauseType": item.clause_type,
            "title": item.title,
            "snippet": _snippet(item.content),
            "content": item.content,
            "page": item.page,
            "bbox": item.bbox,
            "paragraphIndex": item.paragraph_index,
            "validityStatus": item.validity_status,
            "channels": channels,
            "channelRanks": {channel: value["rank"] for channel, value in hit.channels.items()},
            "scores": {channel: value["score"] for channel, value in hit.channels.items()},
            "score": round(hit.score, 6),
            "rrfScore": round(hit.score, 8) if hybrid else None,
            "rank": hit.rank,
            "matchedTerms": matched_terms(query, item.search_text),
        }


__all__ = ["CHANNEL_BM25", "CHANNEL_RELATION", "CHANNEL_VECTOR", "RetrievalOutcome", "RetrievalService"]
