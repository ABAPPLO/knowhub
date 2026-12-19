"""PgAdjacencyStore：PG 邻接表 + 递归 CTE 实现（design.md §5.2）。

- k 跳邻居 / 两点路径 / 局部子图全部带深度上限、路径数组防环与节点上限截断；
- 边响应固定携带 relation_type，节点固定携带 type（FR-5.3，序列化层保证）。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..relational.models import GraphEntity, GraphRelation
from .base import EntityUpsert, RelationUpsert

_RTYPE_FILTER = " AND r.relation_type = ANY(CAST(:rtypes AS text[]))"

_EDGE_CAP_FACTOR = 4  # 边上限 = 节点上限 × 因子（成本约束，design.md §5.2）


def _entity_dict(e: GraphEntity) -> dict[str, Any]:
    return {
        "id": e.id,
        "type": e.type,
        "name": e.name,
        "aliases": list(e.aliases or []),
        "attributes": dict(e.attributes or {}),
        "source_refs": list(e.source_refs or []),
        "source_count": len(e.source_refs or []),
        "created_at": e.created_at,
        "updated_at": e.updated_at,
    }


def _relation_dict(r: GraphRelation) -> dict[str, Any]:
    return {
        "id": r.id,
        "relation_type": r.relation_type,
        "head_entity_id": r.head_entity_id,
        "tail_entity_id": r.tail_entity_id,
        "attributes": dict(r.attributes or {}),
        "source_refs": list(r.source_refs or []),
        "source_count": len(r.source_refs or []),
        "created_at": r.created_at,
        "updated_at": r.updated_at,
    }


class PgAdjacencyStore:
    # ---------------- 实体 CRUD ----------------
    async def get_entity(self, session: AsyncSession, entity_id: str) -> dict[str, Any] | None:
        e = await session.get(GraphEntity, entity_id)
        return _entity_dict(e) if e else None

    async def find_entity_by_type_name(
        self, session: AsyncSession, type_name: str, name: str
    ) -> dict[str, Any] | None:
        row = await session.execute(
            select(GraphEntity).where(GraphEntity.type == type_name, GraphEntity.name == name).limit(1)
        )
        e = row.scalar()
        return _entity_dict(e) if e else None

    async def insert_entity(self, session: AsyncSession, e: EntityUpsert) -> dict[str, Any]:
        obj = GraphEntity(
            id=e.id,
            type=e.type,
            name=e.name,
            aliases=e.aliases,
            attributes=e.attributes,
            source_refs=e.source_refs,
        )
        session.add(obj)
        await session.flush()
        return _entity_dict(obj)

    async def update_entity_merge(
        self,
        session: AsyncSession,
        entity_id: str,
        *,
        aliases: list[str],
        attributes: dict,
        source_refs: list[dict],
    ) -> dict[str, Any]:
        e = await session.get(GraphEntity, entity_id)
        if e is None:
            raise LookupError(entity_id)
        e.aliases = aliases
        e.attributes = attributes
        e.source_refs = source_refs
        await session.flush()
        await session.refresh(e)  # onupdate 列在 UPDATE 后过期，需显式刷新（async ORM）
        return _entity_dict(e)

    async def delete_entity(self, session: AsyncSession, entity_id: str) -> bool:
        # FK ON DELETE CASCADE：force 路径下关联边随删（D-软删除：实体硬删）
        e = await session.get(GraphEntity, entity_id)
        if e is None:
            return False
        await session.delete(e)
        await session.flush()
        return True

    async def edge_count(self, session: AsyncSession, entity_id: str) -> int:
        n = await session.scalar(
            select(func.count()).select_from(GraphRelation).where(
                (GraphRelation.head_entity_id == entity_id)
                | (GraphRelation.tail_entity_id == entity_id)
            )
        )
        return int(n or 0)

    async def existing_entity_ids(self, session: AsyncSession, ids: list[str]) -> set[str]:
        if not ids:
            return set()
        rows = await session.scalars(select(GraphEntity.id).where(GraphEntity.id.in_(ids)))
        return set(rows)

    async def list_entities(
        self,
        session: AsyncSession,
        *,
        type_name: str | None = None,
        name_like: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        cond = []
        if type_name:
            cond.append(GraphEntity.type == type_name)
        if name_like:
            cond.append(GraphEntity.name.ilike(f"%{name_like}%"))
        base = select(GraphEntity).where(*cond) if cond else select(GraphEntity)
        total = await session.scalar(select(func.count()).select_from(base.subquery()))
        rows = await session.scalars(base.order_by(GraphEntity.created_at.desc()).offset(offset).limit(limit))
        return [_entity_dict(x) for x in rows], int(total or 0)

    async def search_entities_fuzzy(
        self, session: AsyncSession, query: str, *, top_k: int
    ) -> list[dict[str, Any]]:
        """FR-5.1 名称/别名模糊（ILIKE + trigram 相似度）。"""
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        result = await session.execute(
            text(
                "SELECT id, type, name, aliases, attributes, source_refs, "
                "GREATEST(similarity(name, :q), similarity(aliases_text, :q)) AS score "
                "FROM graph_entities, "
                "array_to_string(aliases, ' ') AS aliases_text "
                "WHERE name ILIKE :qpat OR aliases_text ILIKE :qpat OR similarity(name, :q) > 0.3 "
                "ORDER BY score DESC, created_at DESC LIMIT :top_k"
            ),
            {"q": query, "qpat": f"%{escaped}%", "top_k": top_k},
        )
        return [
            {
                "id": r._mapping["id"],
                "type": r._mapping["type"],
                "name": r._mapping["name"],
                "aliases": list(r._mapping["aliases"] or []),
                "attributes": dict(r._mapping["attributes"] or {}),
                "source_count": len(r._mapping["source_refs"] or []),
                "score": float(r._mapping["score"]),
            }
            for r in result
        ]

    # ---------------- 关系 CRUD ----------------
    async def get_relation(self, session: AsyncSession, relation_id: str) -> dict[str, Any] | None:
        r = await session.get(GraphRelation, relation_id)
        return _relation_dict(r) if r else None

    async def find_relation(
        self, session: AsyncSession, relation_type: str, head_entity_id: str, tail_entity_id: str
    ) -> dict[str, Any] | None:
        row = await session.execute(
            select(GraphRelation)
            .where(
                GraphRelation.relation_type == relation_type,
                GraphRelation.head_entity_id == head_entity_id,
                GraphRelation.tail_entity_id == tail_entity_id,
            )
            .limit(1)
        )
        r = row.scalar()
        return _relation_dict(r) if r else None

    async def insert_relation(self, session: AsyncSession, r: RelationUpsert) -> dict[str, Any]:
        obj = GraphRelation(
            id=r.id,
            relation_type=r.relation_type,
            head_entity_id=r.head_entity_id,
            tail_entity_id=r.tail_entity_id,
            attributes=r.attributes,
            source_refs=r.source_refs,
        )
        session.add(obj)
        await session.flush()
        return _relation_dict(obj)

    async def update_relation_merge(
        self,
        session: AsyncSession,
        relation_id: str,
        *,
        attributes: dict,
        source_refs: list[dict],
    ) -> dict[str, Any]:
        r = await session.get(GraphRelation, relation_id)
        if r is None:
            raise LookupError(relation_id)
        r.attributes = attributes
        r.source_refs = source_refs
        await session.flush()
        await session.refresh(r)  # 同上：刷新 onupdate 列
        return _relation_dict(r)

    async def delete_relation(self, session: AsyncSession, relation_id: str) -> bool:
        r = await session.get(GraphRelation, relation_id)
        if r is None:
            return False
        await session.delete(r)
        await session.flush()
        return True

    # ---------------- 递归 CTE 遍历（§5.2）----------------
    async def _walk_nodes(
        self,
        session: AsyncSession,
        start_id: str,
        *,
        max_depth: int,
        relation_types: list[str] | None,
        node_cap: int,
    ) -> list[tuple[str, int]]:
        rtype_sql = _RTYPE_FILTER if relation_types else ""
        params: dict[str, Any] = {"start": start_id, "max_depth": max_depth, "cap": node_cap}
        if relation_types:
            params["rtypes"] = list(relation_types)
        result = await session.execute(
            text(
                "WITH RECURSIVE walk AS ( "
                "  SELECT r.tail_entity_id AS node_id, 1 AS depth, "
                "         ARRAY[r.head_entity_id, r.tail_entity_id] AS path_ids "
                "  FROM graph_relations r "
                f"  WHERE r.head_entity_id = :start{rtype_sql} "
                "  UNION ALL "
                "  SELECT r.tail_entity_id, w.depth + 1, w.path_ids || r.tail_entity_id "
                "  FROM graph_relations r JOIN walk w ON r.head_entity_id = w.node_id "
                f"  WHERE w.depth < :max_depth{rtype_sql} "
                "    AND r.tail_entity_id <> ALL(w.path_ids) "
                ") "
                "SELECT DISTINCT ON (node_id) node_id, depth FROM walk "
                "ORDER BY node_id, depth LIMIT :cap"
            ),
            params,
        )
        return [(r._mapping["node_id"], r._mapping["depth"]) for r in result]

    async def _walk_to_target(
        self,
        session: AsyncSession,
        from_id: str,
        to_id: str,
        *,
        max_hops: int,
    ) -> tuple[int, list[str], list[str]] | None:
        result = await session.execute(
            text(
                "WITH RECURSIVE walk AS ( "
                "  SELECT r.tail_entity_id AS node_id, 1 AS depth, "
                "         ARRAY[r.head_entity_id, r.tail_entity_id] AS path_ids, "
                "         ARRAY[r.id] AS edge_ids "
                "  FROM graph_relations r WHERE r.head_entity_id = :from_id "
                "  UNION ALL "
                "  SELECT r.tail_entity_id, w.depth + 1, w.path_ids || r.tail_entity_id, "
                "         w.edge_ids || r.id "
                "  FROM graph_relations r JOIN walk w ON r.head_entity_id = w.node_id "
                "  WHERE w.depth < :max_hops AND r.tail_entity_id <> ALL(w.path_ids) "
                ") "
                "SELECT depth, path_ids, edge_ids FROM walk WHERE node_id = :to_id "
                "ORDER BY depth LIMIT 1"
            ),
            {"from_id": from_id, "to_id": to_id, "max_hops": max_hops},
        )
        row = result.first()
        if row is None:
            return None
        m = row._mapping
        return int(m["depth"]), list(m["path_ids"]), list(m["edge_ids"])

    async def _fetch_nodes(self, session: AsyncSession, ids: list[str]) -> list[dict[str, Any]]:
        if not ids:
            return []
        rows = await session.scalars(select(GraphEntity).where(GraphEntity.id.in_(ids)))
        return [_entity_dict(x) for x in rows]

    async def _fetch_edges_within(
        self, session: AsyncSession, node_ids: list[str], *, cap: int
    ) -> list[dict[str, Any]]:
        if not node_ids:
            return []
        rows = await session.execute(
            text(
                "SELECT id, relation_type, head_entity_id, tail_entity_id, attributes, source_refs "
                "FROM graph_relations "
                "WHERE head_entity_id = ANY(CAST(:ids AS text[])) "
                "  AND tail_entity_id = ANY(CAST(:ids AS text[])) "
                "LIMIT :cap"
            ),
            {"ids": list(node_ids), "cap": cap},
        )
        return [
            {
                "id": r._mapping["id"],
                "relation_type": r._mapping["relation_type"],
                "head_entity_id": r._mapping["head_entity_id"],
                "tail_entity_id": r._mapping["tail_entity_id"],
                "attributes": dict(r._mapping["attributes"] or {}),
                "source_count": len(r._mapping["source_refs"] or []),
            }
            for r in rows
        ]

    async def neighbors(
        self,
        session: AsyncSession,
        entity_id: str,
        *,
        depth: int,
        relation_types: list[str] | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        walked = await self._walk_nodes(
            session, entity_id, max_depth=depth, relation_types=relation_types, node_cap=limit
        )
        node_ids = [entity_id] + [nid for nid, _ in walked]
        nodes = await self._fetch_nodes(session, node_ids)
        edges = await self._fetch_edges_within(
            session, node_ids, cap=limit * _EDGE_CAP_FACTOR
        )
        return {"nodes": nodes, "edges": edges}

    async def shortest_path(
        self, session: AsyncSession, from_id: str, to_id: str, *, max_hops: int
    ) -> dict[str, Any]:
        if from_id == to_id:
            nodes = await self._fetch_nodes(session, [from_id])
            return {"found": bool(nodes), "nodes": nodes, "edges": [], "hops": 0}
        found = await self._walk_to_target(session, from_id, to_id, max_hops=max_hops)
        if found is None:
            return {"found": False, "nodes": [], "edges": [], "hops": None}
        hops, path_ids, edge_ids = found
        nodes = await self._fetch_nodes(session, path_ids)
        edges_rows = await session.scalars(
            select(GraphRelation).where(GraphRelation.id.in_(edge_ids))
        )
        edges = [_relation_dict(x) for x in edges_rows]
        return {"found": True, "nodes": nodes, "edges": edges, "hops": hops}

    async def subgraph(
        self, session: AsyncSession, root_id: str, *, depth: int, max_nodes: int
    ) -> dict[str, Any]:
        walked = await self._walk_nodes(
            session, root_id, max_depth=depth, relation_types=None, node_cap=max_nodes
        )
        node_ids = [root_id] + [nid for nid, _ in walked]
        nodes = await self._fetch_nodes(session, node_ids)
        edges = await self._fetch_edges_within(
            session, node_ids, cap=max_nodes * _EDGE_CAP_FACTOR
        )
        return {"nodes": nodes, "edges": edges}
