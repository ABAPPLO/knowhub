"""VectorStore 协议（NFR-M2）：向量访问统一入口，替换 Qdrant 等实现时业务层零改动。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from sqlalchemy.ext.asyncio import AsyncSession


@dataclass
class SearchFilters:
    """检索元数据过滤（FR-2.2）：协议级结构，不泄漏 SQL。"""

    department: str | None = None
    tags: list[str] = field(default_factory=list)
    business_type: str | None = None
    document_ids: list[str] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not (
            self.department or self.tags or self.business_type or self.document_ids
        )


@runtime_checkable
class VectorStore(Protocol):
    async def upsert_chunk_embeddings(
        self, session: AsyncSession, items: list[tuple[str, list[float]]]
    ) -> int: ...

    async def search_chunks(
        self,
        session: AsyncSession,
        query_vector: list[float],
        *,
        top_k: int,
        filters: SearchFilters | None = None,
    ) -> list[dict[str, Any]]: ...

    async def search_chunks_trgm(
        self,
        session: AsyncSession,
        query_text: str,
        *,
        top_k: int,
        filters: SearchFilters | None = None,
    ) -> list[dict[str, Any]]: ...

    async def upsert_entity_name_embedding(
        self, session: AsyncSession, entity_id: str, vector: list[float]
    ) -> None: ...

    async def search_entities_semantic(
        self, session: AsyncSession, query_vector: list[float], *, top_k: int
    ) -> list[dict[str, Any]]: ...

    async def delete_by_document(self, session: AsyncSession, document_id: str) -> int: ...
