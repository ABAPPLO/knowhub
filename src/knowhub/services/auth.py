"""鉴权与 API Key 管理（D-鉴权，FR-9.4）。

- Key 形如 `kh_<32hex>`，库内只存 SHA-256 哈希（按哈希索引点查，无 timing 面）；
- 角色 admin/curator/reader 内联在 Key 记录上；
- bootstrap：启动期无 active admin 且 KNOWHUB_ADMIN_API_KEY 已设 → 自动创建。
"""

from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from ..adapters.relational.models import ApiKey
from ..adapters.relational.repos import ApiKeysRepo
from ..core.errors import AppError
from ..core.ids import new_id

ROLES = ("reader", "curator", "admin")  # 权限从低到高
ROLE_ORDER = {r: i for i, r in enumerate(ROLES)}

_KEY_RE = re.compile(r"^kh_[0-9a-f]{32}$")


def role_at_least(role: str, required: str) -> bool:
    return ROLE_ORDER.get(role, -1) >= ROLE_ORDER[required]


def hash_key(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def generate_key(role: str) -> tuple[str, str, str]:
    """返回 (完整 Key, key_hash, prefix)。完整 Key 只在创建响应出现一次。"""
    secret = f"kh_{secrets.token_hex(16)}"
    return secret, hash_key(secret), secret[:8]


@dataclass
class Principal:
    key_id: str
    role: str


class AuthService:
    def __init__(self, repo: ApiKeysRepo) -> None:
        self._repo = repo

    async def authenticate(self, session: AsyncSession, provided: str | None) -> Principal:
        if not provided:
            raise AppError(401, "AUTH_MISSING", "缺少 X-API-Key 请求头")
        key = await self._repo.get_by_hash(session, hash_key(provided))
        if key is None or key.status != "active":
            raise AppError(401, "AUTH_INVALID", "API Key 无效或已吊销")
        await self._repo.touch_last_used(session, key.id)
        return Principal(key_id=key.id, role=key.role)

    def require(self, principal: Principal, required_role: str) -> None:
        if not role_at_least(principal.role, required_role):
            raise AppError(
                403,
                "AUTH_FORBIDDEN",
                f"角色权限不足（需要 {required_role}，当前 {principal.role}）",
            )

    async def bootstrap_admin(self, session: AsyncSession, env_key: str) -> str | None:
        """启动期一次性 bootstrap；已存在 active admin 时不动作（可吊销轮换）。"""
        if not env_key or not _KEY_RE.match(env_key):
            return None
        if await self._repo.count_active_admin(session) > 0:
            return None
        record = ApiKey(
            id=new_id("api_key"),
            prefix=env_key[:8],
            key_hash=hash_key(env_key),
            role="admin",
        )
        await self._repo.insert(session, record)
        return record.id

    async def create_key(self, session: AsyncSession, role: str) -> dict:
        if role not in ROLES:
            raise AppError(422, "VALIDATION_ERROR", f"角色不合法：{role}（允许 admin/curator/reader）")
        raw, key_hash, prefix = generate_key(role)
        record = ApiKey(id=new_id("api_key"), prefix=prefix, key_hash=key_hash, role=role)
        await self._repo.insert(session, record)
        return {"key_id": record.id, "role": role, "api_key": raw}

    async def list_keys(self, session: AsyncSession, *, offset: int, limit: int):
        rows, total = await self._repo.list(session, offset=offset, limit=limit)
        # 列表只显 prefix+role+status+last_used_at，不回显完整 Key（NFR-S2）
        items = [
            {
                "id": r.id,
                "prefix": r.prefix,
                "role": r.role,
                "status": r.status,
                "created_at": r.created_at,
                "revoked_at": r.revoked_at,
                "last_used_at": r.last_used_at,
            }
            for r in rows
        ]
        return items, total

    async def revoke_key(self, session: AsyncSession, key_id: str) -> dict:
        key = await self._repo.get(session, key_id)
        if key is None:
            raise AppError(404, "KEY_NOT_FOUND", f"API Key 不存在：{key_id}")
        key.status = "revoked"
        key.revoked_at = datetime.now(timezone.utc)
        await session.flush()
        return {"revoked": key_id}
