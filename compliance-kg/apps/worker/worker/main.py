"""异步任务执行器。

为什么是轮询而不是 Celery：
第一阶段只验证"长任务返回 202 + 状态机 + 租户不串"三件事，轮询实现依赖最少、可观测最直接；
接口层（JobStatus + JobQueue）已按队列语义抽象，后续替换为 Celery/Dramatiq 不影响 API。

用法：
    python -m worker.main                # 常驻轮询
    python -m worker.main --once         # 处理一个任务后退出（CI/自测用）
    python -m worker.main --max-jobs 3   # 处理 3 个任务后退出
"""

from __future__ import annotations

import argparse
import logging
import time
from typing import Any

from sqlalchemy.exc import OperationalError

from compliance_core.config import Settings, get_settings
from compliance_core.db import create_db_engine, create_session_factory
from compliance_core.enums import JobStatus
from compliance_core.graph import GraphStore, get_graph_store
from compliance_core.job_state import ensure_transition
from compliance_core.repositories import AuditLogRepository, JobQueue
from compliance_ingestion.objectstore import build_object_store

from worker.handlers import HANDLERS, JobContext

logger = logging.getLogger("worker")


def process_one(
    session_factory,
    graph: GraphStore,
    store=None,
) -> bool:
    """领取并处理一个任务；返回是否处理了任务。"""
    session = session_factory()
    try:
        queue = JobQueue(session)
        try:
            job = queue.claim_next()
        except OperationalError:
            # 开发/测试用的 SQLite 是单写者：并发写时靠 busy_timeout 等待，
            # 仍锁冲突则回滚并等下一轮轮询，不能让 Worker 进程直接退出。
            session.rollback()
            logger.warning("database busy while claiming job; retry after poll interval")
            return False
        if job is None:
            return False
        # 先提交 RUNNING，避免 Worker 崩溃时任务永远停留在 QUEUED 却已被占用
        session.commit()

        tenant_id = job.tenant_id
        job_id = job.id
        AuditLogRepository(session, tenant_id).record(
            action="job.started",
            object_type="Job",
            object_id=job_id,
            detail={"jobType": job.job_type, "attempt": job.attempts},
        )
        logger.info(
            "job started job_id=%s tenant_id=%s job_type=%s", job_id, tenant_id, job.job_type
        )

        handler = HANDLERS.get(job.job_type)
        current = JobStatus(job.status)
        if handler is None:
            ensure_transition(current, JobStatus.FAILED)
            job.error_message = f"未注册的任务类型: {job.job_type}"
            job.mark_finished(JobStatus.FAILED)
            logger.warning("job failed (no handler) job_id=%s job_type=%s", job_id, job.job_type)
        else:
            try:
                result = handler(JobContext(session=session, job=job, graph=graph, store=store))
            except Exception as exc:  # 单任务失败不影响 Worker 与其他租户任务
                ensure_transition(current, JobStatus.FAILED)
                job.error_message = f"{type(exc).__name__}: {exc}"
                job.mark_finished(JobStatus.FAILED)
                logger.exception("job failed job_id=%s tenant_id=%s", job_id, tenant_id)
            else:
                ensure_transition(current, JobStatus.SUCCEEDED)
                job.mark_finished(JobStatus.SUCCEEDED, result)
                logger.info("job succeeded job_id=%s tenant_id=%s", job_id, tenant_id)

        AuditLogRepository(session, tenant_id).record(
            action="job.finished",
            object_type="Job",
            object_id=job_id,
            detail={
                "jobType": job.job_type,
                "status": job.status,
                "error": job.error_message,
            },
        )
        session.commit()
        return True
    except OperationalError:
        session.rollback()
        logger.warning("database busy while processing job; retry after poll interval")
        return False
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def run(
    settings: Settings,
    *,
    once: bool = False,
    max_jobs: int | None = None,
    poll_interval: float | None = None,
) -> int:
    engine = create_db_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    graph = get_graph_store(settings)
    store = build_object_store(settings)
    interval = poll_interval if poll_interval is not None else settings.worker_poll_interval
    processed = 0
    logger.info(
        "worker started database=%s graph=%s poll_interval=%s",
        settings.database_url,
        graph.name,
        interval,
    )
    try:
        while True:
            worked = process_one(session_factory, graph, store)
            if worked:
                processed += 1
                if max_jobs is not None and processed >= max_jobs:
                    logger.info("worker reached max_jobs=%s, exiting", max_jobs)
                    return processed
            if once:
                return processed
            if not worked:
                time.sleep(interval)
    except KeyboardInterrupt:  # pragma: no cover
        logger.info("worker interrupted, processed=%s", processed)
        return processed
    finally:
        graph.close()
        engine.dispose()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="worker", description="compliance-kg 异步任务执行器")
    parser.add_argument("--once", action="store_true", help="最多处理一个任务后退出")
    parser.add_argument("--max-jobs", type=int, default=None, help="处理指定数量的任务后退出")
    parser.add_argument("--poll-interval", type=float, default=None, help="空闲轮询间隔（秒）")
    parser.add_argument("--log-level", default="INFO")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    settings: Settings = get_settings()
    processed = run(
        settings,
        once=args.once,
        max_jobs=args.max_jobs,
        poll_interval=args.poll_interval,
    )
    logger.info("worker stopped, processed=%s", processed)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
