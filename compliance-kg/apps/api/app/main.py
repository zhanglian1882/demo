"""FastAPI 应用入口（模块化单体）。

启动：
    uvicorn app.main:app --app-dir apps/api --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import api_router, health
from compliance_core.config import get_settings
from app.errors import install_error_handlers
from compliance_core.db import create_db_engine, create_session_factory
from compliance_core.graph import get_graph_store
from compliance_ingestion.objectstore import build_object_store


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    engine = create_db_engine(settings.database_url)
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)
    app.state.graph = get_graph_store(settings)
    app.state.object_store = build_object_store(settings)
    try:
        yield
    finally:
        app.state.graph.close()
        engine.dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Compliance KG Platform API",
        description=(
            "通用合规知识图谱与审计筛查平台（第一阶段：骨架、租户隔离、任务与领域包契约）。"
            "长任务统一 202 + 任务 ID，由 worker 异步执行。"
        ),
        version="0.1.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(api_router)
    return app


app = create_app()
