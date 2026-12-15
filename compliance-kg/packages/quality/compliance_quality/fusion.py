"""实体融合与三元组去重（设计文档 Task 3 Step 3）。

融合顺序（确定性、可解释）：
1. 名称规范化：全半角、大小写、空白、标点；
2. 强标识归并：同类型 + 业务键 / 统一社会信用代码 / 规范化名称；
3. 字符串相似度候选：高置信自动合并，低置信进入人工裁决队列；
4. 三元组去重：同一 (subject, predicate, object) 合并证据；
5. 冲突检测：同主体同谓词不同客体不覆盖，标记冲突并进入裁决。

不调用模型；`EmbeddingProvider` 只作为可选注入点。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from compliance_quality.normalize import EmbeddingProvider, normalize_name, string_similarity
from compliance_quality.ontology import OntologyDefinition
from compliance_quality.validation import CandidateEntity, CandidateTriple

AUTO_MERGE_THRESHOLD = 0.92
REVIEW_THRESHOLD = 0.75
MAX_SIMILARITY_PAIRS = 5000
USCC_PROPERTY = "unifiedSocialCreditCode"


@dataclass
class FusionEntity:
    entity_type: str
    canonical_key: str
    label: str
    properties: dict[str, Any]
    members: list[CandidateEntity]
    match_reason: str = "STRONG_ID"

    @property
    def merged_count(self) -> int:
        return len(self.members)


@dataclass
class FusionTriple:
    subject_type: str
    subject_key: str
    predicate: str
    object_type: str
    object_key: str
    confidence: float
    evidence: list[dict[str, Any]]
    source: CandidateTriple
    conflict: bool = False
    conflict_group: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "subjectType": self.subject_type,
            "subjectKey": self.subject_key,
            "predicate": self.predicate,
            "objectType": self.object_type,
            "objectKey": self.object_key,
            "confidence": self.confidence,
            "evidence": self.evidence,
            "conflict": self.conflict,
            "conflictGroup": self.conflict_group,
            "clauseId": self.source.clause_id,
            "clauseNo": self.source.clause_no,
        }


@dataclass
class FusionOutcome:
    entities: list[FusionEntity]
    triples: list[FusionTriple]
    key_map: dict[tuple[str, str], str]
    aliases: list[dict[str, Any]]
    merges: list[dict[str, Any]]
    pending_candidates: list[dict[str, Any]]
    conflict_candidates: list[dict[str, Any]]
    stats: dict[str, Any]
    embedding_provider: str = "string-similarity"


class _UnionFind:
    def __init__(self, size: int) -> None:
        self.parent = list(range(size))

    def find(self, item: int) -> int:
        while self.parent[item] != item:
            self.parent[item] = self.parent[self.parent[item]]
            item = self.parent[item]
        return item

    def union(self, left: int, right: int) -> bool:
        root_left, root_right = self.find(left), self.find(right)
        if root_left == root_right:
            return False
        self.parent[root_right] = root_left
        return True


def _merge_properties(target: dict[str, Any], source: dict[str, Any]) -> None:
    for key, value in source.items():
        if key not in target or target[key] in (None, "", [], {}):
            target[key] = value


def _merge_reason(*reasons: str) -> str:
    ordered = ["STRONG_ID", "NORMALIZED_NAME", "STRING_SIMILARITY"]
    for reason in ordered:
        if reason in reasons:
            return reason
    return reasons[0] if reasons else "STRONG_ID"


def fuse(
    entities: list[CandidateEntity],
    triples: list[CandidateTriple],
    ontology: OntologyDefinition,
    *,
    embedding_provider: EmbeddingProvider | None = None,
    auto_merge_threshold: float = AUTO_MERGE_THRESHOLD,
    review_threshold: float = REVIEW_THRESHOLD,
) -> FusionOutcome:
    """对已通过质量闸门的候选集执行融合。"""
    if review_threshold > auto_merge_threshold:
        raise ValueError("review_threshold 不能大于 auto_merge_threshold")

    union = _UnionFind(len(entities))
    reason_by_root: dict[int, set[str]] = {index: set() for index in range(len(entities))}
    strong_buckets: dict[tuple[str, str, str], int] = {}

    def merge(left: int, right: int, reason: str) -> None:
        root_left, root_right = union.find(left), union.find(right)
        if root_left == root_right:
            return
        reasons = reason_by_root.pop(root_left, set()) | reason_by_root.pop(root_right, set())
        reasons.add(reason)
        union.union(root_left, root_right)
        new_root = union.find(root_left)
        reason_by_root.setdefault(new_root, set()).update(reasons)

    def register(bucket: tuple[str, str, str], index: int, reason: str) -> None:
        if not bucket[2]:
            return
        existing = strong_buckets.get(bucket)
        if existing is None:
            strong_buckets[bucket] = index
            return
        merge(existing, index, reason)

    # ---- 1) 强标识：名称 / 业务键 / 统一社会信用代码 ----
    for index, entity in enumerate(entities):
        name = normalize_name(entity.label)
        register((entity.entity_type, "NAME", name), index, "NORMALIZED_NAME")
        type_def = ontology.entity_type(entity.entity_type)
        if type_def and type_def.business_key:
            business_value = entity.properties.get(type_def.business_key) or entity.entity_key
            register(
                (entity.entity_type, "KEY", normalize_name(business_value)),
                index,
                "STRONG_ID",
            )
        uscc = entity.properties.get(USCC_PROPERTY)
        register((entity.entity_type, "USCC", normalize_name(uscc)), index, "STRONG_ID")

    # ---- 2) 字符串相似度候选 ----
    pending_pairs: list[tuple[int, int, float]] = []
    roots = sorted({union.find(index) for index in range(len(entities))})
    comparisons = 0
    for position, left_root in enumerate(roots):
        left_entity = entities[left_root]
        left_type = ontology.entity_type(left_entity.entity_type)
        # 文档提及实体只做规范化/强标识归并，不进入人工对齐队列：
        # 金额、日期等提及值之间的字面相似没有业务含义。
        if left_type is None or left_type.profile == "document":
            continue
        for right_root in roots[position + 1 :]:
            if left_entity.entity_type != entities[right_root].entity_type:
                continue
            comparisons += 1
            if comparisons > MAX_SIMILARITY_PAIRS:
                break
            similarity = string_similarity(left_entity.label, entities[right_root].label)
            if embedding_provider is not None:
                try:
                    similarity = max(
                        similarity, float(embedding_provider.similarity(
                            left_entity.label, entities[right_root].label
                        ))
                    )
                except NotImplementedError:
                    pass
            if similarity >= auto_merge_threshold:
                merge(left_root, right_root, "STRING_SIMILARITY")
            elif similarity >= review_threshold:
                pending_pairs.append((left_root, right_root, similarity))
        if comparisons > MAX_SIMILARITY_PAIRS:
            break

    # ---- 3) 归并成规范实体 ----
    groups: dict[int, list[int]] = {}
    for index in range(len(entities)):
        groups.setdefault(union.find(index), []).append(index)

    fused_entities: list[FusionEntity] = []
    key_map: dict[tuple[str, str], str] = {}
    aliases: list[dict[str, Any]] = []
    merges: list[dict[str, Any]] = []

    for root, member_indices in groups.items():
        members = sorted((entities[index] for index in member_indices), key=lambda item: item.index)
        canonical = members[0]
        properties: dict[str, Any] = {}
        clause_ids: list[str] = []
        for member in members:
            _merge_properties(properties, member.properties)
            if member.clause_id and member.clause_id not in clause_ids:
                clause_ids.append(member.clause_id)
        label = next((member.label for member in members if member.label), canonical.label)
        reasons = reason_by_root.get(root) or set()
        match_reason = _merge_reason(*reasons) if len(members) > 1 else "UNIQUE"
        fused = FusionEntity(
            entity_type=canonical.entity_type,
            canonical_key=canonical.entity_key,
            label=label,
            properties=properties,
            members=members,
            match_reason=match_reason,
        )
        fused_entities.append(fused)
        for member in members:
            key_map[(member.entity_type, member.entity_key)] = fused.canonical_key

        if len(members) > 1:
            merged_values: list[str] = []
            for member in members:
                alias_value = member.label or member.entity_key
                if alias_value and alias_value != label and alias_value not in merged_values:
                    merged_values.append(alias_value)
                if (
                    member.entity_key != fused.canonical_key
                    and alias_value != fused.canonical_key
                ):
                    alias_row = {
                        "entityType": fused.entity_type,
                        "canonicalKey": fused.canonical_key,
                        "aliasValue": alias_value,
                        "normalizedAlias": normalize_name(alias_value),
                        "source": "AUTO",
                    }
                    if alias_row not in aliases:
                        aliases.append(alias_row)
            merges.append(
                {
                    "entityType": fused.entity_type,
                    "canonicalKey": fused.canonical_key,
                    "canonicalLabel": label,
                    "mergedCount": len(members),
                    "mergedValues": merged_values,
                    "matchReason": match_reason,
                    "clauseIds": clause_ids,
                    "status": "AUTO",
                }
            )

    # ---- 4) 三元组去重 + 冲突检测 ----
    deduped: dict[tuple[str, str, str, str, str], FusionTriple] = {}
    for triple in triples:
        subject_key = key_map.get((triple.subject_type, triple.subject_key), triple.subject_key)
        object_key = key_map.get((triple.object_type, triple.object_key), triple.object_key)
        key = (triple.subject_type, subject_key, triple.predicate, triple.object_type, object_key)
        existing = deduped.get(key)
        if existing is None:
            deduped[key] = FusionTriple(
                subject_type=triple.subject_type,
                subject_key=subject_key,
                predicate=triple.predicate,
                object_type=triple.object_type,
                object_key=object_key,
                confidence=triple.confidence,
                evidence=list(triple.evidence),
                source=triple,
            )
            continue
        existing.confidence = max(existing.confidence, triple.confidence)
        for evidence in triple.evidence:
            if evidence not in existing.evidence:
                existing.evidence.append(evidence)

    fused_triples = list(deduped.values())
    conflict_buckets: dict[tuple[str, str, str], list[FusionTriple]] = {}
    for triple in fused_triples:
        conflict_buckets.setdefault(
            (triple.subject_type, triple.subject_key, triple.predicate), []
        ).append(triple)

    conflict_candidates: list[dict[str, Any]] = []
    conflict_count = 0
    for bucket_key, items in conflict_buckets.items():
        objects = {(item.object_type, item.object_key) for item in items}
        if len(objects) <= 1:
            continue
        group_id = f"{bucket_key[0]}:{bucket_key[1]}:{bucket_key[2]}"
        for item in items:
            item.conflict = True
            item.conflict_group = group_id
        conflict_count += len(items)
        baseline = items[0]
        for item in items[1:]:
            conflict_candidates.append(
                {
                    "candidateType": "TRIPLE_CONFLICT",
                    "entityType": bucket_key[0],
                    "leftKey": baseline.object_key,
                    "leftLabel": baseline.object_key,
                    "leftPayload": {
                        "subjectType": baseline.subject_type,
                        "subjectKey": baseline.subject_key,
                        "predicate": baseline.predicate,
                        "objectType": baseline.object_type,
                        "objectKey": baseline.object_key,
                        "clauseNo": baseline.source.clause_no,
                        "clauseId": baseline.source.clause_id,
                    },
                    "rightKey": item.object_key,
                    "rightLabel": item.object_key,
                    "rightPayload": {
                        "subjectType": item.subject_type,
                        "subjectKey": item.subject_key,
                        "predicate": item.predicate,
                        "objectType": item.object_type,
                        "objectKey": item.object_key,
                        "clauseNo": item.source.clause_no,
                        "clauseId": item.source.clause_id,
                    },
                    "predicate": item.predicate,
                    "similarity": 1.0,
                    "matchReason": "CONFLICT",
                    "confidence": 1.0,
                }
            )

    # 相似候选：已被自动归并的对不再进入人工队列
    pending_candidates: list[dict[str, Any]] = []
    for left_index, right_index, similarity in pending_pairs:
        if union.find(left_index) == union.find(right_index):
            continue
        left, right = entities[left_index], entities[right_index]
        pending_candidates.append(
            {
                "candidateType": "ENTITY_MERGE",
                "entityType": left.entity_type,
                "leftKey": left.entity_key,
                "leftLabel": left.label,
                "leftPayload": {
                    "entityType": left.entity_type,
                    "entityKey": left.entity_key,
                    "label": left.label,
                    "properties": left.properties,
                    "clauseNo": left.clause_no,
                },
                "rightKey": right.entity_key,
                "rightLabel": right.label,
                "rightPayload": {
                    "entityType": right.entity_type,
                    "entityKey": right.entity_key,
                    "label": right.label,
                    "properties": right.properties,
                    "clauseNo": right.clause_no,
                },
                "predicate": None,
                "similarity": similarity,
                "matchReason": "STRING_SIMILARITY",
                "confidence": similarity,
            }
        )

    stats = {
        "entityCountBefore": len(entities),
        "entityCountAfter": len(fused_entities),
        "mergeGroups": len(merges),
        "mergedEntities": sum(item["mergedCount"] - 1 for item in merges),
        "aliasCount": len(aliases),
        "tripleCountBefore": len(triples),
        "tripleCountAfter": len(fused_triples),
        "duplicateTriplesRemoved": len(triples) - len(fused_triples),
        "pendingReviewCandidates": len(pending_candidates),
        "conflictCandidates": len(conflict_candidates),
        "conflictTriples": conflict_count,
        "similarityMethod": "string-similarity" if embedding_provider is None else "embedding+string",
    }
    return FusionOutcome(
        entities=fused_entities,
        triples=fused_triples,
        key_map=key_map,
        aliases=aliases,
        merges=merges,
        pending_candidates=pending_candidates,
        conflict_candidates=conflict_candidates,
        stats=stats,
        embedding_provider="string-similarity" if embedding_provider is None else embedding_provider.name,
    )


__all__ = [
    "AUTO_MERGE_THRESHOLD",
    "REVIEW_THRESHOLD",
    "FusionEntity",
    "FusionOutcome",
    "FusionTriple",
    "fuse",
]
