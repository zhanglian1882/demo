"""领域包契约：加载、Schema 校验、引用文件校验与版本锁定。

契约要点：
1. manifest.yaml 必须符合 packages/core/compliance_core/domain_pack/manifest.schema.json；
2. 所有 ref 必须是领域包内的相对路径，禁止绝对路径与 `..` 回溯；
3. 被引用的文件必须存在且非空；
4. 版本锁定：对 manifest + 全部引用文件内容做 sha256，写入 manifest.lock.json；
   业务运行期用 verify_lock 检查领域包是否被改动，防止"结论用的规则被静默替换"。
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, Field

PACK_MANIFEST_NAME = "manifest.yaml"
PACK_LOCK_NAME = "manifest.lock.json"
SCHEMA_PATH = Path(__file__).with_name("manifest.schema.json")


class DomainPackError(Exception):
    """领域包相关错误基类。"""


class ManifestValidationError(DomainPackError):
    """manifest 不符合 Schema 或语义约束。"""


class DomainPackRefError(DomainPackError):
    """引用文件缺失、越界或为空。"""


class DomainPackLockError(DomainPackError):
    """版本锁缺失、过期或不匹配。"""


class DomainPackManifest(BaseModel):
    """DomainPack 配置模型（契约字段与设计文档 Task 1 一致）。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    pack_id: str = Field(alias="packId")
    version: str
    display_name: str | None = Field(default=None, alias="displayName")
    description: str | None = None
    ontology_ref: str = Field(alias="ontologyRef")
    rule_template_refs: list[str] = Field(alias="ruleTemplateRefs")
    prompt_refs: list[str] = Field(alias="promptRefs")
    screening_flow_ref: str = Field(alias="screeningFlowRef")
    report_template_refs: list[str] = Field(alias="reportTemplateRefs")
    metadata: dict[str, Any] = Field(default_factory=dict)

    def all_refs(self) -> list[str]:
        """去重后的全部引用文件（保持声明顺序）。"""
        refs = [
            self.ontology_ref,
            *self.rule_template_refs,
            *self.prompt_refs,
            self.screening_flow_ref,
            *self.report_template_refs,
        ]
        seen: dict[str, None] = {}
        for ref in refs:
            seen.setdefault(ref, None)
        return list(seen)


class PackFile(BaseModel):
    model_config = ConfigDict(frozen=True)

    ref: str
    sha256: str
    size: int


class DomainPackLock(BaseModel):
    """版本锁：领域包内容的可复现指纹。"""

    model_config = ConfigDict(frozen=True)

    pack_id: str = Field(alias="packId")
    version: str
    digest: str
    files: list[PackFile]
    locked_at: str = Field(alias="lockedAt")

    def to_json(self) -> dict[str, Any]:
        return self.model_dump(by_alias=True, mode="json")


class DomainPack:
    """已加载并（可选）通过锁校验的领域包。"""

    def __init__(
        self,
        *,
        root: Path,
        manifest: DomainPackManifest,
        files: dict[str, PackFile],
        digest: str,
        lock: DomainPackLock | None,
    ) -> None:
        self.root = root
        self.manifest = manifest
        self.files = files
        self.digest = digest
        self.lock = lock

    @property
    def pack_id(self) -> str:
        return self.manifest.pack_id

    @property
    def version(self) -> str:
        return self.manifest.version

    @property
    def locked(self) -> bool:
        return self.lock is not None and self.lock.digest == self.digest

    def path_of(self, ref: str) -> Path:
        return self.root / ref

    def summary(self) -> dict[str, Any]:
        return {
            "packId": self.manifest.pack_id,
            "version": self.manifest.version,
            "displayName": self.manifest.display_name,
            "description": self.manifest.description,
            "digest": self.digest,
            "locked": self.locked,
            "lockVersion": self.lock.version if self.lock else None,
            "files": [{"ref": f.ref, "sha256": f.sha256, "size": f.size} for f in self.files.values()],
            "manifest": self.manifest.model_dump(by_alias=True),
        }


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_manifest_data(pack_dir: Path) -> dict[str, Any]:
    manifest_path = pack_dir / PACK_MANIFEST_NAME
    if not manifest_path.is_file():
        raise ManifestValidationError(f"缺少领域包 manifest: {manifest_path}")
    try:
        data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ManifestValidationError(f"manifest YAML 解析失败: {exc}") from exc
    if not isinstance(data, dict):
        raise ManifestValidationError("manifest 顶层必须是映射（key: value）")
    return data


def validate_manifest_data(data: dict[str, Any]) -> DomainPackManifest:
    """按 JSON Schema 校验并转成 DomainPackManifest。"""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path))
    if errors:
        details = []
        for err in errors:
            location = "/".join(str(p) for p in err.absolute_path) or "<root>"
            details.append(f"{location}: {err.message}")
        raise ManifestValidationError("manifest Schema 校验失败: " + "; ".join(details))
    return DomainPackManifest.model_validate(data)


def _resolve_ref(pack_dir: Path, ref: str) -> Path:
    """把 ref 解析成领域包内的绝对路径，并做越界与存在性校验。"""
    candidate = Path(ref)
    if candidate.is_absolute():
        raise DomainPackRefError(f"ref 不允许绝对路径: {ref}")
    if any(part == ".." for part in candidate.parts):
        raise DomainPackRefError(f"ref 不允许 .. 回溯: {ref}")
    resolved = (pack_dir / candidate).resolve()
    pack_root = pack_dir.resolve()
    if pack_root != resolved and pack_root not in resolved.parents:
        raise DomainPackRefError(f"ref 越出领域包目录: {ref}")
    if not resolved.is_file():
        raise DomainPackRefError(f"引用的文件不存在: {ref}")
    if resolved.stat().st_size == 0:
        raise DomainPackRefError(f"引用的文件为空: {ref}")
    return resolved


def compute_digest(manifest: DomainPackManifest, files: dict[str, PackFile]) -> str:
    payload = {
        "manifest": manifest.model_dump(by_alias=True, mode="json"),
        "files": {ref: files[ref].sha256 for ref in sorted(files)},
    }
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return _sha256_bytes(canonical.encode("utf-8"))


def load_domain_pack(
    pack_dir: str | Path, *, verify_lock: bool = True
) -> DomainPack:
    """加载领域包；verify_lock=True 时要求 manifest.lock.json 存在且匹配。"""
    root = Path(pack_dir)
    if not root.is_dir():
        raise ManifestValidationError(f"领域包目录不存在: {root}")

    manifest = validate_manifest_data(_read_manifest_data(root))

    files: dict[str, PackFile] = {}
    for ref in manifest.all_refs():
        path = _resolve_ref(root, ref)
        data = path.read_bytes()
        files[ref] = PackFile(ref=ref, sha256=_sha256_bytes(data), size=len(data))

    digest = compute_digest(manifest, files)

    lock: DomainPackLock | None = None
    lock_path = root / PACK_LOCK_NAME
    if lock_path.is_file():
        lock = DomainPackLock.model_validate(
            json.loads(lock_path.read_text(encoding="utf-8"))
        )
    elif verify_lock:
        raise DomainPackLockError(
            f"领域包缺少版本锁 {PACK_LOCK_NAME}；请执行 `python -m compliance_core.domain_pack lock {root}`"
        )

    if verify_lock and lock is not None:
        if lock.digest != digest:
            raise DomainPackLockError(
                "领域包内容与版本锁不一致（manifest 或被引用文件已被修改）: "
                f"lock={lock.digest} actual={digest}"
            )
        if lock.pack_id != manifest.pack_id or lock.version != manifest.version:
            raise DomainPackLockError(
                f"版本锁与 manifest 标识不一致: lock={lock.pack_id}@{lock.version} "
                f"manifest={manifest.pack_id}@{manifest.version}"
            )

    return DomainPack(root=root, manifest=manifest, files=files, digest=digest, lock=lock)


def lock_domain_pack(pack_dir: str | Path) -> DomainPackLock:
    """计算并写入 manifest.lock.json，返回新的版本锁。"""
    pack = load_domain_pack(pack_dir, verify_lock=False)
    lock = DomainPackLock(
        packId=pack.manifest.pack_id,
        version=pack.manifest.version,
        digest=pack.digest,
        files=list(pack.files.values()),
        lockedAt=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    lock_path = pack.root / PACK_LOCK_NAME
    lock_path.write_text(
        json.dumps(lock.to_json(), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return lock


def discover_packs(root: str | Path, *, verify_lock: bool = True) -> list[DomainPack]:
    """扫描目录下所有含 manifest.yaml 的领域包。"""
    base = Path(root)
    if not base.is_dir():
        return []
    packs: list[DomainPack] = []
    for child in sorted(base.iterdir()):
        if (child / PACK_MANIFEST_NAME).is_file():
            packs.append(load_domain_pack(child, verify_lock=verify_lock))
    return packs
