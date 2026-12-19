"""抽取端点（FR-4）：触发、候选列表、确认入图、拒绝。"""

from __future__ import annotations

from fastapi import APIRouter

from ..app.deps import ContainerDep, CuratorDep, PageDep, SessionDep

router = APIRouter(prefix="/api/v1", tags=["extraction"])


@router.post("/documents/{document_id}/extraction", status_code=202, summary="触发抽取任务（文档需 ready）")
async def trigger_extraction(
    document_id: str, session: SessionDep, container: ContainerDep, principal: CuratorDep
):
    return await container.extraction.trigger(session, document_id)


@router.get("/extractions/{task_id}/candidates", summary="候选列表（按状态过滤）")
async def list_candidates(
    task_id: str,
    session: SessionDep,
    container: ContainerDep,
    principal: CuratorDep,
    paging: PageDep,
    status: str | None = None,
):
    items, total = await container.extraction.list_candidates(
        session, task_id, status=status, offset=paging.offset, limit=paging.size
    )
    return {"items": items, "page": paging.page, "size": paging.size, "total": total}


@router.post("/extractions/candidates/{candidate_id}/confirm", summary="确认候选入图（同类同名合并，AC-10）")
async def confirm_candidate(
    candidate_id: str, session: SessionDep, container: ContainerDep, principal: CuratorDep
):
    return await container.extraction.confirm(session, candidate_id)


@router.post("/extractions/candidates/{candidate_id}/reject", summary="拒绝候选（终态可查）")
async def reject_candidate(
    candidate_id: str, session: SessionDep, container: ContainerDep, principal: CuratorDep
):
    return await container.extraction.reject(session, candidate_id)
