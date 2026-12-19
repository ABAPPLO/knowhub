"""流程知识业务（FR-6）：版本化（D-流程版本号）、引用校验、检索（步骤级命中定位）。

- version 递增整数：创建时不传则同 code 下 max+1 由服务端分配；(code, version) 唯一；
  显式传入已存在版本 → 409 PROCESS_VERSION_CONFLICT；
- 校验：步骤 seq 重复 → 422 DUPLICATE_STEP_ORDER；引用不存在 document_id / entity_id
  → 422 PROCESS_INVALID_REFERENCE；
- 检索：名称/编码/步骤名/步骤说明关键字命中，返回流程 + matched_steps 定位（AC-15）；
  默认只返回各 code 的最新版本并标注 latest（AC-13）。
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from ..adapters.graph.base import GraphStore
from ..adapters.relational.models import Process, ProcessStep
from ..adapters.relational.repos import DocumentsRepo, ProcessesRepo
from ..core.errors import AppError
from ..core.ids import new_id


def validate_steps(steps: list[dict]) -> None:
    if not steps:
        raise AppError(422, "VALIDATION_ERROR", "流程至少包含一个步骤")
    seqs = [s["seq"] for s in steps]
    dupes = sorted({x for x in seqs if seqs.count(x) > 1})
    if dupes:
        raise AppError(
            422,
            "DUPLICATE_STEP_ORDER",
            f"步骤顺序号重复：{dupes}",
            details={"duplicate_seq": dupes},
        )


class ProcessesService:
    def __init__(
        self,
        repo: ProcessesRepo,
        documents_repo: DocumentsRepo,
        graph_store: GraphStore,
    ) -> None:
        self._repo = repo
        self._docs = documents_repo
        self._graph = graph_store

    async def create(
        self,
        session: AsyncSession,
        *,
        code: str,
        name: str,
        version: int | None,
        description: str | None,
        steps: list[dict],
    ) -> dict:
        validate_steps(steps)
        # 引用存在性校验（FR-6.4）
        doc_ids = sorted({d for s in steps for d in s.get("document_ids", [])})
        ent_ids = sorted({e for s in steps for e in s.get("entity_ids", [])})
        missing_docs = sorted(set(doc_ids) - await self._docs.existing_ids(session, list(doc_ids)))
        existing_ents = await self._graph.existing_entity_ids(session, list(ent_ids))
        missing_ents = sorted(set(ent_ids) - existing_ents)
        if missing_docs or missing_ents:
            raise AppError(
                422,
                "PROCESS_INVALID_REFERENCE",
                "流程引用了不存在的 document_id / entity_id",
                details={
                    "missing_document_ids": missing_docs,
                    "missing_entity_ids": missing_ents,
                },
            )
        # 版本分配（D-流程版本号）
        if version is None:
            version = await self._repo.max_version(session, code) + 1
        elif await self._repo.get_by_code_version(session, code, version):
            raise AppError(
                409,
                "PROCESS_VERSION_CONFLICT",
                f"流程 {code} v{version} 已存在",
            )
        process = Process(id=new_id("process"), code=code, name=name, version=version, description=description)
        step_rows = [
            ProcessStep(
                id=new_id("process"),  # 前缀复用 prc_（步骤无独立前缀，D-ID 前缀表未列）
                process_id=None,
                seq=s["seq"],
                name=s["name"],
                description=s.get("description"),
                params=s.get("params", {}),
                document_ids=list(s.get("document_ids", [])),
                entity_ids=list(s.get("entity_ids", [])),
            )
            for s in sorted(steps, key=lambda x: x["seq"])
        ]
        await self._repo.insert_with_steps(session, process, step_rows)
        return await self.get(session, process.id)

    async def get(self, session: AsyncSession, process_id: str) -> dict:
        found = await self._repo.get(session, process_id)
        if found is None:
            raise AppError(404, "PROCESS_NOT_FOUND", f"流程不存在：{process_id}")
        return await self._serialize(session, found[0], found[1], single=True)

    async def list_by_code(self, session: AsyncSession, code: str, *, offset: int, limit: int):
        rows, total = await self._repo.list_by_code(session, code, offset=offset, limit=limit)
        max_version = await self._repo.max_version(session, code)
        items = []
        for proc in rows:
            found = await self._repo.get(session, proc.id)
            items.append(
                {
                    "id": proc.id,
                    "code": proc.code,
                    "name": proc.name,
                    "version": proc.version,
                    "latest": proc.version == max_version,
                    "description": proc.description,
                    "created_at": proc.created_at,
                    "updated_at": proc.updated_at,
                    "steps": self._steps(found[1]),
                }
            )
        return items, total

    async def search(
        self,
        session: AsyncSession,
        *,
        query: str,
        code: str | None,
        version: int | None,
        top_k: int,
    ) -> list[dict]:
        pattern = f"%{query}%"
        if code:
            found = await self._repo.get_by_code_version(session, code, version)
            pairs = [(found[0], s) for s in found[1]] if found else []
            # 指定 code 时仍按关键字过滤步骤命中
            pairs = [p for p in pairs if self._pair_matches(p[0], p[1], pattern)]
        else:
            pairs = await self._repo.search(session, pattern, limit=top_k * 5)
        # 默认仅各 code 最新版本（FR-6.2）
        by_code: dict[str, dict] = {}
        for proc, step in pairs:
            entry = by_code.setdefault(
                proc.code,
                {
                    "id": None,
                    "code": proc.code,
                    "name": proc.name,
                    "version": proc.version,
                    "latest": True,
                    "description": proc.description,
                    "matched_steps": [],
                    "_seen_versions": {proc.version},
                },
            )
            if proc.version > entry["version"]:
                entry.update({"id": proc.id, "version": proc.version, "name": proc.name,
                              "description": proc.description})
                entry["matched_steps"] = []
            if proc.version == entry["version"] and step is not None:
                entry["matched_steps"].append({"seq": step.seq, "name": step.name})
            entry["_seen_versions"].add(proc.version)
        for entry in by_code.values():
            entry.pop("_seen_versions", None)
            entry["latest"] = entry["version"] == await self._repo.max_version(session, entry["code"])
        return list(by_code.values())[:top_k]

    async def delete(self, session: AsyncSession, process_id: str) -> dict:
        ok = await self._repo.delete(session, process_id)
        if not ok:
            raise AppError(404, "PROCESS_NOT_FOUND", f"流程不存在：{process_id}")
        return {"deleted": process_id}

    @staticmethod
    def _pair_matches(proc: Process, step: ProcessStep, pattern: str) -> bool:
        """实例级子串匹配（pattern 为 '%q%' 形式）。"""
        needle = pattern.strip("%").lower()

        def contains(text: str | None) -> bool:
            return bool(text) and needle in text.lower()

        return contains(proc.name) or contains(proc.code) or contains(step.name) or contains(step.description)

    async def _serialize(self, session: AsyncSession, proc: Process, steps: list[ProcessStep], *, single: bool) -> dict:
        max_version = await self._repo.max_version(session, proc.code)
        return {
            "id": proc.id,
            "code": proc.code,
            "name": proc.name,
            "version": proc.version,
            "latest": proc.version == max_version,
            "description": proc.description,
            "created_at": proc.created_at,
            "updated_at": proc.updated_at,
            "steps": self._steps(steps),
        }

    @staticmethod
    def _steps(steps: list[ProcessStep]) -> list[dict]:
        return [
            {
                "id": s.id,
                "seq": s.seq,
                "name": s.name,
                "description": s.description,
                "params": dict(s.params or {}),
                "document_ids": list(s.document_ids or []),
                "entity_ids": list(s.entity_ids or []),
            }
            for s in steps
        ]
