"""质量闸门与融合：本体契约、三类校验、实体归并与人工裁决。

纯逻辑模块（ontology / validation / fusion / batch）不依赖数据库；
store 负责把结果写入 PostgreSQL 并投影到图谱。
"""

from compliance_quality.batch import BatchEvaluation, evaluate_batch
from compliance_quality.fusion import FusionEntity, FusionOutcome, FusionTriple, fuse
from compliance_quality.normalize import (
    DisabledEmbeddingProvider,
    EmbeddingProvider,
    normalize_name,
    string_similarity,
)
from compliance_quality.ontology import (
    EntityTypeDefinition,
    OntologyDefinition,
    OntologyError,
    PropertyDefinition,
    RelationTypeDefinition,
    check_compatibility,
    load_ontology_file,
    load_pack_ontology,
    parse_ontology,
)
from compliance_quality.validation import (
    CandidateEntity,
    CandidateTriple,
    ValidationIssue,
    ValidationResult,
    build_clause_index,
    parse_candidates,
    validate_candidates,
)

__all__ = [
    "BatchEvaluation",
    "CandidateEntity",
    "CandidateTriple",
    "DisabledEmbeddingProvider",
    "EmbeddingProvider",
    "EntityTypeDefinition",
    "FusionEntity",
    "FusionOutcome",
    "FusionTriple",
    "OntologyDefinition",
    "OntologyError",
    "PropertyDefinition",
    "RelationTypeDefinition",
    "ValidationIssue",
    "ValidationResult",
    "build_clause_index",
    "check_compatibility",
    "evaluate_batch",
    "fuse",
    "load_ontology_file",
    "load_pack_ontology",
    "normalize_name",
    "parse_candidates",
    "parse_ontology",
    "string_similarity",
    "validate_candidates",
]
