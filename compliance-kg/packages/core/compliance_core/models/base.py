"""ORM 基础：声明基类、时间戳与 JSON 列类型。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import DateTime, JSON
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    """统一使用带时区的 UTC 时间，避免跨库（PG/SQLite）时区语义不一致。"""
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """所有正本模型的声明基类。"""

    type_annotation_map = {
        dict[str, Any]: JSON,
        list[Any]: JSON,
    }


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
