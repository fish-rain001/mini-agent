"""
MCP 资源工具 —— 1:1 复刻 cc-haha-main

对应源文件:
  - src/tools/ListMcpResourcesTool/ListMcpResourcesTool.ts
  - src/tools/ReadMcpResourceTool/ReadMcpResourceTool.ts
"""

import json
import os
import tempfile
from tools.base import Tool, ToolResult


# ================================================================
# ListMcpResourcesTool —— 对应 ListMcpResourcesTool.ts
# ================================================================

class ListMcpResourcesTool(Tool):
    """
    列出 MCP 资源。

    源: src/tools/ListMcpResourcesTool/ListMcpResourcesTool.ts
    """
    name = "mcp__ListMcpResources"
    description = (
        "List resources from connected MCP servers. "
        "Resources may include files, database tables, API endpoints, etc. "
        "Each resource includes a URI, name, MIME type, and originating server."
    )
    search_hint = "list resources from connected MCP servers"

    def __init__(self, mcp_manager=None):
        super().__init__()
        self._mcp_manager = mcp_manager

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "server": {
                    "type": "string",
                    "description": "Optional server name to filter resources by",
                },
            },
        }

    def is_read_only(self, input_data: dict) -> bool:
        return True

    def is_concurrency_safe(self, input_data: dict) -> bool:
        return True

    async def call(self, input_data: dict, context) -> ToolResult:
        """对应 ListMcpResourcesTool.call()"""
        if self._mcp_manager is None:
            return ToolResult(
                content="No MCP client manager available.",
                is_error=True,
            )

        target_server = input_data.get("server")

        clients_to_process = []
        if target_server:
            client = self._mcp_manager.get_client(target_server)
            if client is None:
                available = list(self._mcp_manager._clients.keys())
                return ToolResult(
                    content=(
                        f"Server '{target_server}' not found. "
                        f"Available servers: {', '.join(available)}"
                    ),
                    is_error=True,
                )
            clients_to_process = [(target_server, client)]
        else:
            clients_to_process = list(self._mcp_manager._clients.items())

        all_resources = []
        for name, client in clients_to_process:
            if not client.connected:
                await client.connect()
            if client.connected:
                for r in client.get_resources():
                    resource = dict(r)
                    resource["server"] = name
                    all_resources.append(resource)

        if not all_resources:
            return ToolResult(
                content="No resources found. MCP servers may still provide tools "
                        "even if they have no resources.",
            )

        return ToolResult(
            content=json.dumps(all_resources, indent=2, ensure_ascii=False),
        )


# ================================================================
# ReadMcpResourceTool —— 对应 ReadMcpResourceTool.ts
# ================================================================

class ReadMcpResourceTool(Tool):
    """
    读取 MCP 资源。

    源: src/tools/ReadMcpResourceTool/ReadMcpResourceTool.ts
    """
    name = "mcp__ReadMcpResource"
    description = (
        "Read a specific resource from an MCP server by server name and URI. "
        "Returns text content or saves binary blobs to disk."
    )
    search_hint = "read a specific MCP resource by URI"

    def __init__(self, mcp_manager=None):
        super().__init__()
        self._mcp_manager = mcp_manager

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "server": {
                    "type": "string",
                    "description": "The MCP server name",
                },
                "uri": {
                    "type": "string",
                    "description": "The resource URI to read",
                },
            },
            "required": ["server", "uri"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return True

    def is_concurrency_safe(self, input_data: dict) -> bool:
        return True

    async def call(self, input_data: dict, context) -> ToolResult:
        """对应 ReadMcpResourceTool.call()"""
        if self._mcp_manager is None:
            return ToolResult(
                content="No MCP client manager available.",
                is_error=True,
            )

        server_name = input_data["server"]
        uri = input_data["uri"]

        client = self._mcp_manager.get_client(server_name)
        if client is None:
            available = list(self._mcp_manager._clients.keys())
            return ToolResult(
                content=(
                    f"Server '{server_name}' not found. "
                    f"Available servers: {', '.join(available)}"
                ),
                is_error=True,
            )

        if not client.connected:
            await client.connect()
            if not client.connected:
                return ToolResult(
                    content=f"Server '{server_name}' is not connected.",
                    is_error=True,
                )

        try:
            result = await client.read_resource(uri)

            if result is None:
                return ToolResult(
                    content=f"Resource not found: {uri}",
                    is_error=True,
                )

            # 处理 contents 数组
            contents = result.get("contents", [result]) if isinstance(result, dict) else [result]

            formatted = []
            for c in contents:
                if isinstance(c, str):
                    formatted.append(c)
                elif isinstance(c, dict):
                    if "text" in c:
                        formatted.append(c["text"])
                    elif "blob" in c:
                        import base64
                        # 二进制 blob → 保存到磁盘
                        blob_data = base64.b64decode(c["blob"])
                        mime_type = c.get("mimeType", "application/octet-stream")
                        ext = _mime_to_ext(mime_type)

                        # 跟随 working_dir 的项目临时目录（而非全局系统 temp）
                        persist_dir = os.path.join(context.working_dir, ".claude", "tmp", "mcp")
                        os.makedirs(persist_dir, exist_ok=True)
                        persist_path = os.path.join(
                            persist_dir,
                            f"mcp-resource-{os.urandom(4).hex()}{ext}",
                        )
                        with open(persist_path, "wb") as f:
                            f.write(blob_data)

                        formatted.append(
                            f"[Binary content saved to {persist_path}] "
                            f"({len(blob_data)} bytes, {mime_type})"
                        )
                    else:
                        formatted.append(json.dumps(c, ensure_ascii=False))

            return ToolResult(
                content=f"Resource: {uri}\nServer: {server_name}\n\n" + "\n---\n".join(formatted),
            )

        except Exception as e:
            return ToolResult(
                content=f"Error reading MCP resource: {e}",
                is_error=True,
            )


def _mime_to_ext(mime_type: str) -> str:
    """MIME 类型转文件扩展名"""
    mapping = {
        "image/png": ".png",
        "image/jpeg": ".jpg",
        "image/gif": ".gif",
        "image/svg+xml": ".svg",
        "application/pdf": ".pdf",
        "application/json": ".json",
        "text/html": ".html",
        "text/css": ".css",
        "text/javascript": ".js",
        "application/xml": ".xml",
        "text/plain": ".txt",
    }
    return mapping.get(mime_type, ".bin")
