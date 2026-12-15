"""混合检索与引用校验包。

默认向量为本地确定性 hash/TF-IDF（`is_model=false`），不是 BGE 或大模型；
接入真实 embedding 服务时实现 `EmbeddingProvider` 协议替换即可。
"""

from compliance_retrieval.bm25 import BM25Index, BM25Result
from compliance_retrieval.citation import (
    CitationIssue,
    CitationResult,
    CitationValidator,
    summarize_checks,
)
from compliance_retrieval.corpus import CorpusItem, RetrievalFilters, load_corpus
from compliance_retrieval.embedding import (
    DEFAULT_DIMENSION,
    EMBEDDING_NOTE,
    EmbeddingProvider,
    HashingTfidfEmbeddingProvider,
    cosine,
)
from compliance_retrieval.relation import RelationRecall, RelationResult
from compliance_retrieval.rrf import RRFHit, reciprocal_rank_fusion
from compliance_retrieval.service import RetrievalOutcome, RetrievalService
from compliance_retrieval.tokenize import tokenize
from compliance_retrieval.vector import VectorIndex, VectorResult

__all__ = [
    "BM25Index",
    "BM25Result",
    "CitationIssue",
    "CitationResult",
    "CitationValidator",
    "CorpusItem",
    "DEFAULT_DIMENSION",
    "EMBEDDING_NOTE",
    "EmbeddingProvider",
    "HashingTfidfEmbeddingProvider",
    "RRFHit",
    "RelationRecall",
    "RelationResult",
    "RetrievalFilters",
    "RetrievalOutcome",
    "RetrievalService",
    "VectorIndex",
    "VectorResult",
    "cosine",
    "load_corpus",
    "reciprocal_rank_fusion",
    "summarize_checks",
    "tokenize",
]
