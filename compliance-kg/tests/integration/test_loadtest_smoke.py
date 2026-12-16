"""压测脚本冒烟测试：真实启动 uvicorn（本机端口）并跑小规模负载。

只验证脚本可运行、输出结构完整（分位数/错误率/任务入队），
真实 100 并发复核 + 20 并发解析的结果见 docs/acceptance/final.md。
"""

from __future__ import annotations

import importlib.util
import json
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from compliance_core.config import REPO_ROOT


def _free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def _load_script():
    import sys

    path = REPO_ROOT / "scripts" / "loadtest_task7.py"
    spec = importlib.util.spec_from_file_location("loadtest_task7", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.usefixtures("session_factory")
def test_loadtest_script_smoke(session_factory, tmp_path: Path):
    from app.main import create_app

    port = _free_port()
    config = uvicorn.Config(
        create_app(), host="127.0.0.1", port=port, log_level="warning", lifespan="on"
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    assert server.started, "uvicorn 未在 15 秒内启动"

    try:
        script = _load_script()
        out = tmp_path / "loadtest.json"
        code = script.main(
            [
                "--base-url",
                f"http://127.0.0.1:{port}",
                "--review-requests",
                "4",
                "--review-concurrency",
                "2",
                "--parse-requests",
                "2",
                "--parse-concurrency",
                "2",
                "--no-wait-jobs",
                "--json-out",
                str(out),
            ]
        )
        assert code == 0
        report = json.loads(out.read_text(encoding="utf-8"))
        review = report["workloads"]["review"]
        parse = report["workloads"]["parse"]
        assert review["completed"] == 4
        assert review["errorRate"] == 0
        assert review["p50Ms"] is not None and review["p95Ms"] is not None
        assert parse["completed"] == 2
        assert parse["jobsEnqueued"] == 2
        assert report["environment"]["healthz"]["status"] == 200
        assert report["config"]["reviewConcurrency"] == 2
    finally:
        server.should_exit = True
        thread.join(timeout=15)
