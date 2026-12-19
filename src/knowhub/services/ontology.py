"""本体管理（FR-3）：CRUD、JSON 导入导出、引用检查（D-本体删除拒绝策略）、内置种子。

- D-本体删除：仍被 graph_entities / graph_relations（或关系类型定义）引用 → 409
  ONTOLOGY_TYPE_IN_USE，details.referenced_by 给出计数与样例 ID；
- D-本体导入：全量替换；图谱数据非空 → 409 ONTOLOGY_IMPORT_NOT_EMPTY；
- 内置种子幂等：类型名已存在则跳过，不覆盖管理员修改（design.md §16.4）。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..adapters.relational.models import OntologyEntityType, OntologyRelationType
from ..adapters.relational.repos import OntologyRepo
from ..core.errors import AppError
from ..core.ids import new_id

_ALLOWED_ATTR_TYPES = {"string", "number", "boolean", "text", "array", "object"}


def _validate_attributes_schema(attributes: list[dict]) -> None:
    if not isinstance(attributes, list):
        raise AppError(
            status_code=422, code="VALIDATION_ERROR", message="属性 schema 必须是数组"
        )
    for attr in attributes:
        if not isinstance(attr, dict) or not attr.get("name"):
            raise AppError(
                status_code=422,
                code="VALIDATION_ERROR",
                message="属性定义必须为对象且包含 name",
                details={"violations": [{"field": "attributes", "actual": attr}]},
            )
        if attr.get("type", "string") not in _ALLOWED_ATTR_TYPES:
            raise AppError(
                status_code=422,
                code="VALIDATION_ERROR",
                message=f"属性类型不合法：{attr.get('type')}",
                details={"violations": [{"field": "attributes.type", "allowed": sorted(_ALLOWED_ATTR_TYPES)}]},
            )


class OntologyService:
    def __init__(self, repo: OntologyRepo) -> None:
        self._repo = repo

    # ---------------- 实体类型 ----------------
    async def create_entity_type(
        self, session: AsyncSession, *, name: str, display_name: str | None, attributes: list[dict]
    ) -> dict:
        _validate_attributes_schema(attributes)
        if await self._repo.get_entity_type(session, name):
            raise AppError(
                status_code=422,
                code="VALIDATION_ERROR",
                message=f"实体类型已存在：{name}",
            )
        obj = OntologyEntityType(name=name, display_name=display_name, attributes=attributes)
        session.add(obj)
        await session.flush()
        return self._entity_type_dict(obj)

    async def update_entity_type(
        self,
        session: AsyncSession,
        name: str,
        *,
        display_name: str | None,
        attributes: list[dict],
    ) -> dict:
        _validate_attributes_schema(attributes)
        obj = await self._repo.get_entity_type(session, name)
        if obj is None:
            raise AppError(404, "ONTOLOGY_TYPE_NOT_FOUND", f"实体类型不存在：{name}")
        if display_name is not None:
            obj.display_name = display_name
        if attributes is not None:
            obj.attributes = attributes
        await session.flush()
        await session.refresh(obj)
        return self._entity_type_dict(obj)

    async def get_entity_type(self, session: AsyncSession, name: str) -> dict:
        obj = await self._repo.get_entity_type(session, name)
        if obj is None:
            raise AppError(404, "ONTOLOGY_TYPE_NOT_FOUND", f"实体类型不存在：{name}")
        return self._entity_type_dict(obj)

    async def list_entity_types(self, session: AsyncSession) -> list[dict]:
        return [self._entity_type_dict(x) for x in await self._repo.list_entity_types(session)]

    async def delete_entity_type(self, session: AsyncSession, name: str) -> dict:
        obj = await self._repo.get_entity_type(session, name)
        if obj is None:
            raise AppError(404, "ONTOLOGY_TYPE_NOT_FOUND", f"实体类型不存在：{name}")
        # 引用检查（D-本体删除）：图谱实例 + 关系类型定义
        ent_count, ent_samples = await self._repo.entity_type_reference(session, name)
        rel_type_refs = [
            r
            for r in await self._repo.list_relation_types(session)
            if r.head_type == name or r.tail_type == name
        ]
        if ent_count > 0 or rel_type_refs:
            raise AppError(
                status_code=409,
                code="ONTOLOGY_TYPE_IN_USE",
                message=f"实体类型 {name} 仍被引用，拒绝删除（先迁图谱数据或删除引用）",
                details={
                    "referenced_by": {
                        "graph_entities": {"count": ent_count, "sample_ids": ent_samples},
                        "ontology_relation_types": {
                            "count": len(rel_type_refs),
                            "sample_ids": [r.name for r in rel_type_refs[:5]],
                        },
                    }
                },
            )
        await session.delete(obj)
        await session.flush()
        return {"deleted": name}

    # ---------------- 关系类型 ----------------
    async def create_relation_type(
        self,
        session: AsyncSession,
        *,
        name: str,
        display_name: str | None,
        head_type: str,
        tail_type: str,
    ) -> dict:
        for t in (head_type, tail_type):
            if not await self._repo.get_entity_type(session, t):
                raise AppError(
                    status_code=422,
                    code="ONTOLOGY_VIOLATION",
                    message=f"关系类型引用的实体类型不存在：{t}",
                    details={"violations": [{"field": "head_tail_type", "missing": t}]},
                )
        if await self._repo.get_relation_type(session, name):
            raise AppError(422, "VALIDATION_ERROR", f"关系类型已存在：{name}")
        obj = OntologyRelationType(
            name=name, display_name=display_name, head_type=head_type, tail_type=tail_type
        )
        session.add(obj)
        await session.flush()
        return self._relation_type_dict(obj)

    async def update_relation_type(
        self,
        session: AsyncSession,
        name: str,
        *,
        display_name: str | None,
        head_type: str | None,
        tail_type: str | None,
    ) -> dict:
        obj = await self._repo.get_relation_type(session, name)
        if obj is None:
            raise AppError(404, "ONTOLOGY_TYPE_NOT_FOUND", f"关系类型不存在：{name}")
        for field, t in (("head_type", head_type), ("tail_type", tail_type)):
            if t is not None and not await self._repo.get_entity_type(session, t):
                raise AppError(
                    status_code=422,
                    code="ONTOLOGY_VIOLATION",
                    message=f"关系类型引用的实体类型不存在：{t}",
                    details={"violations": [{"field": field, "missing": t}]},
                )
        if display_name is not None:
            obj.display_name = display_name
        if head_type is not None:
            obj.head_type = head_type
        if tail_type is not None:
            obj.tail_type = tail_type
        await session.flush()
        await session.refresh(obj)
        return self._relation_type_dict(obj)

    async def list_relation_types(self, session: AsyncSession) -> list[dict]:
        return [self._relation_type_dict(x) for x in await self._repo.list_relation_types(session)]

    async def delete_relation_type(self, session: AsyncSession, name: str) -> dict:
        obj = await self._repo.get_relation_type(session, name)
        if obj is None:
            raise AppError(404, "ONTOLOGY_TYPE_NOT_FOUND", f"关系类型不存在：{name}")
        count, samples = await self._repo.relation_type_reference(session, name)
        if count > 0:
            raise AppError(
                status_code=409,
                code="ONTOLOGY_TYPE_IN_USE",
                message=f"关系类型 {name} 仍被图谱边引用，拒绝删除",
                details={
                    "referenced_by": {
                        "graph_relations": {"count": count, "sample_ids": samples}
                    }
                },
            )
        await session.delete(obj)
        await session.flush()
        return {"deleted": name}

    # ---------------- 导入导出（FR-3.2）----------------
    async def export_ontology(self, session: AsyncSession) -> dict:
        return {
            "entity_types": await self.list_entity_types(session),
            "relation_types": await self.list_relation_types(session),
        }

    async def import_ontology(self, session: AsyncSession, payload: dict) -> dict:
        if await self._repo.graph_nonempty(session):
            raise AppError(
                status_code=409,
                code="ONTOLOGY_IMPORT_NOT_EMPTY",
                message="图谱数据非空，导入为全量替换会破坏已有图谱；请先迁移图谱或使用干净实例",
            )
        entity_types = payload.get("entity_types", [])
        relation_types = payload.get("relation_types", [])
        names = set()
        for et in entity_types:
            _validate_attributes_schema(et.get("attributes", []))
            names.add(et["name"])
        for rt in relation_types:
            for field in ("head_type", "tail_type"):
                if rt[field] not in names:
                    raise AppError(
                        status_code=422,
                        code="ONTOLOGY_VIOLATION",
                        message=f"导入的关系类型 {rt['name']} 引用了未知实体类型 {rt[field]}",
                        details={"violations": [{"field": field, "missing": rt[field]}]},
                    )
        # 全量替换（事务由调用方管理：全成或全败）
        await self._repo.delete_all_types(session)
        for et in entity_types:
            session.add(
                OntologyEntityType(
                    name=et["name"],
                    display_name=et.get("display_name"),
                    attributes=et.get("attributes", []),
                )
            )
        for rt in relation_types:
            session.add(
                OntologyRelationType(
                    name=rt["name"],
                    display_name=rt.get("display_name"),
                    head_type=rt["head_type"],
                    tail_type=rt["tail_type"],
                )
            )
        await session.flush()
        return {
            "imported": {
                "entity_types": len(entity_types),
                "relation_types": len(relation_types),
            }
        }

    # ---------------- 内置本体种子（FR-3.4，幂等）----------------
    async def seed_builtin(self, session: AsyncSession) -> dict:
        inserted_e = inserted_r = 0
        for spec in BUILTIN_ENTITY_TYPES:
            if await self._repo.get_entity_type(session, spec["name"]):
                continue  # 幂等：已存在则跳过，不覆盖管理员修改
            session.add(
                OntologyEntityType(
                    name=spec["name"],
                    display_name=spec["display_name"],
                    attributes=spec["attributes"],
                    builtin=True,
                )
            )
            inserted_e += 1
        for spec in BUILTIN_RELATION_TYPES:
            if await self._repo.get_relation_type(session, spec["name"]):
                continue
            session.add(
                OntologyRelationType(
                    name=spec["name"],
                    display_name=spec["display_name"],
                    head_type=spec["head_type"],
                    tail_type=spec["tail_type"],
                    builtin=True,
                )
            )
            inserted_r += 1
        await session.flush()
        return {"seeded_entity_types": inserted_e, "seeded_relation_types": inserted_r}

    @staticmethod
    def _entity_type_dict(obj: OntologyEntityType) -> dict:
        return {
            "name": obj.name,
            "display_name": obj.display_name,
            "attributes": list(obj.attributes or []),
            "builtin": bool(obj.builtin),
            "created_at": obj.created_at,
            "updated_at": obj.updated_at,
        }

    @staticmethod
    def _relation_type_dict(obj: OntologyRelationType) -> dict:
        return {
            "name": obj.name,
            "display_name": obj.display_name,
            "head_type": obj.head_type,
            "tail_type": obj.tail_type,
            "builtin": bool(obj.builtin),
            "created_at": obj.created_at,
            "updated_at": obj.updated_at,
        }


# 内置制造领域本体（design.md §7.4）
BUILTIN_ENTITY_TYPES: list[dict[str, Any]] = [
    {"name": "Equipment", "display_name": "设备", "attributes": [
        {"name": "code", "type": "string", "required": True},
        {"name": "model", "type": "string", "required": False},
    ]},
    {"name": "Component", "display_name": "部件", "attributes": [
        {"name": "code", "type": "string", "required": True},
    ]},
    {"name": "Fault", "display_name": "故障", "attributes": [
        {"name": "code", "type": "string", "required": True},
    ]},
    {"name": "ProcessParameter", "display_name": "工艺参数", "attributes": [
        {"name": "unit", "type": "string", "required": False},
    ]},
    {"name": "Operation", "display_name": "工序", "attributes": [
        {"name": "code", "type": "string", "required": True},
    ]},
    {"name": "Document", "display_name": "文档", "attributes": [
        {"name": "title", "type": "string", "required": True},
    ]},
]

BUILTIN_RELATION_TYPES: list[dict[str, Any]] = [
    {"name": "has_component", "display_name": "包含部件", "head_type": "Equipment", "tail_type": "Component"},
    {"name": "has_fault", "display_name": "发生故障", "head_type": "Component", "tail_type": "Fault"},
    {"name": "involves_parameter", "display_name": "涉及参数", "head_type": "Fault", "tail_type": "ProcessParameter"},
    {"name": "uses_equipment", "display_name": "使用设备", "head_type": "Operation", "tail_type": "Equipment"},
    {"name": "documented_by", "display_name": "记录于文档", "head_type": "Equipment", "tail_type": "Document"},
    {"name": "precedes", "display_name": "先于", "head_type": "Operation", "tail_type": "Operation"},
]
