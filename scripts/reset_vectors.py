#!/usr/bin/env python3
"""向量维度变更维护脚本（RS-7，design.md §11.3）。

EMBEDDING_DIMENSION 在首次建库时固化；投产后变更维度：
  1. 停止写入（停 app 或暂停上传）；
  2. python scripts/reset_vectors.py --new-dimension 512
     （ALTER 向量列维度 → 清空已有向量 → 全部文档回到 pending 重建任务，re-embed 走新维度）；
  3. 以 EMBEDDING_DIMENSION=512 重启 app，worker 自动重灌。

用法：
  KNOWHUB_DATABASE_URL=postgresql+asyncpg://knowhub:knowhub@localhost:5432/knowhub \
      python scripts/reset_vectors.py --new-dimension 512 [--dry-run]
"""

from __future__ import annotations

import argparse
import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=None, help="缺省取 KNOWHUB_DATABASE_URL")
    parser.add_argument("--new-dimension", type=int, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    import os

    url = args.database_url or os.environ.get("KNOWHUB_DATABASE_URL")
    if not url:
        parser.error("需要 --database-url 或 KNOWHUB_DATABASE_URL")

    engine = create_async_engine(url)
    statements = [
        "ALTER TABLE chunks ALTER COLUMN embedding TYPE vector(:d)",
        "ALTER TABLE graph_entities ALTER COLUMN name_embedding TYPE vector(:d)",
        "UPDATE chunks SET embedding = NULL",
        "UPDATE graph_entities SET name_embedding = NULL",
        "UPDATE documents SET status='pending' WHERE status IN ('ready','failed')",
        "INSERT INTO tasks (id, type, document_id, status) "
        " SELECT 'tsk_' || md5(random()::text || id), 'parse', id, 'pending' "
        "   FROM documents WHERE status = 'pending'",
    ]
    async with engine.begin() as conn:
        for stmt in statements:
            if args.dry_run:
                print(f"[dry-run] {stmt}")
                continue
            await conn.execute(text(stmt), {"d": args.new_dimension} if ":d" in stmt else {})
            print(f"executed: {stmt.split(' ')[0]} …")
    await engine.dispose()
    print("done" if not args.dry_run else "dry-run done（未改动）")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
