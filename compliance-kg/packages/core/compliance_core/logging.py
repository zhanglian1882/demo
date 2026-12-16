"""结构化日志与 traceId 上下文。

- 每个 HTTP 请求生成/透传 `X-Trace-Id`，写入 contextvar，供日志与审计 detail 使用；
- JSON Lines 输出固定字段（ts/level/logger/message/traceId），便于采集与检索；
- 不依赖第三方日志库，生产可换 structlog/OpenTelemetry，字段名保持不变。
"""

from __future__ import annotations

import json
import logging
import sys
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone

trace_id_var: ContextVar[str | None] = ContextVar("trace_id", default=None)

_EXTRA_FIELDS = (
    "event",
    "tenantId",
    "actorId",
    "method",
    "path",
    "status",
    "durationMs",
    "jobType",
    "jobId",
    "userId",
    "role",
    "permission",
    "errorCode",
)


def new_trace_id() -> str:
    return uuid.uuid4().hex


def set_trace_id(trace_id: str | None) -> None:
    trace_id_var.set(trace_id)


def get_trace_id() -> str | None:
    return trace_id_var.get()


class _TraceFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003 - 基类方法名固定
        if not hasattr(record, "traceId"):
            record.traceId = get_trace_id()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        trace_id = getattr(record, "traceId", None) or get_trace_id()
        if trace_id:
            payload["traceId"] = trace_id
        for key in _EXTRA_FIELDS:
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value
        if record.exc_info:
            payload["error"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


class TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        base = super().format(record)
        trace_id = getattr(record, "traceId", None) or get_trace_id()
        return f"{base} traceId={trace_id}" if trace_id else base


def configure_logging(level: str = "INFO", fmt: str = "json") -> None:
    """幂等配置根 logger：重复调用不会叠加 handler。"""
    root = logging.getLogger()
    if getattr(root, "_compliance_configured", False):
        return
    handler = logging.StreamHandler(stream=sys.stdout)
    if fmt == "text":
        handler.setFormatter(
            TextFormatter("%(asctime)s %(levelname)s %(name)s %(message)s")
        )
    else:
        handler.setFormatter(JsonFormatter())
    handler.addFilter(_TraceFilter())
    root.handlers = [handler]
    root.setLevel(level.upper())
    root._compliance_configured = True  # type: ignore[attr-defined]


def log_event(
    logger: logging.Logger,
    event: str,
    message: str | None = None,
    level: int = logging.INFO,
    **fields: object,
) -> None:
    """带事件名的结构化日志（traceId 由 filter 自动补齐）。"""
    logger.log(level, message or event, extra={"event": event, **fields})
