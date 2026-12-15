"""对象存储适配层。

默认本地文件系统（便于无 MinIO 环境直接跑通）；MinIO 为可配置实现，
按租户前缀隔离（`{tenant_id}/...`）。业务只依赖 ObjectStore 协议。
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, runtime_checkable


class ObjectStoreError(Exception):
    """对象存储读写失败。"""


@dataclass(frozen=True)
class StoredObject:
    key: str
    size: int
    sha256: str


def _safe_key(key: str) -> str:
    if not key or key.startswith("/") or ".." in Path(key).parts:
        raise ObjectStoreError(f"非法对象键: {key!r}")
    return key


@runtime_checkable
class ObjectStore(Protocol):
    name: str

    def put(self, key: str, data: bytes, *, content_type: str | None = None) -> StoredObject: ...

    def get(self, key: str) -> bytes: ...

    def exists(self, key: str) -> bool: ...

    def delete(self, key: str) -> None: ...

    def ping(self) -> tuple[bool, str]: ...


class LocalObjectStore:
    """本地文件系统实现，root 目录下按 key 建目录。"""

    name = "local"

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        return self.root / _safe_key(key)

    def put(self, key: str, data: bytes, *, content_type: str | None = None) -> StoredObject:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
        return StoredObject(key=key, size=len(data), sha256=hashlib.sha256(data).hexdigest())

    def get(self, key: str) -> bytes:
        path = self._path(key)
        if not path.is_file():
            raise ObjectStoreError(f"对象不存在: {key}")
        return path.read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def delete(self, key: str) -> None:
        path = self._path(key)
        if path.is_file():
            path.unlink()

    def ping(self) -> tuple[bool, str]:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            probe = self.root / ".probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return True, f"本地对象目录可写: {self.root}"
        except Exception as exc:  # pragma: no cover - 依赖文件系统
            return False, f"{type(exc).__name__}: {exc}"


class MinioObjectStore:
    """MinIO 实现（S3 兼容）。需要安装 `minio` 包并配置连接信息。"""

    name = "minio"

    def __init__(
        self,
        *,
        endpoint: str,
        access_key: str,
        secret_key: str,
        bucket: str,
        secure: bool = False,
    ) -> None:
        self.endpoint = endpoint
        self.access_key = access_key
        self.secret_key = secret_key
        self.bucket = bucket
        self.secure = secure
        self._client = None

    def _get_client(self):
        if self._client is None:
            try:
                from minio import Minio  # 延迟导入：未安装 minio 时不影响本地实现
            except ModuleNotFoundError as exc:  # pragma: no cover
                raise ObjectStoreError(
                    "使用 MinIO 需要安装可选的 minio 依赖：pip install 'minio>=7.2'"
                ) from exc
            self._client = Minio(
                self.endpoint,
                access_key=self.access_key,
                secret_key=self.secret_key,
                secure=self.secure,
            )
        return self._client

    def _ensure_bucket(self) -> None:
        client = self._get_client()
        if not client.bucket_exists(self.bucket):
            client.make_bucket(self.bucket)

    def put(self, key: str, data: bytes, *, content_type: str | None = None) -> StoredObject:
        import io

        self._ensure_bucket()
        client = self._get_client()
        client.put_object(
            self.bucket,
            _safe_key(key),
            io.BytesIO(data),
            length=len(data),
            content_type=content_type or "application/octet-stream",
        )
        return StoredObject(key=key, size=len(data), sha256=hashlib.sha256(data).hexdigest())

    def get(self, key: str) -> bytes:
        client = self._get_client()
        response = None
        try:
            response = client.get_object(self.bucket, _safe_key(key))
            return response.read()
        except Exception as exc:
            raise ObjectStoreError(f"MinIO 读取失败: {key}: {exc}") from exc
        finally:
            if response is not None:
                response.close()
                response.release_conn()

    def exists(self, key: str) -> bool:
        client = self._get_client()
        try:
            client.stat_object(self.bucket, _safe_key(key))
            return True
        except Exception:
            return False

    def delete(self, key: str) -> None:
        self._get_client().remove_object(self.bucket, _safe_key(key))

    def ping(self) -> tuple[bool, str]:
        try:
            client = self._get_client()
            if client.bucket_exists(self.bucket):
                return True, f"MinIO {self.endpoint} 可用，bucket={self.bucket}"
            return False, f"MinIO {self.endpoint} 可达但 bucket 不存在: {self.bucket}"
        except Exception as exc:  # pragma: no cover - 依赖外部服务
            return False, f"{self.endpoint} 不可用: {type(exc).__name__}: {exc}"


def build_object_store(settings: Any) -> ObjectStore:
    backend = (getattr(settings, "object_store_backend", "local") or "local").lower()
    if backend == "local":
        return LocalObjectStore(settings.local_storage_root)
    if backend == "minio":
        return MinioObjectStore(
            endpoint=settings.minio_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            bucket=settings.minio_bucket,
            secure=settings.minio_secure,
        )
    raise ObjectStoreError(f"未知对象存储后端: {backend}（可选 local / minio）")


def build_storage_key(*, tenant_id: str, document_id: str, version_no: int, sha256: str, filename: str) -> str:
    suffix = Path(filename).suffix.lower() or ".bin"
    return f"{tenant_id}/{document_id}/v{version_no}/{sha256[:12]}{suffix}"


def default_local_root() -> str:
    return os.environ.get("LOCAL_STORAGE_ROOT", "var/objects")
