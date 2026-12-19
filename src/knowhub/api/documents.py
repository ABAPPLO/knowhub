"""文档接入端点（FR-1.1/1.5/1.6，design.md §7.3）——写/读均为 C/A（管理面）。"""

from __future__ import annotations

import hashlib
import json
from typing import Annotated

from fastapi import APIRouter, File, Form, Header, Response, UploadFile

from ..app.deps import ContainerDep, CuratorDep, PageDep, SessionDep
from ..core.errors import AppError
from ..services.idempotency import fingerprint

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])


def _doc_dict(doc) -> dict:
    return {
        "id": doc.id,
        "title": doc.title,
        "department": doc.department,
        "tags": list(doc.tags or []),
        "business_type": doc.business_type,
        "source_filename": doc.source_filename,
        "mime_type": doc.mime_type,
        "byte_size": doc.byte_size,
        "checksum_sha256": doc.checksum_sha256,
        "status": doc.status,
        "warning": doc.warning,
        "created_at": doc.created_at,
        "updated_at": doc.updated_at,
    }


@router.post("", status_code=201, summary="上传文档（multipart）+ 元数据")
async def upload_document(
    session: SessionDep,
    container: ContainerDep,
    principal: CuratorDep,
    file: Annotated[UploadFile, File(description="PDF/DOCX/MD/TXT，≤100MB")],
    title: Annotated[str, Form(description="标题")] = "",
    department: Annotated[str, Form(description="来源部门")] = "",
    tags: Annotated[list[str] | None, Form(description="标签（可重复字段）")] = None,
    business_type: Annotated[str, Form(description="业务类型")] = "",
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
):
    data = await file.read()
    filename = file.filename or "upload"
    checksum = hashlib.sha256(data).hexdigest()
    fp = fingerprint(
        "POST /api/v1/documents",
        title,
        department,
        sorted(tags or []),
        business_type,
        filename,
        checksum,
    )
    replayed = await container.idempotency.check(
        session, idempotency_key, "POST /api/v1/documents", fp
    )
    if replayed is not None:
        return Response(
            content=json.dumps(replayed, ensure_ascii=False, default=str),
            media_type="application/json",
            status_code=201,
            headers={"Idempotency-Replayed": "true"},
        )

    result = await container.documents.upload(
        session,
        data=data,
        filename=filename,
        title=title or filename.rsplit(".", 1)[0],
        department=department or None,
        tags=list(tags or []),
        business_type=business_type or None,
    )
    body = {
        "document_id": result.document.id,
        "status": result.document.status,
        "task_id": result.task_id,
        "checksum_sha256": checksum,
    }
    await container.idempotency.store(
        session, idempotency_key, "POST /api/v1/documents", fp, body
    )
    return body


@router.get("", summary="文档列表（按状态/部门/标签过滤 + 分页）")
async def list_documents(
    session: SessionDep,
    container: ContainerDep,
    principal: CuratorDep,
    paging: PageDep,
    status: str | None = None,
    department: str | None = None,
    tag: str | None = None,
):
    items, total = await container.documents.list(
        session,
        status=status,
        department=department,
        tag=tag,
        offset=paging.offset,
        limit=paging.size,
    )
    return {"items": [_doc_dict(d) for d in items], "page": paging.page, "size": paging.size, "total": total}


@router.get("/{document_id}", summary="文档详情")
async def get_document(
    document_id: str, session: SessionDep, container: ContainerDep, principal: CuratorDep
):
    return _doc_dict(await container.documents.get(session, document_id))


@router.patch("/{document_id}", summary="修改元数据（title/department/tags/business_type；status 不开放直改）")
async def patch_document(
    document_id: str,
    payload: dict,
    session: SessionDep,
    container: ContainerDep,
    principal: CuratorDep,
):
    allowed = {"title", "department", "tags", "business_type"}
    unknown = set(payload) - allowed
    if unknown:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            f"不可修改字段：{sorted(unknown)}（status 只能经系统动作变更）",
        )
    doc = await container.documents.patch_metadata(
        session,
        document_id,
        title=payload.get("title"),
        department=payload.get("department"),
        tags=payload.get("tags"),
        business_type=payload.get("business_type"),
    )
    return _doc_dict(doc)


@router.delete("/{document_id}", status_code=204, summary="删除文档（级联删 chunk 与向量，检索即刻不命中）")
async def delete_document(
    document_id: str, session: SessionDep, container: ContainerDep, principal: CuratorDep
):
    await container.documents.delete(session, document_id)
    return Response(status_code=204)


@router.post("/{document_id}/reprocess", status_code=202, summary="重新解析（NFR-R2）")
async def reprocess_document(
    document_id: str, session: SessionDep, container: ContainerDep, principal: CuratorDep
):
    return await container.documents.reprocess(session, document_id)
