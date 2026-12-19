"""GraphStore 协议（NFR-M2）：图存储统一入口。

按 Neo4j Cypher 能力面设计（design.md §2.2）：替换 Neo4j = 新增 adapters/graph 实现，
业务层（services/）零改动。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from sqlalchemy.ext.asyncio import AsyncSession


@dataclass
class EntityUpsert:
    id: str
    type: str
    name: str
    aliases: list[str] = field(default_factory=list)
    attributes: dict = field(default_factory=dict)
    source_refs: list[dict] = field(default_factory=list)


@dataclass
class RelationUpsert:
    id: str
    relation_type: str
    head_entity_id: str
    tail_entity_id: str
    attributes: dict = field(default_factory=dict)
    source_refs: list[dict] = field(default_factory=list)


@runtime_checkable
class GraphStore(Protocol):
    async def get_entity(self, session: AsyncSession, entity_id: str) -> dict[str, Any] | None: ...

    async def find_entity_by_type_name(
        self, session: AsyncSession, type_name: str, name: str
    ) -> dict[str, Any] | None: ...

    async def insert_entity(self, session: AsyncSession, e: EntityUpsert) -> dict[str, Any]: ...

    async def update_entity_merge(
        self,
        session: AsyncSession,
        entity_id: str,
        *,
        aliases: list[str],
        attributes: dict,
        source_refs: list[dict],
    ) -> dict[str, Any]: ...

    async def delete_entity(self, session: AsyncSession, entity_id: str) -> bool: ...

    async def edge_count(self, session: AsyncSession, entity_id: str) -> int: ...

    async def existing_entity_ids(self, session: AsyncSession, ids: list[str]) -> set[str]: ...

    async def list_entities(
        self,
        session: AsyncSession,
        *,
        type_name: str | None = None,
        name_like: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[dict[str, Any]], int]: ...

    async def search_entities_fuzzy(
        self, session: AsyncSession, query: str, *, top_k: int
    ) -> list[dict[str, Any]]: ...

    async def get_relation(self, session: AsyncSession, relation_id: str) -> dict[str, Any] | None: ...

    async def find_relation(
        self, session: AsyncSession, relation_type: str, head_entity_id: str, tail_entity_id: str
    ) -> dict[str, Any] | None: ...

    async def insert_relation(self, session: AsyncSession, r: RelationUpsert) -> dict[str, Any]: ...

    async def update_relation_merge(
        self,
        session: AsyncSession,
        relation_id: str,
        *,
        attributes: dict,
        source_refs: list[dict],
    ) -> dict[str, Any]: ...

    async def delete_relation(self, session: AsyncSession, relation_id: str) -> bool: ...

    async def neighbors(
        self,
        session: AsyncSession,
        entity_id: str,
        *,
        depth: int,
        relation_types: list[str] | None = None,
        limit: int = 50,
    ) -> dict[str, Any]: ...

    async def shortest_path(
        self, session: AsyncSession, from_id: str, to_id: str, *, max_hops: int
    ) -> dict[str, Any]: ...

    async def subgraph(
        self, session: AsyncSession, root_id: str, *, depth: int, max_nodes: int
    ) -> dict[str, Any]: ...
