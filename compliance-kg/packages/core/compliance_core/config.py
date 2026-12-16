"""平台运行配置（API 与 Worker 共用，全部来自环境变量）。

默认值对齐 infra/compose 中暴露的端口，方便 `docker compose up -d` 后直接启动应用。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

# packages/core/compliance_core/config.py -> compliance-kg/
REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DATABASE_URL = (
    "postgresql+psycopg://compliance:compliance@127.0.0.1:5432/compliance_kg"
)


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def _env_list(name: str, default: str) -> list[str]:
    return [item.strip() for item in _env(name, default).split(",") if item.strip()]


def _resolve_path(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else (REPO_ROOT / path).resolve()


@dataclass(frozen=True)
class Settings:
    app_name: str = "compliance-kg-api"
    database_url: str = DEFAULT_DATABASE_URL
    graph_backend: str = "neo4j"
    neo4j_uri: str = "bolt://127.0.0.1:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "compliance-kg"
    neo4j_database: str = "neo4j"
    neo4j_timeout: float = 5.0
    domain_pack_root: Path = field(default=REPO_ROOT / "domain-packs")
    cors_origins: list[str] = field(
        default_factory=lambda: ["http://127.0.0.1:5173", "http://localhost:5173"]
    )
    default_page_size: int = 50
    max_page_size: int = 200
    worker_poll_interval: float = 2.0
    # 对象存储：local（默认，本地文件系统）| minio
    object_store_backend: str = "local"
    local_storage_root: Path = field(default=REPO_ROOT / "var" / "objects")
    # 报告导出文件目录（Word/Excel/PDF），下载接口只允许读取该目录内文件
    export_root: Path = field(default=REPO_ROOT / "var" / "exports")
    minio_endpoint: str = "127.0.0.1:9000"
    minio_access_key: str = "compliance"
    minio_secret_key: str = "compliance-kg"
    minio_bucket: str = "compliance-kg"
    minio_secure: bool = False
    # 单文件上传上限（字节），默认 50MB
    max_upload_bytes: int = 50 * 1024 * 1024
    # 仅当 GRAPH_BACKEND=memory 时生效：桩数据的落盘路径，便于 API 与 Worker 共享；生产必须用 Neo4j
    memory_graph_path: Path | None = field(default=REPO_ROOT / "var" / "memory-graph.json")
    # ---- 安全：认证与授权（Task 7）----
    # header=开发/测试模式（X-Tenant-Id + X-Actor-Id，角色按 admin 处理）；token=OIDC + RBAC
    auth_mode: str = "header"
    oidc_issuer: str = "http://127.0.0.1:8000/v1/auth"
    oidc_client_id: str = "compliance-kg-web"
    oidc_redirect_uri: str = "http://127.0.0.1:5173/auth/callback"
    oidc_audience: str = "compliance-kg-api"
    # 配置后启用 RS256/JWKS 校验（需要可选包 cryptography）；留空则用本地 HS256 测试密钥
    oidc_jwks_uri: str = ""
    oidc_local_secret: str = "compliance-kg-local-test-secret"
    oidc_token_ttl: int = 3600
    oidc_clock_skew: int = 30
    # 本地 Mock IdP（无公网 IdP 时用于端到端演示）
    mock_idp_enabled: bool = True
    # ---- 可观测性 ----
    metrics_enabled: bool = True
    log_format: str = "json"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    pack_root = Path(_env("DOMAIN_PACK_ROOT", str(REPO_ROOT / "domain-packs")))
    if not pack_root.is_absolute():
        pack_root = (REPO_ROOT / pack_root).resolve()
    return Settings(
        database_url=_env("DATABASE_URL", DEFAULT_DATABASE_URL),
        graph_backend=_env("GRAPH_BACKEND", "neo4j").lower(),
        neo4j_uri=_env("NEO4J_URI", "bolt://127.0.0.1:7687"),
        neo4j_user=_env("NEO4J_USER", "neo4j"),
        neo4j_password=_env("NEO4J_PASSWORD", "compliance-kg"),
        neo4j_database=_env("NEO4J_DATABASE", "neo4j"),
        neo4j_timeout=float(_env("NEO4J_TIMEOUT", "5.0")),
        domain_pack_root=pack_root,
        cors_origins=_env_list(
            "CORS_ORIGINS", "http://127.0.0.1:5173,http://localhost:5173"
        ),
        default_page_size=int(_env("DEFAULT_PAGE_SIZE", "50")),
        max_page_size=int(_env("MAX_PAGE_SIZE", "200")),
        worker_poll_interval=float(_env("WORKER_POLL_INTERVAL", "2.0")),
        object_store_backend=_env("OBJECT_STORE_BACKEND", "local").lower(),
        local_storage_root=_resolve_path(_env("LOCAL_STORAGE_ROOT", "var/objects")),
        export_root=_resolve_path(_env("EXPORT_ROOT", "var/exports")),
        minio_endpoint=_env("MINIO_ENDPOINT", "127.0.0.1:9000"),
        minio_access_key=_env("MINIO_ACCESS_KEY", _env("MINIO_ROOT_USER", "compliance")),
        minio_secret_key=_env("MINIO_SECRET_KEY", _env("MINIO_ROOT_PASSWORD", "compliance-kg")),
        minio_bucket=_env("MINIO_BUCKET", "compliance-kg"),
        minio_secure=_env("MINIO_SECURE", "false").lower() in {"1", "true", "yes"},
        max_upload_bytes=int(_env("MAX_UPLOAD_BYTES", str(50 * 1024 * 1024))),
        memory_graph_path=(
            _resolve_path(_env("MEMORY_GRAPH_PATH", "var/memory-graph.json"))
            if _env("MEMORY_GRAPH_PATH", "var/memory-graph.json")
            else None
        ),
        auth_mode=_env("AUTH_MODE", "header").lower(),
        oidc_issuer=_env("OIDC_ISSUER", "http://127.0.0.1:8000/v1/auth"),
        oidc_client_id=_env("OIDC_CLIENT_ID", "compliance-kg-web"),
        oidc_redirect_uri=_env("OIDC_REDIRECT_URI", "http://127.0.0.1:5173/auth/callback"),
        oidc_audience=_env("OIDC_AUDIENCE", "compliance-kg-api"),
        oidc_jwks_uri=_env("OIDC_JWKS_URI", ""),
        oidc_local_secret=_env("OIDC_LOCAL_SECRET", "compliance-kg-local-test-secret"),
        oidc_token_ttl=int(_env("OIDC_TOKEN_TTL", "3600")),
        oidc_clock_skew=int(_env("OIDC_CLOCK_SKEW", "30")),
        mock_idp_enabled=_env("MOCK_IDP_ENABLED", "true").lower() in {"1", "true", "yes"},
        metrics_enabled=_env("METRICS_ENABLED", "true").lower() in {"1", "true", "yes"},
        log_format=_env("LOG_FORMAT", "json").lower(),
    )
