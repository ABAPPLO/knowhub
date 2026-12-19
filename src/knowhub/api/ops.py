"""运维端点（FR-9.1 / FR-9.3）：healthz / readyz 免鉴权；/metrics admin。"""

from __future__ import annotations

import time

from fastapi import APIRouter, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text

from ..app.deps import AdminDep, ContainerDep

router = APIRouter(tags=["ops"])


@router.get("/healthz", summary="存活探针（liveness，免鉴权）")
async def healthz():
    return {"status": "ok"}


@router.get("/readyz", summary="就绪探针（readiness；依赖存储不可达 → 503）")
async def readyz(request: Request):
    app_ready = getattr(request.app.state, "ready", False)
    if not app_ready:
        return Response(
            content='{"code":"NOT_READY","message":"服务尚未完成启动自举"}',
            status_code=503,
            media_type="application/json",
        )
    try:
        container = request.app.state.container
        async with container.session_factory() as session:
            await session.execute(text("SELECT 1"))
    except Exception as exc:
        request.app.state.logger.warning("readiness check failed: %s", exc)
        return Response(
            content='{"code":"DEPENDENCY_UNAVAILABLE","message":"依赖存储不可达"}',
            status_code=503,
            media_type="application/json",
        )
    return {"status": "ready"}


@router.get("/metrics", summary="Prometheus 指标（QPS / 延迟分布 / 任务积压；admin）")
async def metrics(principal: AdminDep):
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
