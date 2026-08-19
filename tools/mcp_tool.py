"""
MCPTool —— 对应 cc-haha-main src/tools/MCPTool/MCPTool.ts

MCP 通用工具调用代理。通过 MCP HTTP 网关调用远程 MCP 工具。
name/description/input_schema 由 MCP 服务器动态提供。
"""

import json
from tools.base import Tool, ToolResult


class MCPTool(Tool):
    """
    对应 MCPTool — MCP 工具调用代理。

    源: src/tools/MCPTool/MCPTool.ts
    实际 name/description/call 在 mcpClient 层覆盖。
    """
    name = "mcp"
    description = (
        "Call a tool on a connected MCP (Model Context Protocol) server. "
        "The tool name and arguments are passed through to the MCP server."
    )

    def __init__(self, mcp_manager=None):
        super().__init__()
        self._mcp_manager = mcp_manager

    def input_schema(self) -> dict:
        # 开放 schema —— MCP 工具定义各自的 input schema
        return {
            "type": "object",
            "additionalProperties": True,
        }

    def is_read_only(self, input_data: dict) -> bool:
        return False

    def is_concurrency_safe(self, input_data: dict) -> bool:
        return True

    async def call(self, input_data: dict, context) -> ToolResult:
        """
        调用 MCP 工具。

        input_data 中的特殊字段:
          - mcp_server: MCP 服务器名称
          - mcp_tool: MCP 工具名称
          - 其余字段: 传递给 MCP 工具的参数
        """
        server_name = input_data.pop("mcp_server", None)
        tool_name = input_data.pop("mcp_tool", None)

        if not server_name or not tool_name:
            return ToolResult(
                content="MCPTool requires 'mcp_server' and 'mcp_tool' parameters.",
                is_error=True,
            )

        if self._mcp_manager is None:
            return ToolResult(
                content="No MCP client manager available. Configure MCP servers in settings.",
                is_error=True,
            )

        client = self._mcp_manager.get_client(server_name)
        if client is None:
            available = list(self._mcp_manager._clients.keys())
            return ToolResult(
                content=(
                    f"MCP server '{server_name}' not found. "
                    f"Available servers: {', '.join(available) if available else 'none'}"
                ),
                is_error=True,
            )

        if not client.connected:
            await client.connect()
            if not client.connected:
                return ToolResult(
                    content=f"MCP server '{server_name}' is not connected.",
                    is_error=True,
                )

        try:
            result = await client.call_tool(tool_name, input_data)
            return ToolResult(content=result)
        except Exception as e:
            return ToolResult(
                content=f"MCP tool call failed: {e}",
                is_error=True,
            )
