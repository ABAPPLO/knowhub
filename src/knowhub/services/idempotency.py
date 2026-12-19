"""幂等键（FR-7.2，design.md §7.1）：覆盖 POST /documents 与 POST /processes。

同 Key 同指纹 → 重放首响（响应头 Idempotency-Replayed: true）；
同 Key 异指纹 → 409 IDEMPOTENCY_CONFLICT；24h 过期（worker 顺带清理）。
"""

from __future__ import annotations

import hashlib
import json

from sqlalchemy.ext.asyncio import AsyncSession

from ..adapters.relational.repos import IdempotencyRepo
from ..core.errors import AppError


def _normalize(value: object) -> object:
    """列表排序归一（标签/步骤顺序不影响指纹；dict 以 JSON 序列化定序）。"""
    if isinstance(value, list):
        items = [_normalize(x) for x in value]
        return sorted(items, key=lambda x: json.dumps(x, ensure_ascii=False, sort_keys=True, default=str))
    if isinstance(value, dict):
        return {k: _normalize(v) for k, v in value.items()}
    return value


def fingerprint(endpoint: str, *parts: object) -> str:
    payload = json.dumps(
        [endpoint] + [_normalize(p) for p in parts], ensure_ascii=False, sort_keys=True, default=str
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class IdempotencyService:
    def __init__(self, repo: IdempotencyRepo) -> None:
        self._repo = repo

    async def check(
        self, session: AsyncSession, key: str | None, endpoint: str, fp: str
    ) -> dict | None:
        """命中且指纹一致 → 返回存储的首响；不一致 → 409；未命中/无 Key → None。"""
        if not key:
            return None
        record = await self._repo.get(session, key)
        if record is None:
            return None
        if record.request_fingerprint != fp:
            raise AppError(
                409,
                "IDEMPOTENCY_CONFLICT",
                f"幂等键 {key} 已绑定其他请求体（endpoint={record.endpoint}）",
            )
        return dict(record.response or {})

    async def store(self, session: AsyncSession, key: str | None, endpoint: str, fp: str, response: dict) -> None:
        if not key:
            return
        await self._repo.put(session, key, endpoint, fp, response)
