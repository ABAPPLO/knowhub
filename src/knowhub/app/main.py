"""应用工厂 + lifespan（design.md §11.3 自举顺序）+ 观测中间件 + MCP 挂载。

自举：连接 PG → 迁移 → 内置本体种子 → bootstrap admin Key → 任务恢复 → worker → 就绪。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ..adapters.relational.repos import TasksRepo
from ..core.errors import AppError, register_error_handlers
from ..core.ids import new_request_id
from ..core.logging import redact, setup_logging
from ..core.metrics import HTTP_REQUEST_DURATION_SECONDS, HTTP_REQUESTS_TOTAL
from ..mcp.server import build_mcp_server
from ..migrations.runner import run_migrations
from ..pipeline.worker import Worker
from .config import Settings, get_settings
from .deps import create_container

logger = logging.getLogger("knowhub.app")


class ObservabilityMiddleware:
    """request_id（X-Request-ID 透传/生成）+ 结构化访问日志 + QPS/延迟 metrics。

    纯 ASGI 实现：不缓冲响应体，SSE（MCP streamable HTTP）不受影响。
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = MutableHeaders(scope=scope)
        request_id = headers.get("X-Request-ID") or new_request_id()
        scope.setdefault("state", {})["request_id"] = request_id
        path_template: str | None = None
        status_box: list[int] = [500]
        started = time.perf_counter()

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                status_box[0] = message["status"]
                MutableHeaders(scope=message).append("X-Request-ID", request_id)
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            route = scope.get("route")
            if route is not None and getattr(route, "path", None):
                path_template = route.path
            method = scope.get("method", "?")
            path = scope.get("path", "?")
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            # 未匹配路由不得以原始路径作标签（无界基数可被匿名注入，评审 M1）——固定为 unmatched
            label_path = path_template or "unmatched"
            if not path.startswith("/metrics"):
                HTTP_REQUESTS_TOTAL.labels(method=method, path=label_path, status=status_box[0]).inc()
                HTTP_REQUEST_DURATION_SECONDS.labels(method=method, path=label_path).observe(duration_ms / 1000)
            if path not in ("/healthz",):
                logger.info(
                    "%s %s -> %s",
                    method,
                    path,
                    status_box[0],
                    extra={
                        "request_id": request_id,
                        "method": method,
                        "path": path,
                        "status": status_box[0],
                        "duration_ms": duration_ms,
                    },
                )


class McpAuthMiddleware:
    """/mcp 与 REST 同一鉴权体系（FR-8.2）：X-API-Key 任一角色可用（工具集只读）。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope.get("path", "").startswith("/mcp"):
            await self.app(scope, receive, send)
            return
        app = scope.get("app")
        container = getattr(app.state, "container", None) if app is not None else None
        if container is None:
            await self.app(scope, receive, send)
            return
        headers = MutableHeaders(scope=scope)
        provided = headers.get("X-API-Key")

        async def send_error(code: str, message: str, status: int) -> None:
            await _send_json_error(scope, send, status, code, message)

        try:
            async with container.session_factory() as session:
                principal = await container.auth.authenticate(session, provided)
            scope.setdefault("state", {})["principal"] = principal
        except AppError as exc:
            await send_error(exc.code, exc.message, exc.status_code)
            return
        await self.app(scope, receive, send)


async def _send_json_error(scope: Scope, send: Send, status: int, code: str, message: str) -> None:
    """统一错误 JSON（FR-7.2）：{code, message, request_id}，供中间件层直接产出。"""
    import json as _json

    state = scope.setdefault("state", {})
    body = _json.dumps(
        {"code": code, "message": message, "request_id": state.get("request_id")},
        ensure_ascii=False,
    ).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json")],
        }
    )
    await send({"type": "http.response.body", "body": body})


class UnmatchedPathGuard:
    """根挂载 MCP 的兜底包装（评审 M2 修复）：非 /mcp 路径不落入 MCP ASGI。

    未匹配路由（含 /api/v1 下不存在路径、方法不匹配）此前落到根挂载的 MCP ASGI，
    返回纯文本 404，绕过统一错误结构与鉴权。此处统一：先过 X-API-Key 鉴权
    （NFR-S1，与 REST 同一依赖），再返回统一 JSON 404（FR-7.2，code=NOT_FOUND）。
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("path", "").startswith("/mcp"):
            await self.app(scope, receive, send)
            return
        app = scope.get("app")
        container = getattr(app.state, "container", None) if app is not None else None
        if container is not None:
            provided = MutableHeaders(scope=scope).get("X-API-Key")
            try:
                async with container.session_factory() as session:
                    await container.auth.authenticate(session, provided)
            except AppError as exc:
                await _send_json_error(scope, send, exc.status_code, exc.code, exc.message)
                return
        await _send_json_error(
            scope, send, 404, "NOT_FOUND", f"路径不存在：{scope.get('path', '')}"
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings: Settings = app.state.settings
    engine = app.state.engine
    # 1. 迁移（首次启动自动建库建表 + 扩展 + 索引）
    await run_migrations(engine, settings.embedding_dimension)
    # 2. 内置本体种子（幂等）
    async with app.state.container.session_factory() as session:
        async with session.begin():
            seeded = await app.state.container.ontology.seed_builtin(session)
        logger.info("builtin ontology seeded: %s", seeded)
    # 3. bootstrap admin Key（一次性）
    async with app.state.container.session_factory() as session:
        async with session.begin():
            created = await app.state.container.auth.bootstrap_admin(session, settings.knowhub_admin_api_key)
        if created:
            logger.info("bootstrap admin key created (id=%s)；可吊销轮换", created)
        elif not settings.knowhub_admin_api_key:
            logger.warning("未配置 KNOWHUB_ADMIN_API_KEY 且无 active admin Key——Key 管理接口不可用")
    # 4. 任务恢复（NFR-R2）：在跑态 → pending / failed；文档回 pending
    async with app.state.container.session_factory() as session:
        async with session.begin():
            recovered = await TasksRepo().recover_inflight(session)
            await session.execute(
                text("UPDATE documents SET status='pending' WHERE status IN ('parsing','chunking','embedding')")
            )
        if recovered["reset_pending"] or recovered["marked_failed"]:
            logger.info("task recovery: %s", recovered)
    # 5. worker + MCP session manager
    worker = Worker(
        app.state.container.session_factory,
        settings,
        app.state.container.embedding_client,
        app.state.container.extraction_client,
        app.state.container.vector_store,
    )
    worker_task = asyncio.create_task(worker.run(), name="knowhub-worker")
    app.state.worker = worker
    mcp_asgi = app.state.mcp_asgi
    exit_stack = contextlib.AsyncExitStack()
    try:
        await exit_stack.enter_async_context(mcp_asgi.router.lifespan_context(mcp_asgi))
        app.state.ready = True
        logger.info(
            "knowhub ready (db=%s, embedding=%s, extraction=%s, hybrid=%s, rerank=%s)",
            redact(settings.knowhub_database_url),
            "configured" if settings.embedding_configured else "NOT-CONFIGURED",
            "configured" if settings.extraction_configured else "NOT-CONFIGURED",
            settings.hybrid_search_enabled,
            bool(settings.rerank_base_url),
        )
        yield
    finally:
        app.state.ready = False
        worker.stop()
        worker_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await worker_task
        await exit_stack.aclose()
        await app.state.engine.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    setup_logging(settings.knowhub_log_level)

    engine = create_async_engine(
        settings.knowhub_database_url,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=10,
    )
    container = create_container(settings, engine)
    mcp = build_mcp_server(container)
    mcp_asgi = mcp.streamable_http_app()

    app = FastAPI(
        title="knowhub 知识层 API",
        description=(
            "集团知识库平台知识层：文档 RAG、本体与知识图谱、流程知识。"
            "鉴权：X-API-Key（reader/curator/admin）；错误结构：{code, message, request_id, details?}；"
            "分页：page/size（size ≤ 100）。MCP 端点：/mcp（Streamable HTTP，同一鉴权）。"
        ),
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.container = container
    app.state.mcp_asgi = mcp_asgi
    app.state.ready = False
    app.state.logger = logger

    register_error_handlers(app)

    from ..api import documents, extraction, graph, ontology, ops, processes, search, tasks

    app.include_router(ops.router)
    app.include_router(documents.router)
    app.include_router(search.router)
    app.include_router(ontology.router)
    app.include_router(graph.router)
    app.include_router(extraction.router)
    app.include_router(processes.router)
    app.include_router(tasks.router)

    # MCP：Streamable HTTP 挂载 /mcp（根挂载，FastAPI 路由先匹配；D-MCP 传输）。
    # 非 /mcp 的未匹配路径由 UnmatchedPathGuard 统一走鉴权 + JSON 404（评审 M2）。
    app.mount("/", UnmatchedPathGuard(mcp_asgi))

    app.add_middleware(McpAuthMiddleware)
    app.add_middleware(ObservabilityMiddleware)
    return app


app = None


def get_app() -> FastAPI:
    global app
    if app is None:
        app = create_app()
    return app


def main() -> None:  # `python -m knowhub.app.main`
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "knowhub.app.main:get_app_factory",
        factory=True,
        host="0.0.0.0",
        port=settings.knowhub_port,
        log_config=None,
    )


def get_app_factory() -> FastAPI:
    return create_app()


if __name__ == "__main__":
    main()
