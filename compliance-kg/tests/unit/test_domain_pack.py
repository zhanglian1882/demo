"""领域包 manifest 契约测试：Schema 校验、引用校验、版本锁定。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import yaml

from compliance_core.domain_pack import (
    DomainPackLockError,
    DomainPackManifest,
    DomainPackRefError,
    ManifestValidationError,
    compute_digest,
    load_domain_pack,
    lock_domain_pack,
    validate_manifest_data,
)

REQUIRED_FIELDS = {
    "packId",
    "version",
    "ontologyRef",
    "ruleTemplateRefs",
    "promptRefs",
    "screeningFlowRef",
    "reportTemplateRefs",
}


@pytest.fixture()
def pack_copy(tmp_path: Path, audit_pack_dir: Path) -> Path:
    target = tmp_path / "audit"
    shutil.copytree(audit_pack_dir, target)
    return target


def _read_manifest(pack_dir: Path) -> dict:
    return yaml.safe_load((pack_dir / "manifest.yaml").read_text(encoding="utf-8"))


def _write_manifest(pack_dir: Path, data: dict) -> None:
    (pack_dir / "manifest.yaml").write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )


def test_manifest_contract_has_all_required_fields(audit_pack_dir: Path):
    data = _read_manifest(audit_pack_dir)
    assert REQUIRED_FIELDS.issubset(data.keys())
    model_fields = set(DomainPackManifest.model_fields)
    assert {
        "pack_id",
        "version",
        "ontology_ref",
        "rule_template_refs",
        "prompt_refs",
        "screening_flow_ref",
        "report_template_refs",
    }.issubset(model_fields)


def test_load_audit_pack_with_lock(audit_pack_dir: Path):
    pack = load_domain_pack(audit_pack_dir, verify_lock=True)
    assert pack.pack_id == "audit"
    assert pack.version == "0.4.0"
    assert pack.locked is True
    assert pack.lock is not None and pack.lock.digest == pack.digest
    # 13 个引用文件：1 本体 + 6 规则模板 + 2 提示词 + 1 流程 + 3 报告模板
    assert len(pack.files) == 13
    for ref in pack.manifest.all_refs():
        assert pack.path_of(ref).is_file()


@pytest.mark.parametrize("missing", sorted(REQUIRED_FIELDS))
def test_missing_required_field_is_rejected(pack_copy: Path, missing: str):
    data = _read_manifest(pack_copy)
    data.pop(missing)
    _write_manifest(pack_copy, data)
    with pytest.raises(ManifestValidationError, match="Schema 校验失败"):
        load_domain_pack(pack_copy, verify_lock=False)


def test_invalid_version_pattern_is_rejected(pack_copy: Path):
    data = _read_manifest(pack_copy)
    data["version"] = "1.0"
    _write_manifest(pack_copy, data)
    with pytest.raises(ManifestValidationError, match="version"):
        load_domain_pack(pack_copy, verify_lock=False)


def test_invalid_pack_id_is_rejected(pack_copy: Path):
    data = _read_manifest(pack_copy)
    data["packId"] = "Audit_Pack"
    _write_manifest(pack_copy, data)
    with pytest.raises(ManifestValidationError, match="packId"):
        load_domain_pack(pack_copy, verify_lock=False)


def test_unknown_top_level_field_is_rejected(pack_copy: Path):
    data = _read_manifest(pack_copy)
    data["unexpectedField"] = "x"
    _write_manifest(pack_copy, data)
    with pytest.raises(ManifestValidationError, match="Additional properties"):
        load_domain_pack(pack_copy, verify_lock=False)


def test_empty_ref_list_is_rejected(pack_copy: Path):
    data = _read_manifest(pack_copy)
    data["ruleTemplateRefs"] = []
    _write_manifest(pack_copy, data)
    with pytest.raises(ManifestValidationError, match="ruleTemplateRefs"):
        load_domain_pack(pack_copy, verify_lock=False)


def test_absolute_ref_is_rejected(pack_copy: Path):
    data = _read_manifest(pack_copy)
    data["ontologyRef"] = "/etc/passwd"
    _write_manifest(pack_copy, data)
    with pytest.raises(ManifestValidationError, match="ontologyRef"):
        load_domain_pack(pack_copy, verify_lock=False)


def test_path_traversal_ref_is_rejected(pack_copy: Path):
    data = _read_manifest(pack_copy)
    data["ontologyRef"] = "ontology/../../outside.yaml"
    _write_manifest(pack_copy, data)
    with pytest.raises(DomainPackRefError, match="\\.\\. 回溯"):
        load_domain_pack(pack_copy, verify_lock=False)


def test_missing_referenced_file_is_rejected(pack_copy: Path):
    (pack_copy / "ontology" / "ontology.yaml").unlink()
    with pytest.raises(DomainPackRefError, match="不存在"):
        load_domain_pack(pack_copy, verify_lock=False)


def test_empty_referenced_file_is_rejected(pack_copy: Path):
    (pack_copy / "prompts" / "extraction.md").write_text("", encoding="utf-8")
    with pytest.raises(DomainPackRefError, match="为空"):
        load_domain_pack(pack_copy, verify_lock=False)


def test_missing_lock_is_rejected_when_verified(pack_copy: Path):
    (pack_copy / "manifest.lock.json").unlink()
    with pytest.raises(DomainPackLockError, match="缺少版本锁"):
        load_domain_pack(pack_copy, verify_lock=True)


def test_lock_is_stable_across_runs(pack_copy: Path):
    first = lock_domain_pack(pack_copy)
    second = lock_domain_pack(pack_copy)
    assert first.digest == second.digest
    assert first.version == "0.4.0"
    assert {f.ref for f in first.files} == {
        "ontology/ontology.yaml",
        "rule-templates/bid-bond.yaml",
        "rule-templates/bid-validity.yaml",
        "rule-templates/bid-qualification.yaml",
        "rule-templates/contract-sign-deadline.yaml",
        "rule-templates/invoice-amount-consistency.yaml",
        "rule-templates/bidder-qualification-existence.yaml",
        "prompts/extraction.md",
        "prompts/screening.md",
        "screening-flow/flow.yaml",
        "report-templates/finding-report.yaml",
        "report-templates/audit-working-paper.yaml",
        "report-templates/risk-list.yaml",
    }


def test_lock_detects_modified_referenced_file(pack_copy: Path):
    lock_domain_pack(pack_copy)
    pack = load_domain_pack(pack_copy, verify_lock=True)  # 先确认锁有效
    assert pack.locked is True

    prompt = pack_copy / "prompts" / "screening.md"
    prompt.write_text(
        prompt.read_text(encoding="utf-8") + "\n<!-- 被篡改 -->\n", encoding="utf-8"
    )
    with pytest.raises(DomainPackLockError, match="与版本锁不一致"):
        load_domain_pack(pack_copy, verify_lock=True)


def test_lock_detects_manifest_version_bump(pack_copy: Path):
    lock_domain_pack(pack_copy)
    data = _read_manifest(pack_copy)
    data["version"] = "0.2.0"
    _write_manifest(pack_copy, data)
    with pytest.raises(DomainPackLockError, match="与版本锁不一致"):
        load_domain_pack(pack_copy, verify_lock=True)


def test_digest_changes_when_content_changes(pack_copy: Path):
    pack = load_domain_pack(pack_copy, verify_lock=False)
    digest_before = compute_digest(pack.manifest, pack.files)

    rule = pack_copy / "rule-templates" / "bid-bond.yaml"
    rule.write_text(rule.read_text(encoding="utf-8") + "\n# changed\n", encoding="utf-8")

    pack2 = load_domain_pack(pack_copy, verify_lock=False)
    assert compute_digest(pack2.manifest, pack2.files) != digest_before


def test_validate_manifest_data_returns_model(audit_pack_dir: Path):
    manifest = validate_manifest_data(_read_manifest(audit_pack_dir))
    assert manifest.pack_id == "audit"
    assert manifest.screening_flow_ref == "screening-flow/flow.yaml"
    assert manifest.rule_template_refs == [
        "rule-templates/bid-bond.yaml",
        "rule-templates/bid-validity.yaml",
        "rule-templates/bid-qualification.yaml",
        "rule-templates/contract-sign-deadline.yaml",
        "rule-templates/invoice-amount-consistency.yaml",
        "rule-templates/bidder-qualification-existence.yaml",
    ]
    assert manifest.model_dump(by_alias=True)["packId"] == "audit"


def test_lock_file_is_json_readable(audit_pack_dir: Path):
    lock = json.loads((audit_pack_dir / "manifest.lock.json").read_text(encoding="utf-8"))
    assert lock["packId"] == "audit"
    assert lock["version"] == "0.4.0"
    assert len(lock["files"]) == 13
    assert set(lock) == {"packId", "version", "digest", "files", "lockedAt"}
