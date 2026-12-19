"""文档接入业务（FR-1）：上传校验、元数据、删除级联（一致性窗口 0）、reprocess。"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from ..adapters.relational.models import Document, Task
from ..adapters.relational.repos import ChunksRepo, DocumentsRepo, TasksRepo
from ..app.config import Settings
from ..core.errors import AppError
from ..core.ids import new_id

MAX_FILE_BYTES = 100 * 1024 * 1024  # 100MB（§4.2 边界）
ALLOWED_EXTENSIONS = {"pdf", "docx", "md", "txt"}
MIME_BY_EXT = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "md": "text/markdown",
    "txt": "text/plain",
}


@dataclass
class UploadResult:
    document: Document
    task_id: str


def _check_magic(ext: str, data: bytes) -> None:
    """magic bytes 双校验（NFR-S3）：PDF %PDF-、DOCX PK zip 头；md/txt 需可解码文本。"""
    if ext == "pdf":
        if not data.startswith(b"%PDF"):
            raise AppError(415, "UNSUPPORTED_FILE_TYPE", "文件内容不是有效 PDF（缺少 %PDF 头）")
    elif ext == "docx":
        if not data.startswith(b"PK\x03\x04"):
            raise AppError(415, "UNSUPPORTED_FILE_TYPE", "文件内容不是有效 DOCX（缺少 ZIP 魔数）")
    else:
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            try:
                data.decode("gbk")
            except UnicodeDecodeError as exc:
                raise AppError(
                    415, "UNSUPPORTED_FILE_TYPE", "文本文件无法以 UTF-8/GBK 解码"
                ) from exc


class DocumentsService:
    def __init__(
        self,
        docs_repo: DocumentsRepo,
        chunks_repo: ChunksRepo,
        tasks_repo: TasksRepo,
        settings: Settings,
    ) -> None:
        self._docs = docs_repo
        self._chunks = chunks_repo
        self._tasks = tasks_repo
        self._s = settings

    async def upload(
        self,
        session: AsyncSession,
        *,
        data: bytes,
        filename: str,
        title: str,
        department: str | None,
        tags: list[str],
        business_type: str | None,
    ) -> UploadResult:
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if ext not in ALLOWED_EXTENSIONS:
            raise AppError(
                415,
                "UNSUPPORTED_FILE_TYPE",
                f"不支持的文件类型 .{ext}（允许：pdf/docx/md/txt）",
            )
        if len(data) > MAX_FILE_BYTES:
            raise AppError(413, "FILE_TOO_LARGE", f"文件超过 100MB 上限（{len(data)} 字节）")
        _check_magic(ext, data)

        doc_id = new_id("document")
        files_dir = Path(self._s.knowhub_files_dir)
        files_dir.mkdir(parents=True, exist_ok=True)
        file_path = files_dir / f"{doc_id}.{ext}"
        file_path.write_bytes(data)

        doc = Document(
            id=doc_id,
            title=title,
            department=department,
            tags=list(tags or []),
            business_type=business_type,
            source_filename=filename,
            mime_type=MIME_BY_EXT[ext],
            file_path=str(file_path),
            byte_size=len(data),
            checksum_sha256=hashlib.sha256(data).hexdigest(),
            status="pending",
        )
        await self._docs.insert(session, doc)
        task = Task(id=new_id("task"), type="parse", document_id=doc_id, status="pending")
        await self._tasks.create(session, task)
        return UploadResult(document=doc, task_id=task.id)

    async def get(self, session: AsyncSession, doc_id: str) -> Document:
        doc = await self._docs.get(session, doc_id)
        if doc is None:
            raise AppError(404, "DOCUMENT_NOT_FOUND", f"文档不存在：{doc_id}")
        return doc

    async def list(
        self,
        session: AsyncSession,
        *,
        status: str | None,
        department: str | None,
        tag: str | None,
        offset: int,
        limit: int,
    ):
        return await self._docs.list(
            session, status=status, department=department, tag=tag, offset=offset, limit=limit
        )

    async def patch_metadata(
        self,
        session: AsyncSession,
        doc_id: str,
        *,
        title: str | None,
        department: str | None,
        tags: list[str] | None,
        business_type: str | None,
    ) -> Document:
        doc = await self._docs.update_metadata(
            session,
            doc_id,
            title=title,
            department=department,
            tags=tags,
            business_type=business_type,
        )
        if doc is None:
            raise AppError(404, "DOCUMENT_NOT_FOUND", f"文档不存在：{doc_id}")
        return doc

    async def delete(self, session: AsyncSession, doc_id: str) -> dict:
        """D-软删除：单事务内硬删 chunks（含向量行）+ 文档行置 deleted（检索即刻不命中）。"""
        doc = await self._docs.get(session, doc_id, include_deleted=True)
        if doc is None:
            raise AppError(404, "DOCUMENT_NOT_FOUND", f"文档不存在：{doc_id}")
        deleted_chunks = await self._chunks.delete_by_document(session, doc_id)
        await self._docs.set_status(session, doc_id, "deleted")
        return {"deleted": doc_id, "removed_chunks": deleted_chunks}

    async def reprocess(self, session: AsyncSession, doc_id: str) -> dict:
        doc = await self._docs.get(session, doc_id, include_deleted=True)
        if doc is None:
            raise AppError(404, "DOCUMENT_NOT_FOUND", f"文档不存在：{doc_id}")
        if doc.status == "deleted":
            raise AppError(422, "VALIDATION_ERROR", "文档已删除，不能 reprocess")
        if not Path(doc.file_path).exists():
            raise AppError(
                422, "VALIDATION_ERROR", f"原件缺失：{doc.file_path}，无法重新解析"
            )
        await self._chunks.delete_by_document(session, doc_id)
        await self._docs.set_status(session, doc_id, "pending", clear_warning=True)
        task = Task(id=new_id("task"), type="parse", document_id=doc_id, status="pending")
        await self._tasks.create(session, task)
        return {"document_id": doc_id, "status": "pending", "task_id": task.id}
