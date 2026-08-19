"""
WebFetchTool + WebSearchTool —— 对应 Claude Code:
  src/tools/WebFetchTool/WebFetchTool.ts
  src/tools/WebSearchTool/WebSearchTool.ts
"""

import urllib.request
import urllib.error
import json
from tools.base import Tool, ToolResult


class WebFetchTool(Tool):
    """抓取网页内容 —— 对应 WebFetchTool"""
    name = "WebFetch"
    description = (
        "Fetch a URL, convert the page to text, and return the content. "
        "Use for reading documentation, API references, or any web resource."
    )
    search_hint = "fetch web page url content"

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "The URL to fetch content from",
                },
                "prompt": {
                    "type": "string",
                    "description": "The prompt to run on the fetched content",
                },
            },
            "required": ["url"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return True

    async def call(self, input_data: dict, context) -> ToolResult:
        url = input_data["url"]
        # 确保 https
        if url.startswith("http://"):
            url = url.replace("http://", "https://", 1)

        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mini-Agent/1.0"},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                # 读原始内容
                raw = resp.read().decode("utf-8", errors="replace")
                # 简易 HTML 剥离
                text = self._strip_html(raw)
                # 截断
                if len(text) > 8000:
                    text = text[:8000] + "\n... (truncated)"

            return ToolResult(content=text)
        except urllib.error.URLError as e:
            return ToolResult(content=f"Fetch error: {e.reason}", is_error=True)
        except Exception as e:
            return ToolResult(content=f"Fetch error: {str(e)}", is_error=True)

    @staticmethod
    def _strip_html(html: str) -> str:
        import re
        # 移除 script/style
        html = re.sub(r'<script[^>]*>.*?</script>', '', html, flags=re.DOTALL | re.IGNORECASE)
        html = re.sub(r'<style[^>]*>.*?</style>', '', html, flags=re.DOTALL | re.IGNORECASE)
        # 移除 HTML 标签
        html = re.sub(r'<[^>]+>', ' ', html)
        # 清理空白
        html = re.sub(r'\s+', ' ', html)
        return html.strip()


class WebSearchTool(Tool):
    """搜索引擎查询 —— 对应 WebSearchTool"""
    name = "WebSearch"
    description = (
        "Search the web for information. Returns result blocks with titles and URLs."
    )
    search_hint = "search web internet query"

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The search query to use",
                },
            },
            "required": ["query"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return True

    async def call(self, input_data: dict, context) -> ToolResult:
        query = input_data["query"]
        # 使用 DuckDuckGo 的简易搜索（无需 API key）
        encoded = urllib.parse.quote(query)
        url = f"https://html.duckduckgo.com/html/?q={encoded}"

        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mini-Agent/1.0"},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read().decode("utf-8", errors="replace")

            # 简易解析搜索结果
            import re
            results = []
            # 匹配 DuckDuckGo HTML 结果
            snippets = re.findall(r'<a[^>]*class="result__a"[^>]*>(.*?)</a>', raw, re.DOTALL)
            urls = re.findall(r'<a[^>]*class="result__url"[^>]*>(.*?)</a>', raw, re.DOTALL)
            descs = re.findall(r'<a[^>]*class="result__snippet"[^>]*>(.*?)</a>', raw, re.DOTALL)

            for i, (title, url_text, desc) in enumerate(
                zip(snippets, urls, descs), 1
            ):
                title = self._clean(title)
                desc = self._clean(desc)
                results.append(f"{i}. {title}\n   {desc}\n   {url_text.strip()}")

            if not results:
                return ToolResult(content=f"No results found for: {query}")

            return ToolResult(
                content=f"Search results for: {query}\n\n" + "\n\n".join(results[:10])
            )
        except Exception as e:
            return ToolResult(content=f"Search error: {str(e)}", is_error=True)

    @staticmethod
    def _clean(text: str) -> str:
        import re
        return re.sub(r'<[^>]+>', '', text).strip()
