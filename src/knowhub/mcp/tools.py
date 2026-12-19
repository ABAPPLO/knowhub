"""MCP 工具定义（FR-8.1）：rag_search / graph_search / process_search。

直接调用 `services/`（与 REST 同层同语义，AC-17）；工具描述与参数 schema 由 pydantic
类型注解生成，可被标准 MCP 客户端发现。
"""

from __future__ import annotations

from ..adapters.vector.base import SearchFilters
from ..app.deps import Container


def register_tools(mcp, container: Container) -> None:
    from ..core.errors import AppError

    @mcp.tool(
        title="rag_search",
        description="RAG 语义检索：返回 top-K 相关文档切块（chunk），每条含文本、相似度得分、"
        "document_id、出处位置（char_start/char_end、page、section_path）与文档元数据。",
    )
    async def rag_search(
        query: str,
        top_k: int = 5,
        department: str | None = None,
        tags: list[str] | None = None,
        business_type: str | None = None,
        document_ids: list[str] | None = None,
    ) -> dict:
        async with container.session_factory() as session:
            try:
                result = await container.search.rag_search(
                    session,
                    query=query,
                    top_k=max(1, min(top_k, 50)),
                    filters=SearchFilters(
                        department=department,
                        tags=list(tags or []),
                        business_type=business_type,
                        document_ids=list(document_ids or []),
                    ),
                )
                await session.commit()
                return result
            except AppError as exc:
                await session.rollback()
                return {"error": {"code": exc.code, "message": exc.message}}
            except Exception as exc:
                await session.rollback()
                return {"error": {"code": "INTERNAL_ERROR", "message": str(exc)}}

    @mcp.tool(
        title="graph_search",
        description="图谱检索：按 query 检索实体（名称/别名模糊 + 语义），或按 entity_id 查 "
        "k 跳邻居（depth ≤ 3，可按关系类型过滤）；节点带 type、边带 relation_type。",
    )
    async def graph_search(
        query: str | None = None,
        entity_id: str | None = None,
        depth: int = 1,
        relation_types: list[str] | None = None,
        limit: int = 50,
    ) -> dict:
        async with container.session_factory() as session:
            try:
                if entity_id:
                    result = await container.graph.neighbors(
                        session,
                        entity_id,
                        depth=max(1, min(depth, 3)),
                        relation_types=relation_types,
                        limit=max(1, min(limit, 500)),
                    )
                elif query:
                    result = await container.graph.search_entities(
                        session, query, top_k=max(1, min(limit, 100))
                    )
                else:
                    return {"error": {"code": "VALIDATION_ERROR", "message": "query 与 entity_id 至少提供一个"}}
                await session.commit()
                return result
            except AppError as exc:
                await session.rollback()
                return {"error": {"code": exc.code, "message": exc.message}}
            except Exception as exc:
                await session.rollback()
                return {"error": {"code": "INTERNAL_ERROR", "message": str(exc)}}

    @mcp.tool(
        title="process_search",
        description="流程知识检索：按名称/编码/步骤关键字匹配，返回流程（code/version/latest）"
        "与命中步骤定位 matched_steps[{seq,name}]；默认返回各编码最新版本。",
    )
    async def process_search(query: str, top_k: int = 5, code: str | None = None) -> dict:
        async with container.session_factory() as session:
            try:
                items = await container.processes.search(
                    session,
                    query=query,
                    code=code,
                    version=None,
                    top_k=max(1, min(top_k, 50)),
                )
                await session.commit()
                return {"items": items}
            except AppError as exc:
                await session.rollback()
                return {"error": {"code": exc.code, "message": exc.message}}
            except Exception as exc:
                await session.rollback()
                return {"error": {"code": "INTERNAL_ERROR", "message": str(exc)}}
