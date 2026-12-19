"""MCP server（FR-8）：官方 SDK FastMCP，Streamable HTTP 挂载 /mcp（D-MCP 传输）。

- 与 REST 同进程、同鉴权（X-API-Key 中间件，见 app/main.py）、同业务层（FR-8.2）；
- stateless HTTP：每请求独立，无需客户端维护会话（部署文档写明）。
"""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP

from ..app.deps import Container
from .tools import register_tools


def build_mcp_server(container: Container) -> FastMCP:
    mcp = FastMCP("knowhub", stateless_http=True)
    register_tools(mcp, container)
    return mcp
