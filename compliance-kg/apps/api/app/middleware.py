"""请求中间件：traceId 透传、结构化访问日志与 Prometheus HTTP 指标。"""

from __future__ import annotations

import logging
import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from compliance_core.logging import get_trace_id, log_event, new_trace_id, set_trace_id
from compliance_core.metrics import registry

logger = logging.getLogger("app.http")


class TraceMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        trace_id = request.headers.get("X-Trace-Id") or new_trace_id()
        set_trace_id(trace_id)
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
        finally:
            duration = time.perf_counter() - started
            path = request.url.path
            route = request.scope.get("route")
            route_path = getattr(route, "path", None) or path
            settings = getattr(request.app.state, "settings", None)
            if settings is None or settings.metrics_enabled:
                if path != "/metrics":
                    labels = {
                        "method": request.method,
                        "route": route_path,
                        "status": str(status_code),
                    }
                    registry.inc_counter("http_requests_total", labels)
                    registry.observe(
                        "http_request_duration_seconds",
                        duration,
                        {"method": request.method, "route": route_path},
                    )
                    if status_code >= 400:
                        registry.inc_counter(
                            "http_request_errors_total",
                            {"method": request.method, "status": str(status_code)},
                        )
            log_event(
                logger,
                "http.request",
                f"{request.method} {path} -> {status_code}",
                method=request.method,
                path=path,
                status=status_code,
                durationMs=round(duration * 1000, 2),
                traceId=get_trace_id(),
            )
        response.headers["X-Trace-Id"] = trace_id
        return response
