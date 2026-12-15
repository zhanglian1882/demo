"""批次编排：候选集 → 质量闸门 → 融合。

流水线的质量闸门与 API 的构建批次共用这一入口，保证两边行为一致：
- 校验有 ERROR：整批 BLOCKED，返回报告，不执行融合；
- 校验通过：执行融合，返回规范化实体/三元组与裁决候选。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from compliance_quality.fusion import FusionOutcome, fuse
from compliance_quality.normalize import EmbeddingProvider
from compliance_quality.ontology import OntologyDefinition
from compliance_quality.validation import (
    CandidateEntity,
    CandidateTriple,
    ValidationResult,
    build_clause_index,
    parse_candidates,
    validate_candidates,
)


@dataclass
class BatchEvaluation:
    status: str
    payload: dict[str, Any]
    ontology: OntologyDefinition
    entities: list[CandidateEntity]
    triples: list[CandidateTriple]
    validation: ValidationResult
    fusion: FusionOutcome | None

    @property
    def blocked(self) -> bool:
        return self.status == "BLOCKED"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "validation": self.validation.to_dict(),
            "fusion": self.fusion.stats if self.fusion else None,
            "entityCandidates": [
                {
                    "index": entity.index,
                    "id": entity.candidate_id,
                    "entityType": entity.entity_type,
                    "entityKey": entity.entity_key,
                    "label": entity.label,
                }
                for entity in self.entities
            ],
            "tripleCandidates": [
                {
                    "index": triple.index,
                    "id": triple.candidate_id,
                    "subjectType": triple.subject_type,
                    "subjectKey": triple.subject_key,
                    "predicate": triple.predicate,
                    "objectType": triple.object_type,
                    "objectKey": triple.object_key,
                }
                for triple in self.triples
            ],
        }


def evaluate_batch(
    payload: dict[str, Any],
    ontology: OntologyDefinition,
    *,
    extra_clauses: list[dict[str, Any]] | None = None,
    embedding_provider: EmbeddingProvider | None = None,
) -> BatchEvaluation:
    entities, triples = parse_candidates(payload, ontology)
    clause_index = build_clause_index(payload, extra_clauses)
    validation = validate_candidates(
        payload=payload,
        entities=entities,
        triples=triples,
        ontology=ontology,
        clause_index=clause_index,
    )
    if validation.blocked:
        return BatchEvaluation(
            status="BLOCKED",
            payload=payload,
            ontology=ontology,
            entities=entities,
            triples=triples,
            validation=validation,
            fusion=None,
        )
    fusion = fuse(entities, triples, ontology, embedding_provider=embedding_provider)
    return BatchEvaluation(
        status="PASSED",
        payload=payload,
        ontology=ontology,
        entities=entities,
        triples=triples,
        validation=validation,
        fusion=fusion,
    )


__all__ = ["BatchEvaluation", "evaluate_batch"]
