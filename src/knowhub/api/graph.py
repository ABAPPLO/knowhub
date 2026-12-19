"""图谱端点（FR-4.5 / FR-5）：批量导入、实体/边管理、k 跳邻居、路径、局部子图、实体检索。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from ..app.deps import ContainerDep, CuratorDep, PageDep, ReaderDep, SessionDep

router = APIRouter(prefix="/api/v1", tags=["graph"])


class EntityPayload(BaseModel):
    type: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    attributes: dict = Field(default_factory=dict)
    source_refs: list[dict] = Field(default_factory=list)


class RelationPayload(BaseModel):
    relation_type: str
    head: dict = Field(description='{"entity_id": …} 或 {"type": …, "name": …}')
    tail: dict
    attributes: dict = Field(default_factory=dict)
    source_refs: list[dict] = Field(default_factory=list)


class GraphImportPayload(BaseModel):
    entities: list[EntityPayload] = Field(default_factory=list)
    relations: list[RelationPayload] = Field(default_factory=list)


class EntitySearchRequest(BaseModel):
    query: str = Field(min_length=1, description="实体名称/别名关键字")
    top_k: int = Field(10, ge=1, le=100)


@router.post("/graph/import", status_code=201, summary="批量导入图谱（整体单事务：全成或全败）")
async def import_graph(
    payload: GraphImportPayload, session: SessionDep, container: ContainerDep, principal: CuratorDep
):
    return await container.graph.import_graph(
        session,
        [e.model_dump() for e in payload.entities],
        [r.model_dump() for r in payload.relations],
    )


@router.get("/graph/entities", summary="实体列表（按类型/名称过滤 + 分页）")
async def list_entities(
    session: SessionDep,
    container: ContainerDep,
    principal: ReaderDep,
    paging: PageDep,
    type: str | None = Query(None, alias="type"),
    name: str | None = None,
):
    items, total = await container.graph.list_entities(
        session, type_name=type, name_like=name, offset=paging.offset, limit=paging.size
    )
    return {"items": items, "page": paging.page, "size": paging.size, "total": total}


@router.get("/graph/entities/{entity_id}", summary="实体详情（含 source_refs 出处）")
async def get_entity(
    entity_id: str, session: SessionDep, container: ContainerDep, principal: ReaderDep
):
    return await container.graph.get_entity(session, entity_id)


@router.delete(
    "/graph/entities/{entity_id}",
    summary="删除实体（带边需 ?force=true 级联删边，否则 409）",
)
async def delete_entity(
    entity_id: str,
    session: SessionDep,
    container: ContainerDep,
    principal: CuratorDep,
    force: bool = False,
):
    return await container.graph.delete_entity(session, entity_id, force=force)


@router.delete("/graph/relations/{relation_id}", summary="删除关系（边）")
async def delete_relation(
    relation_id: str, session: SessionDep, container: ContainerDep, principal: CuratorDep
):
    return await container.graph.delete_relation(session, relation_id)


@router.post("/search/graph/entities", summary="实体检索（名称/别名模糊 + 语义，FR-5.1）")
async def search_entities(
    payload: EntitySearchRequest, session: SessionDep, container: ContainerDep, principal: ReaderDep
):
    return await container.graph.search_entities(session, payload.query, top_k=payload.top_k)


@router.get("/graph/entities/{entity_id}/neighbors", summary="k 跳邻居（depth 1..3，可按关系类型过滤）")
async def neighbors(
    entity_id: str,
    session: SessionDep,
    container: ContainerDep,
    principal: ReaderDep,
    depth: int = Query(1, ge=1, le=3),
    relation_types: list[str] | None = Query(None),
    limit: int = Query(50, ge=1, le=500),
):
    return await container.graph.neighbors(
        session, entity_id, depth=depth, relation_types=relation_types, limit=limit
    )


@router.get("/graph/paths", summary="两点路径（限长 max_hops ≤ 3）")
async def paths(
    session: SessionDep,
    container: ContainerDep,
    principal: ReaderDep,
    from_id: str = Query(alias="from_id"),
    to_id: str = Query(alias="to_id"),
    max_hops: int = Query(3, ge=1, le=3),
):
    return await container.graph.shortest_path(session, from_id, to_id, max_hops=max_hops)


@router.get("/graph/subgraph", summary="局部子图（max_nodes ≤ 500）")
async def subgraph(
    session: SessionDep,
    container: ContainerDep,
    principal: ReaderDep,
    root_id: str = Query(alias="root_id"),
    depth: int = Query(2, ge=1, le=3),
    max_nodes: int = Query(100, ge=1, le=500),
):
    return await container.graph.subgraph(session, root_id, depth=depth, max_nodes=max_nodes)
