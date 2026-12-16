"""API 路由注册。"""

from fastapi import APIRouter

from app.api import (
    admin,
    auth,
    changes,
    documents,
    domain_packs,
    facts,
    findings,
    graph,
    health,
    jobs,
    operations,
    projects,
    quality,
    retrieval,
    rules,
    system,
    tenants,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(admin.router)
api_router.include_router(system.router)
api_router.include_router(tenants.router)
api_router.include_router(projects.router)
api_router.include_router(documents.router)
api_router.include_router(jobs.router)
api_router.include_router(graph.router)
api_router.include_router(domain_packs.router)
api_router.include_router(rules.router)
api_router.include_router(facts.router)
api_router.include_router(findings.router)
api_router.include_router(changes.router)
api_router.include_router(quality.router)
api_router.include_router(retrieval.router)
api_router.include_router(operations.router)

__all__ = ["api_router", "health"]
