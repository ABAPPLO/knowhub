"""FR-9.3 metrics：QPS Counter（按端点标签）、延迟 Histogram（桶 ≤2.5s）、任务积压 Gauge（按状态）。"""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

HTTP_REQUESTS_TOTAL = Counter(
    "knowhub_http_requests_total",
    "HTTP 请求计数（QPS 来源）",
    ["method", "path", "status"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "knowhub_http_request_duration_seconds",
    "HTTP 请求延迟分布（秒）",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)

TASKS_BACKLOG = Gauge(
    "knowhub_tasks_backlog",
    "异步任务积压计数（按状态）",
    ["type", "status"],
)
