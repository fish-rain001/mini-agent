"""
MCP HTTP 网关客户端 —— 遵循 CLAUDE.md 的 MCP HTTP 网关模式。

使用 JSON-RPC 2.0 格式与 MCP HTTP 网关通信。
纯 HTTP 网关模式，不引入 stdio 本地 MCP 服务器代码。
"""

import json
import urllib.request
from typing import Any, Dict, List, Optional


class McpClient:
    """
    MCP HTTP 网关客户端。

    对应 cc-haha-main src/services/mcp/client.ts 的功能子集。
    通过 HTTP POST 发送 JSON-RPC 2.0 请求到 MCP 网关。
    """

    def __init__(self, url: str, headers: Optional[Dict[str, str]] = None):
        """
        Args:
            url: MCP 网关的完整 URL（如 http://127.0.0.1:8765）
            headers: 额外的 HTTP 头
        """
        self.url = url
        self.headers = {"Content-Type": "application/json", **(headers or {})}
        self._request_id = 0
        self._tools: List[Dict] = []
        self._resources: List[Dict] = []
        self._connected = False

    @property
    def connected(self) -> bool:
        return self._connected

    def _next_id(self) -> int:
        self._request_id += 1
        return self._request_id

    def _post(self, method: str, params: dict = None) -> dict:
        """发送 JSON-RPC 2.0 请求"""
        payload = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params or {},
            "id": self._next_id(),
        }
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.url,
            data=data,
            headers=self.headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception:
            return {"error": "Connection failed"}

    async def connect(self) -> bool:
        """
        连接到 MCP 网关并初始化。

        对应 cc-haha 的 MCP 初始化流程:
          1. initialize
          2. tools/list
          3. resources/list
        """
        import asyncio

        loop = asyncio.get_event_loop()

        # 1. initialize
        init_result = await loop.run_in_executor(
            None, lambda: self._post("initialize", {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "mini-agent", "version": "1.0.0"},
            })
        )
        if "error" in init_result:
            return False

        # 2. list_tools
        tools_result = await loop.run_in_executor(
            None, lambda: self._post("tools/list")
        )
        if "result" in tools_result:
            result = tools_result["result"]
            self._tools = result.get("tools", result if isinstance(result, list) else [])

        # 3. list_resources
        resources_result = await loop.run_in_executor(
            None, lambda: self._post("resources/list")
        )
        if "result" in resources_result:
            result = resources_result["result"]
            self._resources = result.get("resources", result if isinstance(result, list) else [])

        self._connected = True
        return True

    def get_tools(self) -> List[Dict]:
        """获取 MCP 服务器提供的工具列表"""
        return self._tools

    def get_resources(self) -> List[Dict]:
        """获取 MCP 服务器提供的资源列表"""
        return self._resources

    async def call_tool(self, tool_name: str, arguments: dict) -> str:
        """
        调用 MCP 工具。

        对应 JSON-RPC: {"method": "<tool_name>", "params": <arguments>}
        """
        import asyncio

        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None, lambda: self._post(tool_name, arguments)
        )

        if "error" in result:
            return f"MCP Error: {result['error']}"

        r = result.get("result", result)
        if isinstance(r, str):
            return r
        return json.dumps(r, indent=2, ensure_ascii=False)

    async def read_resource(self, uri: str) -> Optional[dict]:
        """
        读取 MCP 资源。

        对应 JSON-RPC: {"method": "resources/read", "params": {"uri": "..."}}
        """
        import asyncio

        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None, lambda: self._post("resources/read", {"uri": uri})
        )

        if "error" in result:
            return None

        return result.get("result", result)


class McpClientManager:
    """
    MCP 客户端管理器 —— 管理多个 MCP 网关连接。

    对应 cc-haha-main 的 mcpClients 数组。
    """

    def __init__(self):
        self._clients: Dict[str, McpClient] = {}

    def add_server(self, name: str, url: str, headers: Optional[Dict[str, str]] = None) -> McpClient:
        """注册 MCP 服务器"""
        client = McpClient(url, headers)
        self._clients[name] = client
        return client

    def get_client(self, name: str) -> Optional[McpClient]:
        """按名称获取 MCP 客户端"""
        return self._clients.get(name)

    def get_all_clients(self) -> List[McpClient]:
        """获取所有客户端"""
        return list(self._clients.values())

    def get_all_tools(self) -> List[Dict]:
        """获取所有 MCP 服务器的工具列表（附加 server 字段）"""
        all_tools = []
        for name, client in self._clients.items():
            for tool in client.get_tools():
                tool_with_server = dict(tool)
                tool_with_server["server"] = name
                all_tools.append(tool_with_server)
        return all_tools

    async def connect_all(self) -> Dict[str, bool]:
        """连接所有 MCP 服务器"""
        results = {}
        for name, client in self._clients.items():
            results[name] = await client.connect()
        return results

    def load_from_plugin(self, project_dir: str) -> bool:
        """
        从 .claude-plugin/plugin.json 加载 MCP 网关配置。

        文件格式:
          {
            "mcpServers": {
              "gateway": {"url": "http://127.0.0.1:8765", "headers": {}}
            }
          }

        如果文件不存在或解析失败，静默返回 False。
        """
        import os
        plugin_path = os.path.join(project_dir, ".claude-plugin", "plugin.json")
        if not os.path.isfile(plugin_path):
            return False
        try:
            with open(plugin_path, "r", encoding="utf-8") as f:
                config = json.load(f)
            servers = config.get("mcpServers", {})
            for name, cfg in servers.items():
                if cfg.get("url"):
                    self.add_server(name, cfg["url"], cfg.get("headers"))
            return len(servers) > 0
        except Exception:
            return False
