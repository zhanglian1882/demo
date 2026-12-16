"""FastAPI 应用入口（模块化单体）。

启动：
    uvicorn app.main:app --app-dir apps/api --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import api_router, health
from app.errors import install_error_handlers
from app.middleware import TraceMiddleware
from compliance_core.config import Settings, get_settings
from compliance_core.db import create_db_engine, create_session_factory
from compliance_core.graph import get_graph_store
from compliance_core.logging import configure_logging
from compliance_ingestion.objectstore import build_object_store
from compliance_security import MockIdP, OidcConfig, TokenVerifier


def create_app(settings: Settings | None = None) -> FastAPI:
    app_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configure_logging(
            level=os.environ.get("LOG_LEVEL", "INFO"), fmt=app_settings.log_format
        )
        engine = create_db_engine(app_settings.database_url)
        app.state.settings = app_settings
        app.state.engine = engine
        app.state.session_factory = create_session_factory(engine)
        app.state.graph = get_graph_store(app_settings)
        app.state.object_store = build_object_store(app_settings)
        oidc_config = OidcConfig(
            issuer=app_settings.oidc_issuer,
            client_id=app_settings.oidc_client_id,
            redirect_uri=app_settings.oidc_redirect_uri,
            audience=app_settings.oidc_audience,
            local_secret=app_settings.oidc_local_secret,
            token_ttl=app_settings.oidc_token_ttl,
            jwks_uri=app_settings.oidc_jwks_uri or None,
        )
        app.state.oidc_config = oidc_config
        app.state.mock_idp = MockIdP(oidc_config) if app_settings.mock_idp_enabled else None
        app.state.token_verifier = TokenVerifier(
            issuer=app_settings.oidc_issuer,
            audience=app_settings.oidc_audience,
            local_secret=app_settings.oidc_local_secret,
            jwks_uri=app_settings.oidc_jwks_uri or None,
            leeway=app_settings.oidc_clock_skew,
        )
        try:
            yield
        finally:
            app.state.graph.close()
            engine.dispose()

    app = FastAPI(
        title="Compliance KG Platform API",
        description=(
            "通用合规知识图谱与审计筛查平台。长任务统一 202 + 任务 ID，由 worker 异步执行；"
            "支持请求头开发模式与 OIDC + RBAC 令牌模式。"
        ),
        version="0.1.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    # 后添加的中间件先执行：Trace 位于最外层，保证响应头与访问日志覆盖全部请求
    app.add_middleware(TraceMiddleware)
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(api_router)
    return app


app = create_app()
logging.getLogger(__name__)
