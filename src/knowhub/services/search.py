"""RAG 检索链路（FR-2，design.md §6.5）：向量 →（可选）混合 RRF 融合 →（可选）重排。

- 未配置 → 503 EMBEDDING_NOT_CONFIGURED；不可达 → 503 EMBEDDING_UNAVAILABLE（1 次重试后即报）；
- HYBRID_SEARCH_ENABLED=true → pg_trgm 关键字通道 + RRF 融合（P2，默认关）；
- RERANK_BASE_URL 配置 → 对 top_k*4 候选重排取 top_k（P2，默认关）；
- 任一开关关闭时退化为纯向量且结果正确（FR-2.4）。
"""

from __future__ import annotations

import httpx

from ..adapters.vector.base import SearchFilters, VectorStore
from ..app.config import Settings
from ..core.errors import AppError
from .embedding import EmbeddingClient

RRF_K = 60


def rrf_fuse(ranked_lists: list[list[dict]], *, top_k: int) -> list[dict]:
    """Reciprocal Rank Fusion：score = Σ 1/(K + rank)。"""
    scores: dict[str, float] = {}
    best: dict[str, dict] = {}
    for lst in ranked_lists:
        for rank, item in enumerate(lst, start=1):
            cid = item["chunk_id"]
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (RRF_K + rank)
            best.setdefault(cid, item)
    fused = [
        {**best[cid], "score": round(s, 6)} for cid, s in sorted(scores.items(), key=lambda x: -x[1])
    ]
    return fused[:top_k]


class SearchService:
    def __init__(
        self,
        vector_store: VectorStore,
        embedding_client: EmbeddingClient,
        settings: Settings,
    ) -> None:
        self._vector = vector_store
        self._embed = embedding_client
        self._s = settings

    async def rag_search(
        self,
        session,
        *,
        query: str,
        top_k: int,
        filters: SearchFilters,
    ) -> dict:
        if not self._embed.configured:
            raise AppError(
                503,
                "EMBEDDING_NOT_CONFIGURED",
                "embedding 端点未配置（EMBEDDING_BASE_URL 为空），RAG 检索能力不可用",
            )
        query_vector = await self._embed.embed_one(query)

        vector_hits = await self._vector.search_chunks(
            session,
            query_vector,
            top_k=top_k,
            filters=filters,
        )
        channels = ["vector"]
        candidates = vector_hits

        if self._s.hybrid_search_enabled:
            keyword_hits = await self._vector.search_chunks_trgm(
                session, query, top_k=top_k, filters=filters
            )
            channels.append("keyword(trgm)")
            if keyword_hits:
                candidates = rrf_fuse([vector_hits, keyword_hits], top_k=top_k)

        if self._s.rerank_base_url and len(candidates) > 1:
            candidates = await self._rerank(query, candidates, top_k)
            channels.append("rerank")

        return {"channels": channels, "items": candidates[:top_k]}

    async def _rerank(self, query: str, candidates: list[dict], top_k: int) -> list[dict]:
        pool = candidates[: top_k * 4]
        payload = {
            "model": "rerank",
            "query": query,
            "documents": [c["text"] for c in pool],
            "top_n": top_k,
        }
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    self._s.rerank_base_url.rstrip("/") + "/v1/rerank", json=payload
                )
            if resp.status_code >= 400:
                raise RuntimeError(f"rerank 端点返回 {resp.status_code}")
            results = resp.json()["results"]
            reranked = []
            for r in results[:top_k]:
                item = pool[r["index"]]
                item = {**item, "score": float(r.get("score", item["score"]))}
                reranked.append(item)
            return reranked or pool[:top_k]
        except (httpx.HTTPError, KeyError, ValueError, RuntimeError, IndexError):
            # 重排失败退化为原序（P2 降级语义：关闭/失败不影响结果正确性）
            return candidates[:top_k]
