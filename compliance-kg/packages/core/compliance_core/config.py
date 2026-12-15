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
    )
