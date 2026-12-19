"""后台 worker：任务循环（表队列 SKIP LOCKED 认领）+ 阶段推进 + 超时控制 + 维护任务。

状态机（design.md §6.1）：
  parse:    pending → parsing → chunking → embedding → done（documents: … → ready）/ failed
  extract:  pending → extracting → done / failed
单文件失败不影响其他文档（FR-1.4）；解析走线程池 + 单文件超时（NFR-S3）。
"""

from __future__ import annotations

import asyncio
import logging
import time

from sqlalchemy import update

from ..adapters.relational.models import Chunk, ExtractionCandidate
from ..adapters.relational.repos import (
    CandidatesRepo,
    ChunksRepo,
    DocumentsRepo,
    IdempotencyRepo,
    OntologyRepo,
    TasksRepo,
)
from ..adapters.vector.base import VectorStore
from ..app.config import Settings
from ..core.ids import new_id
from ..core.metrics import TASKS_BACKLOG
from .parsers import ParseError, parse_file

logger = logging.getLogger("knowhub.worker")


class Worker:
    def __init__(
        self,
        session_factory,
        settings: Settings,
        embedding_client,
        extraction_client,
        vector_store: VectorStore,
    ) -> None:
        self._sessions = session_factory
        self._s = settings
        self._embedding = embedding_client
        self._extraction = extraction_client
        self._vector = vector_store
        self._docs = DocumentsRepo()
        self._chunks = ChunksRepo()
        self._tasks = TasksRepo()
        self._candidates = CandidatesRepo()
        self._ontology = OntologyRepo()
        self._stop = asyncio.Event()
        self._last_maintenance = 0.0

    async def run(self) -> None:
        logger.info("worker started (poll interval 1s)")
        while not self._stop.is_set():
            processed = False
            try:
                processed = await self._process_one()
            except Exception:
                logger.exception("worker iteration failed (isolated, continuing)")
            await self._maintenance()
            if not processed:
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=1.0)
                except asyncio.TimeoutError:
                    pass
        logger.info("worker stopped")

    def stop(self) -> None:
        self._stop.set()

    # ------------------------------------------------------------------
    async def _process_one(self) -> bool:
        async with self._sessions() as session:
            async with session.begin():
                claimed = await self._tasks.claim_next(session)
        if claimed is None:
            return False
        if claimed.type == "parse":
            await self._run_parse(claimed)
        elif claimed.type == "extract":
            await self._run_extract(claimed)
        else:
            async with self._sessions() as session:
                async with session.begin():
                    await self._tasks.update_status(
                        session, claimed.id, "failed", error=f"未知任务类型：{claimed.type}"
                    )
        return True

    async def _fail(self, task_id: str, document_id: str, message: str, warning: str | None = None) -> None:
        async with self._sessions() as session:
            async with session.begin():
                await self._tasks.update_status(session, task_id, "failed", error=message)
                await self._docs.set_status(session, document_id, "failed", warning=warning)

    # ---------------- 解析管道（FR-1.1~1.4）----------------
    async def _run_parse(self, claimed) -> None:
        task_id, doc_id = claimed.id, claimed.document_id
        async with self._sessions() as session:
            async with session.begin():
                doc = await self._docs.get(session, doc_id, include_deleted=True)
                if doc is None or doc.status == "deleted":
                    await self._tasks.update_status(session, task_id, "failed", error="文档已删除，任务中止")
                    return
                await self._docs.set_status(session, doc_id, "parsing")

        ext = doc.file_path.rsplit(".", 1)[-1].lower()
        try:
            sections = await asyncio.wait_for(
                asyncio.to_thread(parse_file, doc.file_path, ext),
                timeout=self._s.knowhub_parse_timeout,
            )
        except asyncio.TimeoutError:
            await self._fail(
                task_id, doc_id,
                f"解析超时（>{self._s.knowhub_parse_timeout}s，NFR-S3 资源限制），可 reprocess 重试",
            )
            return
        except ParseError as exc:
            warning = "PDF 无文本层，需 OCR（二期）" if "无文本层" in str(exc) else None
            await self._fail(task_id, doc_id, str(exc), warning=warning)
            logger.warning("parse failed", extra={"task_id": task_id, "document_id": doc_id})
            return
        except FileNotFoundError:
            await self._fail(task_id, doc_id, f"原件缺失：{doc.file_path}")
            return
        except Exception as exc:
            await self._fail(task_id, doc_id, f"解析异常（已隔离）：{exc}")
            logger.exception("unexpected parse error", extra={"task_id": task_id})
            return

        # ---- chunking：切块落库（血缘：char 偏移/页码/章节路径）----
        from ..services.chunking import chunk_sections

        spans = chunk_sections(sections)
        async with self._sessions() as session:
            async with session.begin():
                await self._tasks.update_status(session, task_id, "chunking")
                await self._docs.set_status(session, doc_id, "chunking")
                await self._chunks.delete_by_document(session, doc_id)  # reprocess 安全
                await self._chunks.bulk_insert(
                    session,
                    [
                        Chunk(
                            id=new_id("chunk"),
                            document_id=doc_id,
                            seq=span.seq,
                            text=span.text,
                            char_start=span.char_start,
                            char_end=span.char_end,
                            page=span.page,
                            section_path=span.section_path,
                        )
                        for span in spans
                    ],
                )
        if not spans:
            await self._fail(task_id, doc_id, "解析后无有效文本内容（空文档）")
            return

        # ---- embedding：分批向量化（批失败 → 任务 failed，错误含端点/模型/批次）----
        async with self._sessions() as session:
            async with session.begin():
                await self._tasks.update_status(session, task_id, "embedding")
                await self._docs.set_status(session, doc_id, "embedding")
                rows = await self._chunks.list_by_document(session, doc_id)

        batch_size = max(1, self._s.knowhub_embed_batch_size)
        for start in range(0, len(rows), batch_size):
            batch = rows[start : start + batch_size]
            batch_no = start // batch_size + 1
            try:
                vectors = await self._embedding.embed([c.text for c in batch])
                async with self._sessions() as session:
                    async with session.begin():
                        await self._vector.upsert_chunk_embeddings(
                            session, [(c.id, v) for c, v in zip(batch, vectors)]
                        )
            except Exception as exc:
                await self._fail(
                    task_id,
                    doc_id,
                    f"embedding 批次 {batch_no} 失败（端点 {self._s.embedding_base_url}，"
                    f"模型 {self._s.embedding_model}，批大小 {len(batch)}）：{exc}",
                )
                return

        async with self._sessions() as session:
            async with session.begin():
                await self._tasks.update_status(session, task_id, "done")
                await self._docs.set_status(session, doc_id, "ready")
        logger.info("document ready", extra={"task_id": task_id, "document_id": doc_id})

    # ---------------- 抽取管道（FR-4.1/4.2）----------------
    async def _run_extract(self, claimed) -> None:
        task_id, doc_id = claimed.id, claimed.document_id
        async with self._sessions() as session:
            async with session.begin():
                await self._tasks.update_status(session, task_id, "extracting")
                doc = await self._docs.get(session, doc_id)
                if doc is None or doc.status != "ready":
                    await self._tasks.update_status(
                        session, task_id, "failed", error=f"文档不可抽取（状态 {None if doc is None else doc.status}）"
                    )
                    return
                rows = await self._chunks.list_by_document(session, doc_id)
                entity_types = [t.name for t in await self._ontology.list_entity_types(session)]
                relation_types = [
                    {"name": t.name, "head_type": t.head_type, "tail_type": t.tail_type}
                    for t in await self._ontology.list_relation_types(session)
                ]

        total_candidates = 0
        for chunk in rows:
            try:
                result = await self._extraction.extract(chunk.text, entity_types, relation_types)
            except Exception as exc:
                async with self._sessions() as session:
                    async with session.begin():
                        await self._tasks.update_status(session, task_id, "failed", error=str(exc))
                return
            pending: list[ExtractionCandidate] = []
            for ent in result.get("entities", []) or []:
                if not ent.get("type") or not ent.get("name"):
                    continue
                pending.append(
                    ExtractionCandidate(
                        id=new_id("candidate"),
                        task_id=task_id,
                        kind="entity",
                        entity_type=str(ent["type"]),
                        name=str(ent["name"]),
                        attributes=dict(ent.get("attributes") or {}),
                        source={
                            "document_id": doc_id,
                            "chunk_id": chunk.id,
                            "snippet": chunk.text[:120],
                        },
                    )
                )
            for rel in result.get("relations", []) or []:
                if not rel.get("relation_type"):
                    continue
                pending.append(
                    ExtractionCandidate(
                        id=new_id("candidate"),
                        task_id=task_id,
                        kind="relation",
                        relation_type=str(rel["relation_type"]),
                        head_ref=rel.get("head") or rel.get("head_ref"),
                        tail_ref=rel.get("tail") or rel.get("tail_ref"),
                        attributes=dict(rel.get("attributes") or {}),
                        source={
                            "document_id": doc_id,
                            "chunk_id": chunk.id,
                            "snippet": chunk.text[:120],
                        },
                    )
                )
            if pending:
                async with self._sessions() as session:
                    async with session.begin():
                        await self._candidates.insert_many(session, pending)
                total_candidates += len(pending)

        async with self._sessions() as session:
            async with session.begin():
                await self._tasks.update_status(session, task_id, "done")
        logger.info(
            "extraction done",
            extra={"task_id": task_id, "document_id": doc_id},
        )

    # ---------------- 维护：幂等键过期清理 + 任务积压 Gauge ----------------
    async def _maintenance(self) -> None:
        now = time.monotonic()
        if now - self._last_maintenance < 10.0:
            return
        self._last_maintenance = now
        try:
            async with self._sessions() as session:
                async with session.begin():
                    await IdempotencyRepo().delete_expired(session)
                    backlog = await self._tasks.backlog_by_status(session)
            for (ttype, status), count in backlog.items():
                TASKS_BACKLOG.labels(type=ttype, status=status).set(count)
        except Exception:
            logger.debug("maintenance cycle skipped", exc_info=True)
