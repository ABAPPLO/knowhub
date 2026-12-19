"""知识抽取业务（FR-4）：任务触发、候选确认入图（合并语义）、拒绝。

- 触发条件：文档 ready；LLM 未配置 → 503 EXTRACTION_NOT_CONFIGURED（NFR-D2）；
- 确认实体 → GraphService.upsert_entity（同类同名合并，AC-10）；
- 确认关系 → 解析 head/tail_ref；头/尾实体不存在 → 422 EXTRACTION_HEADTAIL_MISSING
  （先确实体再确关系，行为确定）；本体校验 → 422 ONTOLOGY_VIOLATION（FR-4.4 同一套校验器）。
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from ..adapters.relational.models import ExtractionCandidate, Task
from ..adapters.relational.repos import CandidatesRepo, DocumentsRepo, TasksRepo
from ..core.errors import AppError
from ..core.ids import new_id
from .extraction_client import ExtractionClient
from .graph import GraphService


class ExtractionService:
    def __init__(
        self,
        docs_repo: DocumentsRepo,
        tasks_repo: TasksRepo,
        candidates_repo: CandidatesRepo,
        client: ExtractionClient,
        graph: GraphService,
    ) -> None:
        self._docs = docs_repo
        self._tasks = tasks_repo
        self._candidates = candidates_repo
        self._client = client
        self._graph = graph

    async def trigger(self, session: AsyncSession, document_id: str) -> dict:
        if not self._client.configured:
            raise AppError(
                503,
                "EXTRACTION_NOT_CONFIGURED",
                "抽取 LLM 端点未配置（EXTRACTION_BASE_URL / EXTRACTION_MODEL）",
            )
        doc = await self._docs.get(session, document_id)
        if doc is None:
            raise AppError(404, "DOCUMENT_NOT_FOUND", f"文档不存在：{document_id}")
        if doc.status != "ready":
            raise AppError(
                422,
                "VALIDATION_ERROR",
                f"文档状态为 {doc.status}，仅 ready 文档可触发抽取",
            )
        task = Task(id=new_id("task"), type="extract", document_id=document_id, status="pending")
        await self._tasks.create(session, task)
        return {"task_id": task.id, "document_id": document_id, "status": "pending"}

    async def list_candidates(
        self,
        session: AsyncSession,
        task_id: str,
        *,
        status: str | None,
        offset: int,
        limit: int,
    ):
        task = await self._tasks.get(session, task_id)
        if task is None:
            raise AppError(404, "TASK_NOT_FOUND", f"任务不存在：{task_id}")
        rows, total = await self._candidates.list(
            session, task_id, status=status, offset=offset, limit=limit
        )
        return [self._candidate_dict(c) for c in rows], total

    async def confirm(self, session: AsyncSession, candidate_id: str) -> dict:
        cand = await self._get_candidate(session, candidate_id)
        if cand.status != "pending":
            raise AppError(
                422,
                "VALIDATION_ERROR",
                f"候选已处于终态 {cand.status}",
            )
        if cand.kind == "entity":
            result = await self._graph.upsert_entity(
                session,
                type=cand.entity_type,
                name=cand.name,
                attributes=dict(cand.attributes or {}),
                source_refs=[self._source(cand)],
            )
            await self._candidates.set_status(session, candidate_id, "confirmed", result_id=result["id"])
            return {"candidate_id": candidate_id, "status": "confirmed", "result": self._public_entity(result)}
        head = cand.head_ref or {}
        tail = cand.tail_ref or {}
        result = await self._graph.upsert_relation(
            session,
            relation_type=cand.relation_type,
            head=head,
            tail=tail,
            attributes=dict(cand.attributes or {}),
            source_refs=[self._source(cand)],
        )
        await self._candidates.set_status(session, candidate_id, "confirmed", result_id=result["id"])
        return {"candidate_id": candidate_id, "status": "confirmed", "result": result}

    async def reject(self, session: AsyncSession, candidate_id: str) -> dict:
        cand = await self._get_candidate(session, candidate_id)
        if cand.status != "pending":
            raise AppError(422, "VALIDATION_ERROR", f"候选已处于终态 {cand.status}")
        await self._candidates.set_status(session, candidate_id, "rejected")
        return {"candidate_id": candidate_id, "status": "rejected"}

    async def _get_candidate(self, session: AsyncSession, candidate_id: str) -> ExtractionCandidate:
        cand = await self._candidates.get(session, candidate_id)
        if cand is None:
            raise AppError(404, "CANDIDATE_NOT_FOUND", f"候选不存在：{candidate_id}")
        return cand

    @staticmethod
    def _source(cand: ExtractionCandidate) -> dict:
        """候选血缘（FR-4.1）：来源 document_id + chunk 定位 + 片段。"""
        src = dict(cand.source or {})
        return {
            "document_id": src.get("document_id"),
            "chunk_id": src.get("chunk_id"),
            "snippet": src.get("snippet", ""),
        }

    @staticmethod
    def _candidate_dict(c: ExtractionCandidate) -> dict:
        return {
            "id": c.id,
            "task_id": c.task_id,
            "kind": c.kind,
            "entity_type": c.entity_type,
            "name": c.name,
            "attributes": dict(c.attributes or {}),
            "relation_type": c.relation_type,
            "head_ref": c.head_ref,
            "tail_ref": c.tail_ref,
            "source": dict(c.source or {}),
            "status": c.status,
            "result_id": c.result_id,
            "created_at": c.created_at,
        }

    @staticmethod
    def _public_entity(ent: dict) -> dict:
        return {k: v for k, v in ent.items() if k in (
            "id", "type", "name", "aliases", "attributes", "source_refs", "source_count"
        )}
