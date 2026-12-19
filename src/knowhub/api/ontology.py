"""本体端点（FR-3，C/A）：导出/导入（全量替换）、实体/关系类型 CRUD。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..app.deps import ContainerDep, CuratorDep, SessionDep

router = APIRouter(prefix="/api/v1/ontology", tags=["ontology"])


class EntityTypePayload(BaseModel):
    name: str = Field(min_length=1, description="类型名（唯一）")
    display_name: str | None = None
    attributes: list[dict] = Field(default_factory=list, description="属性 schema [{name,type,required}]")


class EntityTypePatch(BaseModel):
    display_name: str | None = None
    attributes: list[dict] | None = None


class RelationTypePayload(BaseModel):
    name: str = Field(min_length=1)
    display_name: str | None = None
    head_type: str = Field(description="头实体类型约束")
    tail_type: str = Field(description="尾实体类型约束")


class RelationTypePatch(BaseModel):
    display_name: str | None = None
    head_type: str | None = None
    tail_type: str | None = None


class OntologyImportPayload(BaseModel):
    entity_types: list[EntityTypePayload]
    relation_types: list[RelationTypePayload]


@router.get("", summary="导出本体 JSON（FR-3.2）")
async def export_ontology(session: SessionDep, container: ContainerDep, principal: CuratorDep):
    return await container.ontology.export_ontology(session)


@router.put("", summary="导入本体（全量替换；图谱非空拒绝 409）")
async def import_ontology(
    payload: OntologyImportPayload,
    session: SessionDep,
    container: ContainerDep,
    principal: CuratorDep,
):
    return await container.ontology.import_ontology(
        session,
        {
            "entity_types": [e.model_dump() for e in payload.entity_types],
            "relation_types": [r.model_dump() for r in payload.relation_types],
        },
    )


@router.post("/entity-types", status_code=201, summary="创建实体类型")
async def create_entity_type(
    payload: EntityTypePayload, session: SessionDep, container: ContainerDep, principal: CuratorDep
):
    return await container.ontology.create_entity_type(
        session,
        name=payload.name,
        display_name=payload.display_name,
        attributes=payload.attributes,
    )


@router.get("/entity-types", summary="实体类型列表")
async def list_entity_types(session: SessionDep, container: ContainerDep, principal: CuratorDep):
    return {"items": await container.ontology.list_entity_types(session)}


@router.get("/entity-types/{name}", summary="实体类型详情")
async def get_entity_type(
    name: str, session: SessionDep, container: ContainerDep, principal: CuratorDep
):
    return await container.ontology.get_entity_type(session, name)


@router.patch("/entity-types/{name}", summary="修改实体类型")
async def patch_entity_type(
    name: str,
    payload: EntityTypePatch,
    session: SessionDep,
    container: ContainerDep,
    principal: CuratorDep,
):
    return await container.ontology.update_entity_type(
        session,
        name,
        display_name=payload.display_name,
        attributes=payload.attributes or [],
    )


@router.delete("/entity-types/{name}", summary="删除实体类型（仍被引用 → 409 ONTOLOGY_TYPE_IN_USE）")
async def delete_entity_type(
    name: str, session: SessionDep, container: ContainerDep, principal: CuratorDep
):
    return await container.ontology.delete_entity_type(session, name)


@router.post("/relation-types", status_code=201, summary="创建关系类型")
async def create_relation_type(
    payload: RelationTypePayload, session: SessionDep, container: ContainerDep, principal: CuratorDep
):
    return await container.ontology.create_relation_type(
        session,
        name=payload.name,
        display_name=payload.display_name,
        head_type=payload.head_type,
        tail_type=payload.tail_type,
    )


@router.get("/relation-types", summary="关系类型列表")
async def list_relation_types(session: SessionDep, container: ContainerDep, principal: CuratorDep):
    return {"items": await container.ontology.list_relation_types(session)}


@router.get("/relation-types/{name}", summary="关系类型详情")
async def get_relation_type(
    name: str, session: SessionDep, container: ContainerDep, principal: CuratorDep
):
    types = {t["name"]: t for t in await container.ontology.list_relation_types(session)}
    if name not in types:
        from ..core.errors import AppError

        raise AppError(404, "ONTOLOGY_TYPE_NOT_FOUND", f"关系类型不存在：{name}")
    return types[name]


@router.patch("/relation-types/{name}", summary="修改关系类型")
async def patch_relation_type(
    name: str,
    payload: RelationTypePatch,
    session: SessionDep,
    container: ContainerDep,
    principal: CuratorDep,
):
    return await container.ontology.update_relation_type(
        session,
        name,
        display_name=payload.display_name,
        head_type=payload.head_type,
        tail_type=payload.tail_type,
    )


@router.delete("/relation-types/{name}", summary="删除关系类型（仍被边引用 → 409）")
async def delete_relation_type(
    name: str, session: SessionDep, container: ContainerDep, principal: CuratorDep
):
    return await container.ontology.delete_relation_type(session, name)
