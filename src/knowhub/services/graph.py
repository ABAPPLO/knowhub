"""图谱业务（FR-4.3/4.4/4.5，FR-5）：写入校验、合并语义、语义检索、遍历查询。

- 写入校验对照现行本体（未知类型/头尾不符 → 422 ONTOLOGY_VIOLATION，details 指明违反项）；
- 同类同名实体合并：aliases 并集、attributes 键级 union（已有键不覆盖、新键追加）、
  source_refs 去重追加（AC-10：节点数不增）；
- 实体语义检索（FR-5.1）：embedding 配置时 名称/别名向量 + 模糊 双通道；未配置降级为模糊单通道
  （D-实体语义检索降级，能力矩阵如实标注）。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..adapters.graph.base import EntityUpsert, GraphStore, RelationUpsert
from ..adapters.graph.pg_adjacency import PgAdjacencyStore
from ..adapters.relational.repos import OntologyRepo
from ..adapters.vector.base import VectorStore
from ..core.errors import AppError
from ..core.ids import new_id
from .embedding import EmbeddingClient
from .ontology import OntologyService


# ---------------- 合并语义（纯函数，AC-10 单测锚点）----------------
def merge_aliases(existing: list[str], incoming: list[str]) -> list[str]:
    seen = list(existing)
    for a in incoming:
        if a and a not in seen:
            seen.append(a)
    return seen


def merge_attributes(existing: dict, incoming: dict) -> dict:
    merged = dict(existing)
    for k, v in (incoming or {}).items():
        if k not in merged:  # 已有键不覆盖，新键追加
            merged[k] = v
    return merged


def _ref_key(ref: dict) -> str:
    return f"{ref.get('document_id')}:{ref.get('chunk_id')}"


def merge_source_refs(existing: list[dict], incoming: list[dict]) -> list[dict]:
    seen = {_ref_key(r) for r in existing}
    merged = list(existing)
    for r in incoming or []:
        if _ref_key(r) not in seen:
            merged.append(r)
            seen.add(_ref_key(r))
    return merged


class GraphService:
    def __init__(
        self,
        store: GraphStore,
        ontology_repo: OntologyRepo,
        vector_store: VectorStore,
        embedding_client: EmbeddingClient,
    ) -> None:
        self._store = store
        self._ontology = ontology_repo
        self._vector = vector_store
        self._embed = embedding_client

    # ---------------- 本体校验 ----------------
    async def _entity_type_or_error(self, session: AsyncSession, type_name: str) -> None:
        if not await self._ontology.get_entity_type(session, type_name):
            raise AppError(
                status_code=422,
                code="ONTOLOGY_VIOLATION",
                message=f"未知实体类型：{type_name}",
                details={"violations": [{"field": "type", "unknown": type_name}]},
            )

    async def _validate_relation(
        self, session: AsyncSession, relation_type: str, head_type: str, tail_type: str
    ) -> None:
        rt = await self._ontology.get_relation_type(session, relation_type)
        if rt is None:
            raise AppError(
                status_code=422,
                code="ONTOLOGY_VIOLATION",
                message=f"未知关系类型：{relation_type}",
                details={"violations": [{"field": "relation_type", "unknown": relation_type}]},
            )
        violations = []
        if rt.head_type != head_type:
            violations.append(
                {"field": "head_type", "constraint": rt.head_type, "actual": head_type}
            )
        if rt.tail_type != tail_type:
            violations.append(
                {"field": "tail_type", "constraint": rt.tail_type, "actual": tail_type}
            )
        if violations:
            raise AppError(
                status_code=422,
                code="ONTOLOGY_VIOLATION",
                message=f"关系类型 {relation_type} 的头尾类型约束不满足",
                details={"violations": violations},
            )

    async def _resolve_ref(self, session: AsyncSession, ref: dict) -> dict:
        """head/tail_ref：{entity_id} 直查或 {type,name} 查实体。"""
        if not ref:
            raise AppError(
                422, "EXTRACTION_HEADTAIL_MISSING", "头/尾实体引用为空"
            )
        if ref.get("entity_id"):
            ent = await self._store.get_entity(session, ref["entity_id"])
            if ent is None:
                raise AppError(
                    422,
                    "EXTRACTION_HEADTAIL_MISSING",
                    f"头/尾实体不存在：{ref['entity_id']}",
                )
            return ent
        ent = await self._store.find_entity_by_type_name(session, ref.get("type", ""), ref.get("name", ""))
        if ent is None:
            raise AppError(
                422,
                "EXTRACTION_HEADTAIL_MISSING",
                f"头/尾实体不存在：({ref.get('type')}, {ref.get('name')})",
            )
        return ent

    # ---------------- 实体写入（合并语义）----------------
    async def upsert_entity(
        self,
        session: AsyncSession,
        *,
        type: str,
        name: str,
        aliases: list[str] | None = None,
        attributes: dict | None = None,
        source_refs: list[dict] | None = None,
        generate_embedding: bool = True,
    ) -> dict:
        await self._entity_type_or_error(session, type)
        existing = await self._store.find_entity_by_type_name(session, type, name)
        if existing:
            merged = await self._store.update_entity_merge(
                session,
                existing["id"],
                aliases=merge_aliases(existing["aliases"], aliases or []),
                attributes=merge_attributes(existing["attributes"], attributes or {}),
                source_refs=merge_source_refs(existing["source_refs"], source_refs or []),
            )
            return merged
        entity = await self._store.insert_entity(
            session,
            EntityUpsert(
                id=new_id("entity"),
                type=type,
                name=name,
                aliases=list(aliases or []),
                attributes=dict(attributes or {}),
                source_refs=list(source_refs or []),
            ),
        )
        if generate_embedding and self._embed.configured:
            try:
                vec = await self._embed.embed_one(f"{name} {' '.join(entity['aliases'])}".strip())
                await self._vector.upsert_entity_name_embedding(session, entity["id"], vec)
            except AppError:
                pass  # 名称向量失败不阻断写入（FR-5.1 届时降级为模糊通道）
        return entity

    # ---------------- 关系写入 ----------------
    async def upsert_relation(
        self,
        session: AsyncSession,
        *,
        relation_type: str,
        head: dict,
        tail: dict,
        attributes: dict | None = None,
        source_refs: list[dict] | None = None,
    ) -> dict:
        head_ent = await self._resolve_ref(session, head)
        tail_ent = await self._resolve_ref(session, tail)
        await self._validate_relation(session, relation_type, head_ent["type"], tail_ent["type"])
        existing = await self._store.find_relation(
            session, relation_type, head_ent["id"], tail_ent["id"]
        )
        if existing:
            return await self._store.update_relation_merge(
                session,
                existing["id"],
                attributes=merge_attributes(existing["attributes"], attributes or {}),
                source_refs=merge_source_refs(existing["source_refs"], source_refs or []),
            )
        return await self._store.insert_relation(
            session,
            RelationUpsert(
                id=new_id("relation"),
                relation_type=relation_type,
                head_entity_id=head_ent["id"],
                tail_entity_id=tail_ent["id"],
                attributes=dict(attributes or {}),
                source_refs=list(source_refs or []),
            ),
        )

    # ---------------- 批量导入（FR-4.5，整体单事务由 API 层保证）----------------
    async def import_graph(
        self, session: AsyncSession, entities: list[dict], relations: list[dict]
    ) -> dict:
        for e in entities:
            await self.upsert_entity(
                session,
                type=e["type"],
                name=e["name"],
                aliases=e.get("aliases"),
                attributes=e.get("attributes"),
                source_refs=e.get("source_refs"),
            )
        for r in relations:
            await self.upsert_relation(
                session,
                relation_type=r["relation_type"],
                head=r.get("head", {}),
                tail=r.get("tail", {}),
                attributes=r.get("attributes"),
                source_refs=r.get("source_refs"),
            )
        return {"imported_entities": len(entities), "imported_relations": len(relations)}

    # ---------------- 查询 ----------------
    async def search_entities(
        self, session: AsyncSession, query: str, *, top_k: int = 10
    ) -> dict:
        fuzzy = await self._store.search_entities_fuzzy(session, query, top_k=top_k)
        semantic: list[dict[str, Any]] = []
        mode = "fuzzy"
        if self._embed.configured:
            mode = "hybrid"
            try:
                qv = await self._embed.embed_one(query)
                semantic = await self._vector.search_entities_semantic(session, qv, top_k=top_k)
            except AppError:
                mode = "fuzzy"  # 端点瞬态不可用 → 降级为模糊通道，如实标注
        by_id: dict[str, dict] = {}
        for item in semantic:
            item["matched_by"] = "semantic"
            by_id[item["id"]] = item
        for item in fuzzy:
            if item["id"] not in by_id:
                item["matched_by"] = "fuzzy"
                by_id[item["id"]] = item
        return {"mode": mode, "items": semantic + [by_id[i] for i in by_id if by_id[i].get("matched_by") == "fuzzy"]}

    async def neighbors(
        self,
        session: AsyncSession,
        entity_id: str,
        *,
        depth: int,
        relation_types: list[str] | None,
        limit: int,
    ) -> dict:
        if not await self._store.get_entity(session, entity_id):
            raise AppError(404, "ENTITY_NOT_FOUND", f"实体不存在：{entity_id}")
        result = await self._store.neighbors(
            session, entity_id, depth=depth, relation_types=relation_types, limit=limit
        )
        result["root_id"] = entity_id
        result["depth"] = depth
        return result

    async def shortest_path(
        self, session: AsyncSession, from_id: str, to_id: str, *, max_hops: int
    ) -> dict:
        for eid in (from_id, to_id):
            if not await self._store.get_entity(session, eid):
                raise AppError(404, "ENTITY_NOT_FOUND", f"实体不存在：{eid}")
        return await self._store.shortest_path(session, from_id, to_id, max_hops=max_hops)

    async def subgraph(
        self, session: AsyncSession, root_id: str, *, depth: int, max_nodes: int
    ) -> dict:
        if not await self._store.get_entity(session, root_id):
            raise AppError(404, "ENTITY_NOT_FOUND", f"实体不存在：{root_id}")
        result = await self._store.subgraph(session, root_id, depth=depth, max_nodes=max_nodes)
        result["root_id"] = root_id
        return result

    async def list_entities(
        self,
        session: AsyncSession,
        *,
        type_name: str | None,
        name_like: str | None,
        offset: int,
        limit: int,
    ) -> tuple[list[dict], int]:
        items, total = await self._store.list_entities(
            session, type_name=type_name, name_like=name_like, offset=offset, limit=limit
        )
        return items, total

    async def get_entity(self, session: AsyncSession, entity_id: str) -> dict:
        ent = await self._store.get_entity(session, entity_id)
        if ent is None:
            raise AppError(404, "ENTITY_NOT_FOUND", f"实体不存在：{entity_id}")
        return ent

    async def delete_entity(self, session: AsyncSession, entity_id: str, *, force: bool) -> dict:
        ent = await self._store.get_entity(session, entity_id)
        if ent is None:
            raise AppError(404, "ENTITY_NOT_FOUND", f"实体不存在：{entity_id}")
        edges = await self._store.edge_count(session, entity_id)
        if edges > 0 and not force:
            raise AppError(
                status_code=409,
                code="ENTITY_HAS_EDGES",
                message=f"实体 {entity_id} 带 {edges} 条边；删除需显式 ?force=true 级联删边",
                details={"edge_count": edges},
            )
        await self._store.delete_entity(session, entity_id)
        return {"deleted": entity_id, "cascaded_edges": edges if force else 0}

    async def delete_relation(self, session: AsyncSession, relation_id: str) -> dict:
        ok = await self._store.delete_relation(session, relation_id)
        if not ok:
            raise AppError(404, "RELATION_NOT_FOUND", f"关系不存在：{relation_id}")
        return {"deleted": relation_id}
