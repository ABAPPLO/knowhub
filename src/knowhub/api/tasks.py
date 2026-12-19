"""任务与 API Key 管理端点（FR-9.2 / FR-9.4）。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..app.deps import AdminDep, ContainerDep, CuratorDep, PageDep, SessionDep

router = APIRouter(prefix="/api/v1", tags=["ops"])


def _task_dict(t) -> dict:
    return {
        "id": t.id,
        "type": t.type,
        "document_id": t.document_id,
        "status": t.status,
        "attempts": t.attempts,
        "max_attempts": t.max_attempts,
        "error": t.error,
        "requested_at": t.requested_at,
        "started_at": t.started_at,
        "finished_at": t.finished_at,
        "duration_ms": t.duration_ms,
    }


@router.get("/tasks", summary="异步任务列表（按类型/状态过滤，含耗时与错误，FR-9.2）")
async def list_tasks(
    session: SessionDep,
    container: ContainerDep,
    principal: CuratorDep,
    paging: PageDep,
    type: str | None = None,
    status: str | None = None,
):
    items, total = await container.tasks_repo.list(
        session, type=type, status=status, offset=paging.offset, limit=paging.size
    )
    return {"items": [_task_dict(t) for t in items], "page": paging.page, "size": paging.size, "total": total}


class ApiKeyCreate(BaseModel):
    role: str = Field(description="admin / curator / reader")


@router.post("/api-keys", status_code=201, summary="创建 API Key（完整 Key 仅此一次回显）")
async def create_api_key(
    payload: ApiKeyCreate, session: SessionDep, container: ContainerDep, principal: AdminDep
):
    return await container.auth.create_key(session, payload.role)


@router.get("/api-keys", summary="Key 列表（只显 prefix+role+status+last_used_at）")
async def list_api_keys(
    session: SessionDep, container: ContainerDep, principal: AdminDep, paging: PageDep
):
    items, total = await container.auth.list_keys(session, offset=paging.offset, limit=paging.size)
    return {"items": items, "page": paging.page, "size": paging.size, "total": total}


@router.delete("/api-keys/{key_id}", summary="吊销 API Key")
async def revoke_api_key(
    key_id: str, session: SessionDep, container: ContainerDep, principal: AdminDep
):
    return await container.auth.revoke_key(session, key_id)
