"""关系域 repositories：documents / chunks / tasks / 候选 / 本体 / 流程 / API Key / 幂等键。

NFR-M2 约束：`services/`、`api/`、`mcp/` 不得出现 SQL 方言细节，全部经此层访问。
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .models import (
    ApiKey,
    Chunk,
    Document,
    ExtractionCandidate,
    IdempotencyKey,
    OntologyEntityType,
    OntologyRelationType,
    Process,
    ProcessStep,
    Task,
)

# 文档状态机（FR-1.2；应用层校验，DB 不用 enum）
DOC_STATUSES = ("pending", "parsing", "chunking", "embedding", "ready", "failed", "deleted")
# 任务在跑态集合（NFR-R2 恢复对象）
TASK_INFLIGHT = ("parsing", "chunking", "embedding", "extracting")


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


# --------------------------------------------------------------------------
# 文档
# --------------------------------------------------------------------------
class DocumentsRepo:
    async def insert(self, session: AsyncSession, doc: Document) -> Document:
        session.add(doc)
        await session.flush()
        return doc

    async def get(self, session: AsyncSession, doc_id: str, include_deleted: bool = False) -> Document | None:
        doc = await session.get(Document, doc_id)
        if doc is None:
            return None
        if doc.status == "deleted" and not include_deleted:
            return None
        return doc

    async def list(
        self,
        session: AsyncSession,
        *,
        status: str | None = None,
        department: str | None = None,
        tag: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[Document], int]:
        cond = []
        if status:
            cond.append(Document.status == status)
        if department:
            cond.append(Document.department == department)
        if tag:
            cond.append(Document.tags.any(tag))  # => :tag = ANY(tags)
        base = select(Document).where(*cond) if cond else select(Document)
        total = await session.scalar(select(func.count()).select_from(base.subquery()))
        rows = await session.scalars(base.order_by(Document.created_at.desc()).offset(offset).limit(limit))
        return list(rows), int(total or 0)

    async def update_metadata(
        self,
        session: AsyncSession,
        doc_id: str,
        *,
        title: str | None = None,
        department: str | None = None,
        tags: list[str] | None = None,
        business_type: str | None = None,
    ) -> Document | None:
        doc = await session.get(Document, doc_id)
        if doc is None or doc.status == "deleted":
            return None
        if title is not None:
            doc.title = title
        if department is not None:
            doc.department = department
        if tags is not None:
            doc.tags = tags
        if business_type is not None:
            doc.business_type = business_type
        doc.updated_at = utcnow()
        await session.flush()
        await session.refresh(doc)  # async ORM：更新后刷新，避免过期属性懒加载
        return doc

    async def set_status(
        self,
        session: AsyncSession,
        doc_id: str,
        status: str,
        *,
        warning: str | None = None,
        clear_warning: bool = False,
    ) -> None:
        values: dict = {"status": status, "updated_at": utcnow()}
        if warning is not None:
            values["warning"] = warning
        if clear_warning:
            values["warning"] = None
        await session.execute(update(Document).where(Document.id == doc_id).values(**values))

    async def existing_ids(self, session: AsyncSession, ids: list[str]) -> set[str]:
        if not ids:
            return set()
        rows = await session.scalars(select(Document.id).where(Document.id.in_(ids)))
        return set(rows)


# --------------------------------------------------------------------------
# 切块
# --------------------------------------------------------------------------
class ChunksRepo:
    async def bulk_insert(self, session: AsyncSession, chunks: list[Chunk]) -> int:
        session.add_all(chunks)
        await session.flush()
        return len(chunks)

    async def delete_by_document(self, session: AsyncSession, document_id: str) -> int:
        # chunk 行与其向量同表：删行即删向量（D-软删除，一致性窗口 0）
        result = await session.execute(
            Chunk.__table__.delete().where(Chunk.document_id == document_id)
        )
        return result.rowcount

    async def list_by_document(self, session: AsyncSession, document_id: str) -> list[Chunk]:
        rows = await session.scalars(
            select(Chunk).where(Chunk.document_id == document_id).order_by(Chunk.seq)
        )
        return list(rows)

    async def count_by_document(self, session: AsyncSession, document_id: str) -> int:
        return int(
            await session.scalar(
                select(func.count()).where(Chunk.document_id == document_id)
            )
            or 0
        )


# --------------------------------------------------------------------------
# 任务（表队列：FOR UPDATE SKIP LOCKED，design.md §2.1）
# --------------------------------------------------------------------------
@dataclass
class ClaimedTask:
    id: str
    type: str
    document_id: str
    attempts: int


class TasksRepo:
    async def create(self, session: AsyncSession, task: Task) -> Task:
        session.add(task)
        await session.flush()
        return task

    async def get(self, session: AsyncSession, task_id: str) -> Task | None:
        return await session.get(Task, task_id)

    async def claim_next(self, session: AsyncSession) -> ClaimedTask | None:
        row = await session.execute(
            select(Task)
            .where(Task.status == "pending")
            .order_by(Task.requested_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        task = row.scalar()
        if task is None:
            return None
        next_status = "extracting" if task.type == "extract" else "parsing"
        task.status = next_status
        task.attempts += 1
        task.started_at = utcnow()
        await session.flush()
        return ClaimedTask(id=task.id, type=task.type, document_id=task.document_id, attempts=task.attempts)

    async def update_status(
        self,
        session: AsyncSession,
        task_id: str,
        status: str,
        *,
        error: str | None = None,
    ) -> None:
        values: dict = {"status": status}
        if status in ("done", "failed"):
            now = utcnow()
            values["finished_at"] = now
            task = await session.get(Task, task_id)
            started = task.started_at if task and task.started_at else now
            values["duration_ms"] = max(0, int((now - started).total_seconds() * 1000))
        if error is not None:
            values["error"] = error
        await session.execute(update(Task).where(Task.id == task_id).values(**values))

    async def list(
        self,
        session: AsyncSession,
        *,
        type: str | None = None,
        status: str | None = None,
        document_id: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[Task], int]:
        cond = []
        if type:
            cond.append(Task.type == type)
        if status:
            cond.append(Task.status == status)
        if document_id:
            cond.append(Task.document_id == document_id)
        base = select(Task).where(*cond) if cond else select(Task)
        total = await session.scalar(select(func.count()).select_from(base.subquery()))
        rows = await session.scalars(base.order_by(Task.requested_at.desc()).offset(offset).limit(limit))
        return list(rows), int(total or 0)

    async def recover_inflight(self, session: AsyncSession) -> dict[str, int]:
        """启动恢复（design.md §6.4）：在跑态任务 → pending（未超限）或 failed（超限）。"""
        reset = await session.execute(
            update(Task)
            .where(Task.status.in_(TASK_INFLIGHT), Task.attempts < Task.max_attempts)
            .values(status="pending", started_at=None)
        )
        failed = await session.execute(
            update(Task)
            .where(Task.status.in_(TASK_INFLIGHT), Task.attempts >= Task.max_attempts)
            .values(
                status="failed",
                error="服务重启中断且已达最大尝试次数，可 reprocess 重试",
                finished_at=utcnow(),
            )
        )
        return {"reset_pending": reset.rowcount, "marked_failed": failed.rowcount}

    async def backlog_by_status(self, session: AsyncSession) -> dict[tuple[str, str], int]:
        rows = await session.execute(
            select(Task.type, Task.status, func.count()).group_by(Task.type, Task.status)
        )
        return {(r[0], r[1]): int(r[2]) for r in rows}


# --------------------------------------------------------------------------
# 抽取候选
# --------------------------------------------------------------------------
class CandidatesRepo:
    async def insert_many(self, session: AsyncSession, items: list[ExtractionCandidate]) -> int:
        session.add_all(items)
        await session.flush()
        return len(items)

    async def get(self, session: AsyncSession, cand_id: str) -> ExtractionCandidate | None:
        return await session.get(ExtractionCandidate, cand_id)

    async def list(
        self,
        session: AsyncSession,
        task_id: str,
        *,
        status: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[ExtractionCandidate], int]:
        cond = [ExtractionCandidate.task_id == task_id]
        if status:
            cond.append(ExtractionCandidate.status == status)
        base = select(ExtractionCandidate).where(*cond)
        total = await session.scalar(select(func.count()).select_from(base.subquery()))
        rows = await session.scalars(
            base.order_by(ExtractionCandidate.created_at, ExtractionCandidate.id).offset(offset).limit(limit)
        )
        return list(rows), int(total or 0)

    async def set_status(
        self, session: AsyncSession, cand_id: str, status: str, result_id: str | None = None
    ) -> None:
        values: dict = {"status": status}
        if result_id is not None:
            values["result_id"] = result_id
        await session.execute(
            update(ExtractionCandidate).where(ExtractionCandidate.id == cand_id).values(**values)
        )


# --------------------------------------------------------------------------
# 本体
# --------------------------------------------------------------------------
class OntologyRepo:
    async def list_entity_types(self, session: AsyncSession) -> list[OntologyEntityType]:
        rows = await session.scalars(select(OntologyEntityType).order_by(OntologyEntityType.name))
        return list(rows)

    async def get_entity_type(self, session: AsyncSession, name: str) -> OntologyEntityType | None:
        return await session.get(OntologyEntityType, name)

    async def get_relation_type(self, session: AsyncSession, name: str) -> OntologyRelationType | None:
        return await session.get(OntologyRelationType, name)

    async def list_relation_types(self, session: AsyncSession) -> list[OntologyRelationType]:
        rows = await session.scalars(select(OntologyRelationType).order_by(OntologyRelationType.name))
        return list(rows)

    async def entity_type_reference(
        self, session: AsyncSession, type_name: str
    ) -> tuple[int, list[str]]:
        """被 graph_entities 引用的计数与样例 ID（D-本体删除拒绝策略）。"""
        from .models import GraphEntity

        total = await session.scalar(
            select(func.count()).where(GraphEntity.type == type_name)
        )
        samples = await session.scalars(
            select(GraphEntity.id).where(GraphEntity.type == type_name).limit(5)
        )
        return int(total or 0), list(samples)

    async def relation_type_reference(
        self, session: AsyncSession, type_name: str
    ) -> tuple[int, list[str]]:
        from .models import GraphRelation

        total = await session.scalar(
            select(func.count()).where(GraphRelation.relation_type == type_name)
        )
        samples = await session.scalars(
            select(GraphRelation.id).where(GraphRelation.relation_type == type_name).limit(5)
        )
        return int(total or 0), list(samples)

    async def graph_nonempty(self, session: AsyncSession) -> bool:
        from .models import GraphEntity, GraphRelation

        n_e = await session.scalar(select(func.count()).select_from(GraphEntity))
        n_r = await session.scalar(select(func.count()).select_from(GraphRelation))
        return int(n_e or 0) > 0 or int(n_r or 0) > 0

    async def delete_all_types(self, session: AsyncSession) -> None:
        await session.execute(OntologyRelationType.__table__.delete())
        await session.execute(OntologyEntityType.__table__.delete())


# --------------------------------------------------------------------------
# 流程
# --------------------------------------------------------------------------
class ProcessesRepo:
    async def insert_with_steps(
        self, session: AsyncSession, process: Process, steps: list[ProcessStep]
    ) -> Process:
        session.add(process)
        await session.flush()
        for s in steps:
            s.process_id = process.id
        session.add_all(steps)
        await session.flush()
        return process

    async def get(self, session: AsyncSession, process_id: str) -> tuple[Process, list[ProcessStep]] | None:
        proc = await session.get(Process, process_id)
        if proc is None:
            return None
        steps = await session.scalars(
            select(ProcessStep).where(ProcessStep.process_id == process_id).order_by(ProcessStep.seq)
        )
        return proc, list(steps)

    async def get_by_code_version(
        self, session: AsyncSession, code: str, version: int | None
    ) -> tuple[Process, list[ProcessStep]] | None:
        if version is None:
            row = await session.execute(
                select(Process).where(Process.code == code).order_by(Process.version.desc()).limit(1)
            )
        else:
            row = await session.execute(
                select(Process).where(Process.code == code, Process.version == version).limit(1)
            )
        proc = row.scalar()
        if proc is None:
            return None
        return await self.get(session, proc.id)

    async def list_by_code(
        self, session: AsyncSession, code: str, *, offset: int = 0, limit: int = 20
    ) -> tuple[list[Process], int]:
        base = select(Process).where(Process.code == code).order_by(Process.version.desc())
        total = await session.scalar(
            select(func.count()).select_from(select(Process).where(Process.code == code).subquery())
        )
        rows = await session.scalars(base.offset(offset).limit(limit))
        return list(rows), int(total or 0)

    async def max_version(self, session: AsyncSession, code: str) -> int:
        v = await session.scalar(select(func.max(Process.version)).where(Process.code == code))
        return int(v or 0)

    async def delete(self, session: AsyncSession, process_id: str) -> bool:
        proc = await session.get(Process, process_id)
        if proc is None:
            return False
        await session.delete(proc)
        await session.flush()
        return True

    async def search(
        self, session: AsyncSession, pattern: str, *, limit: int = 20
    ) -> list[tuple[Process, ProcessStep]]:
        """流程检索：名称/编码/步骤名/步骤说明 ILIKE 命中（FR-6.3），返回流程 + 命中步骤。"""
        from sqlalchemy import or_

        stmt = (
            select(Process, ProcessStep)
            .join(ProcessStep, ProcessStep.process_id == Process.id)
            .where(
                or_(
                    Process.name.ilike(pattern),
                    Process.code.ilike(pattern),
                    ProcessStep.name.ilike(pattern),
                    ProcessStep.description.ilike(pattern),
                )
            )
            .order_by(Process.code, Process.version.desc(), ProcessStep.seq)
            .limit(limit * 10)
        )
        rows = await session.execute(stmt)
        return [(r[0], r[1]) for r in rows]


# --------------------------------------------------------------------------
# API Key（SHA-256 哈希存储，按哈希点查——无 timing 面）
# --------------------------------------------------------------------------
class ApiKeysRepo:
    async def insert(self, session: AsyncSession, key: ApiKey) -> ApiKey:
        session.add(key)
        await session.flush()
        return key

    async def get_by_hash(self, session: AsyncSession, key_hash: str) -> ApiKey | None:
        row = await session.execute(select(ApiKey).where(ApiKey.key_hash == key_hash))
        return row.scalar()

    async def list(self, session: AsyncSession, *, offset: int = 0, limit: int = 20):
        base = select(ApiKey).order_by(ApiKey.created_at.desc())
        total = await session.scalar(select(func.count()).select_from(ApiKey))
        rows = await session.scalars(base.offset(offset).limit(limit))
        return list(rows), int(total or 0)

    async def get(self, session: AsyncSession, key_id: str) -> ApiKey | None:
        return await session.get(ApiKey, key_id)

    async def count_active_admin(self, session: AsyncSession) -> int:
        return int(
            await session.scalar(
                select(func.count()).where(ApiKey.role == "admin", ApiKey.status == "active")
            )
            or 0
        )

    async def touch_last_used(self, session: AsyncSession, key_id: str) -> None:
        await session.execute(
            update(ApiKey).where(ApiKey.id == key_id).values(last_used_at=utcnow())
        )


# --------------------------------------------------------------------------
# 幂等键（FR-7.2；24h 过期）
# --------------------------------------------------------------------------
class IdempotencyRepo:
    async def get(self, session: AsyncSession, key: str) -> IdempotencyKey | None:
        return await session.get(IdempotencyKey, key)

    async def put(
        self, session: AsyncSession, key: str, endpoint: str, fingerprint: str, response: dict
    ) -> None:
        session.add(
            IdempotencyKey(
                key=key, endpoint=endpoint, request_fingerprint=fingerprint, response=response
            )
        )
        await session.flush()

    async def delete_expired(self, session: AsyncSession, ttl_hours: int = 24) -> int:
        cutoff = utcnow() - timedelta(hours=ttl_hours)
        result = await session.execute(
            IdempotencyKey.__table__.delete().where(IdempotencyKey.created_at < cutoff)
        )
        return result.rowcount
