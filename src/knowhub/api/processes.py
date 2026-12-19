"""流程端点（FR-6）：版本化创建（幂等键支持）、版本列表、详情、删除。"""

from __future__ import annotations

import json
from typing import Annotated

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field

from ..app.deps import ContainerDep, CuratorDep, PageDep, ReaderDep, SessionDep
from ..services.idempotency import fingerprint

router = APIRouter(prefix="/api/v1/processes", tags=["processes"])


class StepPayload(BaseModel):
    seq: int = Field(ge=1, description="步骤顺序（唯一）")
    name: str
    description: str | None = None
    params: dict = Field(default_factory=dict)
    document_ids: list[str] = Field(default_factory=list)
    entity_ids: list[str] = Field(default_factory=list)


class ProcessPayload(BaseModel):
    code: str = Field(min_length=1)
    name: str = Field(min_length=1)
    version: int | None = Field(None, description="不传则自动 max+1")
    description: str | None = None
    steps: list[StepPayload]


@router.post("", status_code=201, summary="创建流程（校验 seq 唯一与引用存在性）")
async def create_process(
    payload: ProcessPayload,
    session: SessionDep,
    container: ContainerDep,
    principal: CuratorDep,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
):
    fp = fingerprint("POST /api/v1/processes", payload.model_dump())
    replayed = await container.idempotency.check(session, idempotency_key, "POST /api/v1/processes", fp)
    if replayed is not None:
        return Response_replayed(replayed)
    result = await container.processes.create(
        session,
        code=payload.code,
        name=payload.name,
        version=payload.version,
        description=payload.description,
        steps=[s.model_dump() for s in payload.steps],
    )
    await container.idempotency.store(session, idempotency_key, "POST /api/v1/processes", fp, result)
    return result


def Response_replayed(body: dict):
    from fastapi.responses import Response

    return Response(
        content=json.dumps(body, ensure_ascii=False, default=str),
        media_type="application/json",
        status_code=201,
        headers={"Idempotency-Replayed": "true"},
    )


@router.get("", summary="流程版本列表（默认 latest 标注）")
async def list_processes(
    session: SessionDep,
    container: ContainerDep,
    principal: ReaderDep,
    paging: PageDep,
    code: str | None = None,
):
    if not code:
        from ..core.errors import AppError

        raise AppError(422, "VALIDATION_ERROR", "必须提供 ?code= 参数（按编码列出版本）")
    items, total = await container.processes.list_by_code(session, code, offset=paging.offset, limit=paging.size)
    return {"items": items, "page": paging.page, "size": paging.size, "total": total}


@router.get("/{process_id}", summary="流程详情（含步骤）")
async def get_process(
    process_id: str, session: SessionDep, container: ContainerDep, principal: ReaderDep
):
    return await container.processes.get(session, process_id)


@router.delete("/{process_id}", summary="删除流程（含全部版本中的一个版本）")
async def delete_process(
    process_id: str, session: SessionDep, container: ContainerDep, principal: CuratorDep
):
    return await container.processes.delete(session, process_id)
