"""极简 Prometheus 指标注册表（不引入 prometheus_client 依赖）。

支持 counter / gauge / histogram 三类，输出标准文本 exposition 格式。
HTTP 指标在进程内累计；任务队列、引用校验拒绝、导出失败、解析耗时等从数据库
实时聚合后在 `/metrics` 抓取时写入 gauge/histogram（跨进程也能看到真实值）。
"""

from __future__ import annotations

import math
import threading
from collections import defaultdict
from typing import Iterable, Mapping

DEFAULT_BUCKETS: tuple[float, ...] = (
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    10.0,
)

_HELP: dict[str, str] = {
    "http_requests_total": "HTTP 请求总数（按方法/路由/状态码）",
    "http_request_duration_seconds": "HTTP 请求耗时（秒）",
    "http_request_errors_total": "HTTP 4xx/5xx 响应总数",
    "job_queue_depth": "任务队列深度（按状态）",
    "job_failures_total": "失败任务累计数",
    "parse_duration_seconds": "文档解析耗时（秒）",
    "graph_write_failures_total": "图谱投影失败累计数",
    "citation_rejected_total": "引用校验拒绝累计数",
    "report_export_failures_total": "报告导出失败累计数",
    "graph_available": "图存储可用性（1=可用，0=不可用）",
    "database_available": "数据库可用性（1=可用，0=不可用）",
    "screening_runs_total": "双引擎筛查运行数（按状态）",
    "screening_runs_current": "当前双引擎筛查运行数（按状态）",
}

LabelKey = tuple[tuple[str, str], ...]


def _label_key(labels: Mapping[str, object] | None) -> LabelKey:
    if not labels:
        return ()
    return tuple(sorted((str(key), str(value)) for key, value in labels.items()))


def _format_labels(key: LabelKey, extra: tuple[tuple[str, str], ...] = ()) -> str:
    items = key + extra
    if not items:
        return ""
    body = ",".join(f'{name}="{_escape(value)}"' for name, value in items)
    return "{" + body + "}"


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


class MetricRegistry:
    def __init__(self, buckets: Iterable[float] = DEFAULT_BUCKETS) -> None:
        self.buckets = tuple(buckets)
        self._lock = threading.RLock()
        self._counters: dict[tuple[str, LabelKey], float] = defaultdict(float)
        self._gauges: dict[tuple[str, LabelKey], float] = {}
        self._hist: dict[tuple[str, LabelKey], dict[str, object]] = {}

    # ---- 写入 ----
    def inc_counter(
        self, name: str, labels: Mapping[str, object] | None = None, value: float = 1.0
    ) -> None:
        key = (name, _label_key(labels))
        with self._lock:
            self._counters[key] += value

    def set_gauge(
        self, name: str, value: float, labels: Mapping[str, object] | None = None
    ) -> None:
        with self._lock:
            self._gauges[(name, _label_key(labels))] = float(value)

    def observe(
        self,
        name: str,
        value: float,
        labels: Mapping[str, object] | None = None,
        buckets: Iterable[float] | None = None,
    ) -> None:
        bounds = tuple(buckets or self.buckets)
        key = (name, _label_key(labels))
        with self._lock:
            state = self._hist.get(key)
            if state is None:
                state = {
                    "counts": [0 for _ in range(len(bounds))],
                    "sum": 0.0,
                    "count": 0,
                    "buckets": bounds,
                }
                self._hist[key] = state
            counts = state["counts"]
            for index, bound in enumerate(bounds):
                if value <= bound:
                    counts[index] += 1  # type: ignore[index]
            state["sum"] += float(value)  # type: ignore[operator]
            state["count"] += 1  # type: ignore[operator]

    def replace_histogram(
        self,
        name: str,
        values: Iterable[float],
        labels: Mapping[str, object] | None = None,
        buckets: Iterable[float] | None = None,
    ) -> None:
        """用一批观测值整体替换直方图（用于从数据库聚合跨进程指标）。"""
        bounds = tuple(buckets or self.buckets)
        samples = [float(value) for value in values]
        counts = [sum(1 for item in samples if item <= bound) for bound in bounds]
        with self._lock:
            self._hist[(name, _label_key(labels))] = {
                "counts": counts,
                "sum": math.fsum(samples),
                "count": len(samples),
                "buckets": bounds,
            }

    # ---- 输出 ----
    def render(self) -> str:
        lines: list[str] = []
        with self._lock:
            counters = sorted(self._counters.items())
            gauges = sorted(self._gauges.items())
            hist = sorted(self._hist.items())
        emitted: set[str] = set()
        for (name, _), _value in counters:
            if name not in emitted:
                lines.extend(self._header(name, "counter"))
                emitted.add(name)
        for (name, key), value in counters:
            lines.append(f"{name}{_format_labels(key)} {_format_number(value)}")
        for (name, _), _value in gauges:
            if name not in emitted:
                lines.extend(self._header(name, "gauge"))
                emitted.add(name)
        for (name, key), value in gauges:
            lines.append(f"{name}{_format_labels(key)} {_format_number(value)}")
        for (name, _), _state in hist:
            if name not in emitted:
                lines.extend(self._header(name, "histogram"))
                emitted.add(name)
        for (name, key), state in hist:
            bounds = state["buckets"]
            counts = state["counts"]
            for index, bound in enumerate(bounds):  # type: ignore[assignment]
                lines.append(
                    f"{name}_bucket{_format_labels(key, (('le', _format_number(bound)),))} {counts[index]}"
                )
            lines.append(
                f"{name}_bucket{_format_labels(key, (('le', '+Inf'),))} {state['count']}"
            )
            lines.append(f"{name}_sum{_format_labels(key)} {_format_number(state['sum'])}")
            lines.append(f"{name}_count{_format_labels(key)} {state['count']}")
        return "\n".join(lines) + ("\n" if lines else "")

    @staticmethod
    def _header(name: str, kind: str) -> list[str]:
        help_text = _HELP.get(name, name)
        return [f"# HELP {name} {help_text}", f"# TYPE {name} {kind}"]


def _format_number(value: object) -> str:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):  # pragma: no cover - 防御
        return "0"
    if number.is_integer():
        return str(int(number))
    return f"{number:.9f}".rstrip("0").rstrip(".")


registry = MetricRegistry()


def reset_registry() -> None:
    """测试用：清空进程内累计值。"""
    global registry
    registry = MetricRegistry()
