"""检索单元测试：分词、BM25、确定性向量、RRF 与关系召回。"""

from __future__ import annotations

from dataclasses import dataclass

from compliance_core.graph.memory import MemoryGraphStore
from compliance_retrieval.bm25 import BM25Index
from compliance_retrieval.embedding import (
    EMBEDDING_NOTE,
    HashingTfidfEmbeddingProvider,
    cosine,
)
from compliance_retrieval.relation import RelationRecall
from compliance_retrieval.rrf import reciprocal_rank_fusion
from compliance_retrieval.tokenize import normalize_text, tokenize
from compliance_retrieval.vector import VectorIndex


@dataclass
class _Hit:
    clause_id: str
    score: float
    rank: int


def test_tokenize_normalizes_and_splits_cjk_bigrams():
    assert normalize_text("  ＡＢＣ　投标保证金  ") == "abc 投标保证金"
    tokens = tokenize("投标保证金")
    assert "投标" in tokens and "保证" in tokens and "证金" in tokens
    assert "投" in tokens
    assert tokenize("INV-2026-001") == ["inv-2026-001"]


def test_bm25_ranks_matching_clause_first():
    documents = [
        ("c1", "第五条 投标保证金不得超过控制价的百分之二。"),
        ("c2", "第十条 合同签订期限为中标通知书发出后三十日。"),
        ("c3", "第十二条 发票金额应与合同金额一致。"),
    ]
    index = BM25Index(documents)
    results = index.search("投标保证金", top_k=3)
    assert results
    assert results[0].clause_id == "c1"
    assert results[0].score > 0
    assert results[0].rank == 1
    assert "投标" in results[0].matched_terms


def test_bm25_returns_empty_for_unknown_query():
    index = BM25Index([("c1", "投标保证金")])
    assert index.search("完全不存在的词", top_k=3) == []


def test_hashing_tfidf_is_deterministic_and_not_a_model():
    provider = HashingTfidfEmbeddingProvider()
    corpus = ["投标保证金", "合同签订期限", "发票金额与合同金额"]
    provider.fit(corpus)
    left = provider.embed("投标保证金")
    right = provider.embed("投标保证金")
    assert left == right
    assert provider.is_model is False
    assert "不是 BGE" in EMBEDDING_NOTE
    assert len(left) == provider.dimension
    assert abs(cosine(left, left) - 1.0) < 1e-9
    assert cosine(left, provider.embed("发票金额")) < 0.999


def test_vector_index_ranks_semantically_similar_clause():
    provider = HashingTfidfEmbeddingProvider()
    index = VectorIndex(
        [
            ("c1", "投标保证金不得超过控制价百分之二"),
            ("c2", "合同签订后三十日内完成备案"),
        ],
        provider,
    )
    results = index.search("保证金比例", top_k=2)
    assert results
    assert results[0].clause_id == "c1"
    assert results[0].rank == 1


def test_rrf_fuses_dedupes_and_truncates():
    results = reciprocal_rank_fusion(
        {
            "BM25": [_Hit("c1", 3.0, 1), _Hit("c2", 2.0, 2)],
            "VECTOR": [_Hit("c2", 0.9, 1), _Hit("c3", 0.8, 2)],
        },
        top_k=2,
    )
    assert [item.clause_id for item in results] == ["c2", "c1"]
    assert results[0].rank == 1
    assert results[0].score > results[1].score
    assert set(results[0].channels) == {"BM25", "VECTOR"}
    assert len(results) == 2


def test_relation_recall_expands_entity_to_clause():
    graph = MemoryGraphStore()
    tenant = "tenant-rel"
    for clause_id in ("c1", "c2"):
        graph.upsert_node(
            tenant_id=tenant,
            label="Clause",
            key=clause_id,
            properties={"clause_no": clause_id, "excerpt": "条款摘要"},
        )
    graph.upsert_node(
        tenant_id=tenant,
        label="Entity",
        key="e1",
        properties={"value": "投标保证金", "normalized_value": "投标保证金"},
    )
    graph.upsert_edge(
        tenant_id=tenant,
        rel_type="MENTIONS",
        src_label="Clause",
        src_key="c1",
        dst_label="Entity",
        dst_key="e1",
    )
    recall = RelationRecall(graph, {"c1", "c2"})
    results, diagnostics = recall.search("保证金", top_k=5, tenant_id=tenant)
    assert [item.clause_id for item in results] == ["c1"]
    assert diagnostics["entityHits"] == 1
    assert diagnostics["error"] is None
    empty, _ = recall.search("完全不相关", top_k=5, tenant_id=tenant)
    assert empty == []


def test_relation_recall_reports_graph_unavailable():
    recall = RelationRecall(None, {"c1"})
    results, diagnostics = recall.search("保证金", tenant_id="t")
    assert results == []
    assert diagnostics["error"]
