"""embedding 客户端：OpenAI 兼容 /v1/embeddings，端点/模型/维度/超时全配置（FR-2.3，NFR-D2）。

- 未配置 → EMBEDDING_NOT_CONFIGURED（503）；配置但不可达 → EMBEDDING_UNAVAILABLE（503）；
- 批级 3 次指数退避重试；并发信号量限制在途批数（design.md §2.4 NFR-P5）。
"""

from __future__ import annotations

import asyncio
import logging

import httpx

from ..app.config import Settings
from ..core.errors import AppError

logger = logging.getLogger("knowhub.embedding")

_RETRY_BACKOFF = (0.5, 1.0, 2.0)


class EmbeddingClient:
    def __init__(self, settings: Settings) -> None:
        self._s = settings
        self._semaphore = asyncio.Semaphore(max(1, settings.knowhub_embed_concurrency))

    @property
    def configured(self) -> bool:
        return self._s.embedding_configured

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """批量向量化；抛出 AppError(503) 而非返回空结果（AC-19）。"""
        if not self.configured:
            raise AppError(
                status_code=503,
                code="EMBEDDING_NOT_CONFIGURED",
                message="embedding 端点未配置（EMBEDDING_BASE_URL 为空），无法执行向量化检索",
            )
        payload = {"model": self._s.embedding_model, "input": texts}
        headers = {"Content-Type": "application/json"}
        if self._s.embedding_api_key:
            headers["Authorization"] = f"Bearer {self._s.embedding_api_key}"
        url = self._s.embedding_base_url.rstrip("/") + "/v1/embeddings"

        last_error: Exception | None = None
        async with self._semaphore:
            for attempt, backoff in enumerate(_RETRY_BACKOFF, start=1):
                try:
                    async with httpx.AsyncClient(timeout=self._s.embedding_timeout) as client:
                        resp = await client.post(url, json=payload, headers=headers)
                    if resp.status_code >= 500:
                        raise ConnectionError(f"embedding 端点返回 {resp.status_code}")
                    if resp.status_code >= 400:
                        raise AppError(
                            status_code=503,
                            code="EMBEDDING_UNAVAILABLE",
                            message=f"embedding 端点返回 {resp.status_code}：{resp.text[:200]}",
                        )
                    data = resp.json()["data"]
                    vectors = [item["embedding"] for item in sorted(data, key=lambda x: x["index"])]
                    if len(vectors) != len(texts):
                        raise ValueError(
                            f"embedding 端点返回数量不匹配（期望 {len(texts)}，实际 {len(vectors)}）"
                        )
                    for vec in vectors:
                        if len(vec) != self._s.embedding_dimension:
                            raise ValueError(
                                f"embedding 维度不匹配（期望 {self._s.embedding_dimension}，"
                                f"实际 {len(vec)}），请核对 EMBEDDING_DIMENSION 与端点模型"
                            )
                    return vectors
                except AppError:
                    raise
                except (httpx.HTTPError, ConnectionError, ValueError, KeyError) as exc:
                    last_error = exc
                    if attempt < len(_RETRY_BACKOFF):
                        await asyncio.sleep(backoff)
        raise AppError(
            status_code=503,
            code="EMBEDDING_UNAVAILABLE",
            message=f"embedding 端点不可达或响应异常：{last_error}",
        )

    async def embed_one(self, text: str) -> list[float]:
        vectors = await self.embed([text])
        return vectors[0]
