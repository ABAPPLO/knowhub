"""检索端点（FR-2 / FR-6.3，R+ 全员）——REST 与 MCP 工具共用同一 services 层。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..adapters.vector.base import SearchFilters
from ..app.deps import ContainerDep, ReaderDep, SessionDep

router = APIRouter(prefix="/api/v1/search", tags=["search"])


class RagFilters(BaseModel):
    department: str | None = None
    tags: list[str] = Field(default_factory=list)
    business_type: str | None = None
    document_ids: list[str] = Field(default_factory=list)


class RagSearchRequest(BaseModel):
    query: str = Field(min_length=1, description="自然语言查询")
    top_k: int = Field(5, ge=1, le=50)
    filters: RagFilters | None = None


class ProcessSearchRequest(BaseModel):
    query: str = Field(min_length=1, description="流程名称/编码/步骤关键字")
    code: str | None = Field(None, description="限定流程编码")
    version: int | None = Field(None, description="限定版本（缺省=最新）")
    top_k: int = Field(5, ge=1, le=50)


@router.post("/rag", summary="RAG 语义检索（含元数据过滤；返回 chunk + 出处 + 文档元数据）")
async def rag_search(
    payload: RagSearchRequest, session: SessionDep, container: ContainerDep, principal: ReaderDep
):
    f = payload.filters or RagFilters()
    result = await container.search.rag_search(
        session,
        query=payload.query,
        top_k=payload.top_k,
        filters=SearchFilters(
            department=f.department,
            tags=f.tags,
            business_type=f.business_type,
            document_ids=f.document_ids,
        ),
    )
    return result


@router.post("/processes", summary="流程检索（步骤级命中定位）")
async def process_search(
    payload: ProcessSearchRequest, session: SessionDep, container: ContainerDep, principal: ReaderDep
):
    items = await container.processes.search(
        session,
        query=payload.query,
        code=payload.code,
        version=payload.version,
        top_k=payload.top_k,
    )
    return {"items": items}
