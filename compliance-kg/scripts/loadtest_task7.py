#!/usr/bin/env python3
"""Task 7 压测脚本：100 并发复核查询 + 20 并发解析（可复现）。

设计原则：
- 只依赖脚本所在仓库的依赖（httpx + python-docx），不引入额外压测框架；
- 自动引导租户/项目/文档，任何环境都能一键复现；
- 复核查询：`GET /v1/projects/{id}/review/items`，并发数、请求数可配；
- 解析：并发生成内容互不相同的 DOCX 并上传，触发 `ingestion.pipeline` 任务；
  默认等待任务终态并记录端到端耗时；`--no-wait-jobs` 时只统计提交延迟；
- 输出 p50/p95/p99、错误率、环境信息与是否达标；不伪造达标。

用法（header 开发模式）：
    python scripts/loadtest_task7.py --base-url http://127.0.0.1:8000 \
        --review-requests 100 --review-concurrency 100 \
        --parse-requests 20 --parse-concurrency 20 \
        --json-out var/loadtest-task7.json

token 认证模式追加：`--token <JWT>`（此时忽略 X-Tenant-Id 引导，改用租户参数）。
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import platform
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import httpx

TERMINAL_JOB_STATUS = {"SUCCEEDED", "FAILED", "CANCELLED"}


def percentile(values: list[float], ratio: float) -> float | None:
    """最近秩百分位（nearest-rank），空样本返回 None。"""
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(round(ratio * (len(ordered) - 1)))))
    return round(ordered[index], 3)


@dataclass
class Workload:
    name: str
    concurrency: int
    requests: int
    latencies: list[float] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    def record(self, elapsed_ms: float, error: dict[str, Any] | None = None) -> None:
        self.latencies.append(elapsed_ms)
        if error is not None:
            self.errors.append(error)

    def summary(self) -> dict[str, Any]:
        count = len(self.latencies)
        error_rate = (len(self.errors) / count) if count else 0.0
        return {
            "requests": self.requests,
            "completed": count,
            "concurrency": self.concurrency,
            "errorCount": len(self.errors),
            "errorRate": round(error_rate, 4),
            "p50Ms": percentile(self.latencies, 0.50),
            "p95Ms": percentile(self.latencies, 0.95),
            "p99Ms": percentile(self.latencies, 0.99),
            "maxMs": round(max(self.latencies), 3) if self.latencies else None,
            "errors": self.errors[:5],
            **self.extra,
        }


def _headers(token: str | None, tenant_id: str | None, actor: str = "loadtest") -> dict[str, str]:
    headers: dict[str, str] = {"X-Actor-Id": actor}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if tenant_id:
        headers["X-Tenant-Id"] = tenant_id
    return headers


def _slug(prefix: str) -> str:
    return f"{prefix}-{datetime.now(timezone.utc).strftime('%m%d%H%M%S')}-{uuid.uuid4().hex[:4]}"


async def bootstrap(
    client: httpx.AsyncClient, token: str | None, tenant_id: str | None
) -> tuple[str, str]:
    """确保存在租户与项目；返回 (tenantId, projectId)。"""
    if tenant_id:
        tenant = tenant_id
    else:
        slug = _slug("loadtest")
        response = await client.post(
            "/v1/tenants",
            json={"name": f"压测租户 {slug}", "slug": slug},
            headers=_headers(token, None),
        )
        response.raise_for_status()
        tenant = response.json()["id"]
    response = await client.post(
        "/v1/projects",
        json={"name": "压测项目", "code": _slug("LOAD")[:32], "description": "Task 7 压测自动创建"},
        headers=_headers(token, tenant),
    )
    response.raise_for_status()
    return tenant, response.json()["id"]


def make_docx(index: int) -> bytes:
    """生成内容互不相同的 DOCX，避免同租户 SHA-256 去重。"""
    from docx import Document

    document = Document()
    document.add_heading(f"压测样例文件 {index}", level=1)
    document.add_paragraph(f"第一条 本文件用于 Task 7 压测，序号 {uuid.uuid4().hex[:8]}。")
    document.add_paragraph(f"第二条 采购金额 {1000 + index} 元，需履行审批程序。")
    document.add_paragraph("第三条 本条款仅用于解析性能测试，不构成真实制度。")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


async def review_workload(
    client: httpx.AsyncClient,
    *,
    token: str | None,
    tenant_id: str,
    project_id: str,
    requests: int,
    concurrency: int,
) -> Workload:
    workload = Workload("review", concurrency=concurrency, requests=requests)
    semaphore = asyncio.Semaphore(concurrency)
    url = f"/v1/projects/{project_id}/review/items?limit=20"

    async def one(index: int) -> None:
        async with semaphore:
            started = time.perf_counter()
            error: dict[str, Any] | None = None
            try:
                response = await client.get(url, headers=_headers(token, tenant_id))
                if response.status_code != 200:
                    error = {"index": index, "status": response.status_code, "body": response.text[:200]}
            except Exception as exc:  # noqa: BLE001 - 压测记录所有异常
                error = {"index": index, "exception": f"{type(exc).__name__}: {exc}"}
            workload.record((time.perf_counter() - started) * 1000, error)

    await asyncio.gather(*(one(index) for index in range(requests)))
    return workload


async def parse_workload(
    client: httpx.AsyncClient,
    *,
    token: str | None,
    tenant_id: str,
    project_id: str,
    requests: int,
    concurrency: int,
    wait_jobs: bool,
    job_timeout: float,
) -> Workload:
    workload = Workload("parse", concurrency=concurrency, requests=requests)
    semaphore = asyncio.Semaphore(concurrency)
    jobs: list[tuple[str, float]] = []
    lock = asyncio.Lock()

    async def one(index: int) -> None:
        async with semaphore:
            started = time.perf_counter()
            error: dict[str, Any] | None = None
            try:
                files = {
                    "file": (
                        f"loadtest-{index}.docx",
                        make_docx(index),
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                }
                response = await client.post(
                    f"/v1/projects/{project_id}/documents",
                    files=files,
                    data={"docType": "POLICY", "title": f"压测文档 {index}"},
                    headers=_headers(token, tenant_id),
                )
                if response.status_code not in (200, 202):
                    error = {"index": index, "status": response.status_code, "body": response.text[:200]}
                else:
                    payload = response.json()
                    job_id = payload.get("jobId")
                    if job_id:
                        async with lock:
                            jobs.append((job_id, time.perf_counter()))
            except Exception as exc:  # noqa: BLE001
                error = {"index": index, "exception": f"{type(exc).__name__}: {exc}"}
            workload.record((time.perf_counter() - started) * 1000, error)

    await asyncio.gather(*(one(index) for index in range(requests)))

    if not wait_jobs:
        workload.extra["jobsEnqueued"] = len(jobs)
        workload.extra["jobWait"] = "skipped"
        return workload

    completions: list[float] = []
    failures: list[dict[str, Any]] = []
    deadline = time.perf_counter() + job_timeout
    pending = dict(jobs)
    while pending and time.perf_counter() < deadline:
        for job_id in list(pending):
            enqueued = pending[job_id]
            try:
                response = await client.get(
                    f"/v1/jobs/{job_id}", headers=_headers(token, tenant_id)
                )
            except Exception as exc:  # noqa: BLE001
                failures.append({"jobId": job_id, "exception": str(exc)})
                pending.pop(job_id, None)
                continue
            if response.status_code != 200:
                failures.append({"jobId": job_id, "status": response.status_code})
                pending.pop(job_id, None)
                continue
            body = response.json()
            if body.get("status") in TERMINAL_JOB_STATUS:
                completions.append((time.perf_counter() - enqueued) * 1000)
                if body.get("status") != "SUCCEEDED":
                    failures.append(
                        {"jobId": job_id, "status": body.get("status"), "error": body.get("errorMessage")}
                    )
                pending.pop(job_id, None)
        if pending:
            await asyncio.sleep(0.5)
    workload.extra["jobsEnqueued"] = len(jobs)
    workload.extra["jobsCompleted"] = len(completions)
    workload.extra["jobsUnfinished"] = len(pending)
    workload.extra["jobFailures"] = len(failures)
    workload.extra["jobCompletionP50Ms"] = percentile(completions, 0.50)
    workload.extra["jobCompletionP95Ms"] = percentile(completions, 0.95)
    workload.extra["jobCompletionP99Ms"] = percentile(completions, 0.99)
    workload.extra["jobErrors"] = failures[:5]
    workload.errors.extend(failures)
    return workload


async def collect_environment(client: httpx.AsyncClient) -> dict[str, Any]:
    environment: dict[str, Any] = {
        "capturedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "cpuCount": os.cpu_count(),
        "pid": os.getpid(),
    }
    for path, key in (("/healthz", "healthz"), ("/readyz", "readyz"), ("/v1/graph/health", "graph")):
        try:
            response = await client.get(path)
            environment[key] = {"status": response.status_code, "body": response.json()}
        except Exception as exc:  # noqa: BLE001
            environment[key] = {"status": None, "error": str(exc)}
    return environment


async def run(args: argparse.Namespace) -> dict[str, Any]:
    timeout = httpx.Timeout(args.timeout)
    limits = httpx.Limits(max_connections=max(args.review_concurrency, args.parse_concurrency) * 2)
    async with httpx.AsyncClient(base_url=args.base_url.rstrip("/"), timeout=timeout, limits=limits) as client:
        environment = await collect_environment(client)
        tenant_id, project_id = await bootstrap(client, args.token, args.tenant_id)
        review = await review_workload(
            client,
            token=args.token,
            tenant_id=tenant_id,
            project_id=project_id,
            requests=args.review_requests,
            concurrency=args.review_concurrency,
        )
        parse = await parse_workload(
            client,
            token=args.token,
            tenant_id=tenant_id,
            project_id=project_id,
            requests=args.parse_requests,
            concurrency=args.parse_concurrency,
            wait_jobs=not args.no_wait_jobs,
            job_timeout=args.job_timeout,
        )
    targets = {
        "reviewConcurrency": args.review_concurrency,
        "parseConcurrency": args.parse_concurrency,
        "maxErrorRate": 0.01,
    }
    met = review.summary()["errorRate"] <= targets["maxErrorRate"] and parse.summary()[
        "errorRate"
    ] <= targets["maxErrorRate"]
    return {
        "environment": environment,
        "config": {
            "baseUrl": args.base_url,
            "reviewRequests": args.review_requests,
            "reviewConcurrency": args.review_concurrency,
            "parseRequests": args.parse_requests,
            "parseConcurrency": args.parse_concurrency,
            "waitJobs": not args.no_wait_jobs,
            "tenantId": tenant_id,
            "projectId": project_id,
        },
        "workloads": {"review": review.summary(), "parse": parse.summary()},
        "targets": targets,
        "met": met,
        "note": "并发目标已按配置发起；延迟与错误率为真实观测值，未达标时不修饰。",
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Task 7 压测：复核查询 + 解析")
    parser.add_argument("--base-url", default=os.environ.get("LOADTEST_BASE_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--token", default=os.environ.get("LOADTEST_TOKEN"))
    parser.add_argument("--tenant-id", default=os.environ.get("LOADTEST_TENANT_ID"))
    parser.add_argument("--review-requests", type=int, default=100)
    parser.add_argument("--review-concurrency", type=int, default=100)
    parser.add_argument("--parse-requests", type=int, default=20)
    parser.add_argument("--parse-concurrency", type=int, default=20)
    parser.add_argument("--timeout", type=float, default=60.0, help="单个请求超时（秒）")
    parser.add_argument("--job-timeout", type=float, default=300.0, help="等待解析任务的总时长（秒）")
    parser.add_argument("--no-wait-jobs", action="store_true", help="只测解析提交延迟，不等任务终态")
    parser.add_argument("--json-out", default=None)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report = asyncio.run(run(args))
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as handle:
            handle.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
