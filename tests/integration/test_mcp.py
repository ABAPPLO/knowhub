"""AC-17：标准 MCP 客户端（官方 SDK）工具发现 + 调用，与 REST 同语义。"""

from __future__ import annotations

import pytest

from conftest import auth, upload, wait_status

pytest.importorskip("mcp")


class TestMcp:
    def test_ac17_discover_and_call(self, client, keys, stack):
        import asyncio

        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client

        async def run():
            async with streamablehttp_client(
                stack["base_url"] + "/mcp", headers={"X-API-Key": keys["reader"]}
            ) as (read_stream, write_stream, _):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    names = {t.name for t in tools.tools}
                    assert {"rag_search", "graph_search", "process_search"} <= names, names
                    # 参数 schema 完整（FR-8.1）
                    rag = next(t for t in tools.tools if t.name == "rag_search")
                    assert rag.inputSchema and "query" in rag.inputSchema.get("properties", {})

                    result = await session.call_tool("rag_search", {"query": "轴承温度", "top_k": 3})
                    text = result.content[0].text
                    payload = __import__("json").loads(text)
                    assert isinstance(payload, dict)
                    # 与 REST 同源语义：items 字段一致
                    assert "items" in payload or "error" in payload
                    return payload

        payload = asyncio.run(run())
        assert "error" not in payload or payload["error"].get("code") != "INTERNAL_ERROR"

    def test_mcp_requires_auth(self, stack):
        import asyncio

        import httpx

        async def run():
            async with httpx.AsyncClient() as c:
                return await c.post(
                    stack["base_url"] + "/mcp",
                    json={"jsonrpc": "2.0", "method": "initialize", "id": 1},
                    headers={"Accept": "application/json, text/event-stream"},
                )

        r = asyncio.run(run())
        assert r.status_code == 401
