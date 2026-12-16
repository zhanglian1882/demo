"""数据库连接与会话管理。

PostgreSQL 16 是业务正本（见 infra/compose）。为了让单元测试与本地无 Docker
环境仍可跑通，这里对 SQLite 只做驱动层兼容，不改变 ORM 语义；正式环境一律走 PG。
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool


def is_sqlite(url: str) -> bool:
    return url.startswith("sqlite")


def _apply_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
    """开发/测试用 SQLite 的并发缓解：WAL + 忙等待。

    生产正本是 PostgreSQL 16。SQLite 只有一个写者，默认的"读事务升级为写事务"
    在并发下仍可能返回 database is locked；这里只做 WAL 与 busy_timeout 缓解，
    不能替代 PostgreSQL 的并发能力（压测瓶颈已在验收文档如实记录）。
    """
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=15000")
        cursor.execute("PRAGMA synchronous=NORMAL")
    finally:
        cursor.close()


def create_db_engine(url: str, *, echo: bool = False) -> Engine:
    kwargs: dict = {"echo": echo, "future": True, "pool_pre_ping": True}
    if is_sqlite(url):
        kwargs["connect_args"] = {"check_same_thread": False}
        if ":memory:" in url:
            kwargs["poolclass"] = StaticPool
    engine = create_engine(url, **kwargs)
    if is_sqlite(url) and ":memory:" not in url:
        event.listen(engine, "connect", _apply_sqlite_pragmas)
    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False, autoflush=False, future=True)


@contextmanager
def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    """事务边界：正常提交，异常回滚。"""
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_database(engine: Engine) -> tuple[bool, str]:
    """健康检查：返回 (是否可用, 说明)。"""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, "ok"
    except Exception as exc:  # pragma: no cover - 依赖外部服务
        return False, f"{type(exc).__name__}: {exc}"
