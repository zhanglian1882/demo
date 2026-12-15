"""API 路由注册。"""

from fastapi import APIRouter

from app.api import domain_packs, graph, health, jobs, projects, tenants

api_router = APIRouter()
api_router.include_router(tenants.router)
api_router.include_router(projects.router)
api_router.include_router(jobs.router)
api_router.include_router(graph.router)
api_router.include_router(domain_packs.router)

__all__ = ["api_router", "health"]
