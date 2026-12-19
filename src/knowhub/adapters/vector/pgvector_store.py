"""PgvectorStore：pgvector 默认实现（关系库单实例承载向量，D-存储）。

- 查询走 HNSW（vector_cosine_ops），事务内 SET LOCAL hnsw.ef_search；
- 混合通道关键字用 pg_trgm similarity（P2，默认关，design.md §2.3）；
- 向量以文本绑定（`CAST(:v AS vector)`），维度由迁移期建列固化。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .base import SearchFilters

_CHUNK_COLUMNS = (
    "c.id, c.document_id, c.seq, c.text, c.char_start, c.char_end, c.page, c.section_path, "
    "d.title, d.department, d.tags, d.business_type, d.status AS doc_status"
)


def _vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(format(float(x), ".9g") for x in vector) + "]"


def _filter_clause(filters: SearchFilters | None) -> tuple[str, dict[str, Any]]:
    if filters is None:
        return "", {}
    clauses: list[str] = []
    params: dict[str, Any] = {}
    if filters.department:
        clauses.append("d.department = :f_department")
        params["f_department"] = filters.department
    if filters.tags:
        clauses.append("d.tags && CAST(:f_tags AS text[])")
        params["f_tags"] = list(filters.tags)
    if filters.business_type:
        clauses.append("d.business_type = :f_business_type")
        params["f_business_type"] = filters.business_type
    if filters.document_ids:
        clauses.append("d.id = ANY(CAST(:f_doc_ids AS text[])::text[])")
        params["f_doc_ids"] = list(filters.document_ids)
    if not clauses:
        return "", {}
    return " AND " + " AND ".join(clauses), params


def _row_to_hit(row: Any) -> dict[str, Any]:
    d = row._mapping
    return {
        "chunk_id": d["id"],
        "document_id": d["document_id"],
        "seq": d["seq"],
        "text": d["text"],
        "char_start": d["char_start"],
        "char_end": d["char_end"],
        "page": d["page"],
        "section_path": d["section_path"],
        "document": {
            "title": d["title"],
            "department": d["department"],
            "tags": list(d["tags"] or []),
            "business_type": d["business_type"],
            "status": d["doc_status"],
        },
    }


class PgvectorStore:
    """pgvector 实现私有调优（HNSW ef_search）经构造注入，协议层不含方言参数。"""

    def __init__(self, ef_search: int = 200) -> None:
        self._ef_search = ef_search

    async def upsert_chunk_embeddings(
        self, session: AsyncSession, items: list[tuple[str, list[float]]]
    ) -> int:
        if not items:
            return 0
        await session.execute(
            text("UPDATE chunks SET embedding = CAST(:v AS vector) WHERE id = :id"),
            [{"id": cid, "v": _vector_literal(vec)} for cid, vec in items],
        )
        return len(items)

    async def search_chunks(
        self,
        session: AsyncSession,
        query_vector: list[float],
        *,
        top_k: int,
        filters: SearchFilters | None = None,
    ) -> list[dict[str, Any]]:
        filter_sql, params = _filter_clause(filters)
        params.update({"qv": _vector_literal(query_vector), "top_k": top_k})
        # SET 是 utility 语句，不接受绑定参数；ef_search 为内部整数配置，安全内插
        await session.execute(text(f"SET LOCAL hnsw.ef_search = {int(self._ef_search)}"))
        result = await session.execute(
            text(
                f"SELECT {_CHUNK_COLUMNS}, 1 - (c.embedding <=> CAST(:qv AS vector)) AS score "
                "FROM chunks c JOIN documents d ON d.id = c.document_id "
                "WHERE d.status = 'ready' AND c.embedding IS NOT NULL"
                f"{filter_sql} "
                "ORDER BY c.embedding <=> CAST(:qv AS vector) LIMIT :top_k"
            ),
            params,
        )
        hits = []
        for row in result:
            hit = _row_to_hit(row)
            hit["score"] = float(row._mapping["score"])
            hits.append(hit)
        return hits

    async def search_chunks_trgm(
        self,
        session: AsyncSession,
        query_text: str,
        *,
        top_k: int,
        filters: SearchFilters | None = None,
    ) -> list[dict[str, Any]]:
        filter_sql, params = _filter_clause(filters)
        escaped = (
            query_text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        )
        params.update({"q": query_text, "qpat": f"%{escaped}%", "top_k": top_k})
        result = await session.execute(
            text(
                f"SELECT {_CHUNK_COLUMNS}, similarity(c.text, :q) AS score "
                "FROM chunks c JOIN documents d ON d.id = c.document_id "
                "WHERE d.status = 'ready' AND c.embedding IS NOT NULL "
                "AND (c.text ILIKE :qpat OR similarity(c.text, :q) > 0.3)"
                f"{filter_sql} "
                "ORDER BY similarity(c.text, :q) DESC LIMIT :top_k"
            ),
            params,
        )
        hits = []
        for row in result:
            hit = _row_to_hit(row)
            hit["score"] = float(row._mapping["score"])
            hits.append(hit)
        return hits

    async def upsert_entity_name_embedding(
        self, session: AsyncSession, entity_id: str, vector: list[float]
    ) -> None:
        await session.execute(
            text("UPDATE graph_entities SET name_embedding = CAST(:v AS vector) WHERE id = :id"),
            {"id": entity_id, "v": _vector_literal(vector)},
        )

    async def search_entities_semantic(
        self, session: AsyncSession, query_vector: list[float], *, top_k: int
    ) -> list[dict[str, Any]]:
        result = await session.execute(
            text(
                "SELECT id, type, name, aliases, attributes, source_refs, "
                "1 - (name_embedding <=> CAST(:qv AS vector)) AS score "
                "FROM graph_entities WHERE name_embedding IS NOT NULL "
                "ORDER BY name_embedding <=> CAST(:qv AS vector) LIMIT :top_k"
            ),
            {"qv": _vector_literal(query_vector), "top_k": top_k},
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

    async def delete_by_document(self, session: AsyncSession, document_id: str) -> int:
        # chunk 与向量同表（单 PG 承载），删行即删向量；D-软删除：删除一致性窗口 0
        result = await session.execute(
            text("DELETE FROM chunks WHERE document_id = :d"), {"d": document_id}
        )
        return result.rowcount
