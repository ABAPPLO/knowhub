"""版本化 SQL 迁移 + 幂等 runner（启动期执行，design.md §11.3 自举顺序第 1 步）。

- `schema_migrations` 表记录已应用版本，重放安全（幂等）。
- 001_init.sql 中的 `{{EMBEDDING_DIMENSION}}` 由当前配置替换；**维度在首次建库时固化**，
  之后若配置维度与库内实际维度不一致 → 启动失败并给出明确修复指引（RS-7）。
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

logger = logging.getLogger("knowhub.migrations")

MIGRATIONS_DIR = Path(__file__).parent

_VECTOR_DIM_RE = re.compile(r"^vector\((\d+)\)$")


class MigrationError(RuntimeError):
    pass


async def _ensure_migration_table(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                " version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
            )
        )


async def _applied_versions(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as conn:
        rows = await conn.execute(text("SELECT version FROM schema_migrations"))
        return {r[0] for r in rows}


async def _column_vector_dimension(conn, table: str, column: str) -> int | None:
    row = await conn.execute(
        text(
            "SELECT format_type(a.atttypid, a.atttypmod) AS t "
            "FROM pg_attribute a JOIN pg_class c ON a.attrelid = c.oid "
            "WHERE c.relname = :t AND a.attname = :col AND a.attnum > 0"
        ),
        {"t": table, "col": column},
    )
    result = row.scalar()
    if not result:
        return None
    m = _VECTOR_DIM_RE.match(result)
    return int(m.group(1)) if m else None


def split_statements(sql: str) -> list[str]:
    """按 ';' 拆分为单条语句（当前迁移只含 CREATE 语句，无函数体/分号字面量）。"""
    statements = []
    buffer: list[str] = []
    for line in sql.splitlines():
        stripped = line.strip()
        if stripped.startswith("--"):  # 注释行
            continue
        buffer.append(line)
        if stripped.endswith(";"):
            stmt = "\n".join(buffer).strip().rstrip(";").strip()
            if stmt:
                statements.append(stmt)
            buffer = []
    tail = "\n".join(buffer).strip()
    if tail:
        statements.append(tail.rstrip(";").strip())
    return statements


async def run_migrations(engine: AsyncEngine, embedding_dimension: int) -> list[str]:
    """应用全部未应用的迁移；返回本次应用的版本列表。"""
    await _ensure_migration_table(engine)
    applied = await _applied_versions(engine)

    sql_files = sorted(p for p in MIGRATIONS_DIR.glob("*.sql"))
    newly_applied: list[str] = []

    for path in sql_files:
        version = path.stem
        sql = path.read_text(encoding="utf-8").replace("{{EMBEDDING_DIMENSION}}", str(embedding_dimension))
        async with engine.begin() as conn:
            if version not in applied:
                for stmt in split_statements(sql):
                    await conn.execute(text(stmt))
                await conn.execute(
                    text("INSERT INTO schema_migrations (version) VALUES (:v)"), {"v": version}
                )
                newly_applied.append(version)
                logger.info("migration applied: %s", version)
            # 维度固化校验（含首次建库后的自检）
            for table, col in (("chunks", "embedding"), ("graph_entities", "name_embedding")):
                actual = await _column_vector_dimension(conn, table, col)
                if actual is not None and actual != embedding_dimension:
                    raise MigrationError(
                        f"向量维度不匹配：表 {table}.{col} 实际维度为 {actual}，"
                        f"当前 EMBEDDING_DIMENSION={embedding_dimension}。"
                        "维度在首次建库时固化；如需变更请先执行 scripts/reset_vectors.py "
                        "清空向量列并以新维度重建（RS-7，design.md §11.3），或将 EMBEDDING_DIMENSION 恢复为原值。"
                    )
    return newly_applied
