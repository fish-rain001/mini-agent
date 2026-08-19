"""
ToolSearchTool —— 1:1 复刻 cc-haha-main src/tools/ToolSearchTool/ToolSearchTool.ts

在延迟加载（deferred）工具中搜索，支持 select:<name> 直接选择和关键词评分搜索。
"""

import re
from tools.base import Tool, ToolResult


def _escape_regex(s: str) -> str:
    """对应 escapeRegExp"""
    return re.escape(s)


def _parse_tool_name(name: str) -> dict:
    """
    对应 parseToolName() —— 解析工具名称为可搜索的部分。
    处理 MCP 工具 (mcp__server__action) 和普通工具 (CamelCase)。
    """
    if name.startswith("mcp__"):
        without_prefix = name[5:].lower()
        parts = [p for p in re.split(r'[_\s]+', without_prefix) if p]
        return {
            "parts": parts,
            "full": without_prefix.replace("__", " ").replace("_", " "),
            "is_mcp": True,
        }

    # 普通工具: CamelCase 拆分
    parts = re.sub(r'([a-z])([A-Z])', r'\1 \2', name)
    parts = parts.replace("_", " ").lower().split()
    return {
        "parts": [p for p in parts if p],
        "full": " ".join(parts),
        "is_mcp": False,
    }


def _compile_term_patterns(terms: list) -> dict:
    """对应 compileTermPatterns() —— 预编译词边界正则"""
    patterns = {}
    for term in terms:
        if term not in patterns:
            patterns[term] = re.compile(r'\b' + _escape_regex(term) + r'\b')
    return patterns


def _search_tools_with_keywords(
    query: str,
    deferred_tools: list,
    all_tools: list,
    max_results: int,
) -> list:
    """
    对应 searchToolsWithKeywords() —— 关键词搜索。
    支持 MCP 工具 (mcp__server__action) 和普通工具 (CamelCase)。
    """
    query_lower = query.lower().strip()

    # 快速路径: 精确匹配工具名
    for tool in deferred_tools:
        if tool.name.lower() == query_lower:
            return [tool.name]
    for tool in all_tools:
        if tool.name.lower() == query_lower:
            return [tool.name]

    # 快速路径: mcp__ 前缀匹配
    if query_lower.startswith("mcp__") and len(query_lower) > 5:
        prefix_matches = [
            t.name for t in deferred_tools
            if t.name.lower().startswith(query_lower)
        ][:max_results]
        if prefix_matches:
            return prefix_matches

    query_terms = [t for t in query_lower.split() if t]

    # 分区 required (+前缀) 和 optional
    required_terms = []
    optional_terms = []
    for term in query_terms:
        if term.startswith("+") and len(term) > 1:
            required_terms.append(term[1:])
        else:
            optional_terms.append(term)

    all_scoring_terms = required_terms + optional_terms if required_terms else query_terms
    term_patterns = _compile_term_patterns(all_scoring_terms)

    # 预过滤 required terms
    if required_terms:
        candidate_tools = []
        for tool in deferred_tools:
            parsed = _parse_tool_name(tool.name)
            search_hint = getattr(tool, 'search_hint', '') or ''
            matches_all = True
            for term in required_terms:
                pattern = term_patterns[term]
                if not (
                    term in parsed["parts"]
                    or any(term in p for p in parsed["parts"])
                    or pattern.search(search_hint.lower())
                ):
                    matches_all = False
                    break
            if matches_all:
                candidate_tools.append(tool)
    else:
        candidate_tools = list(deferred_tools)

    # 评分
    scored = []
    for tool in candidate_tools:
        parsed = _parse_tool_name(tool.name)
        search_hint = getattr(tool, 'search_hint', '') or ''

        score = 0
        for term in all_scoring_terms:
            pattern = term_patterns[term]

            # 精确部分匹配 (MCP: 12, 普通: 10)
            if term in parsed["parts"]:
                score += 12 if parsed["is_mcp"] else 10
            elif any(term in p for p in parsed["parts"]):
                score += 6 if parsed["is_mcp"] else 5

            # searchHint 匹配
            if search_hint and pattern.search(search_hint.lower()):
                score += 4

            # 全名回退
            if term in parsed["full"] and score == 0:
                score += 2

        if score > 0:
            scored.append({"name": tool.name, "score": score})

    scored.sort(key=lambda x: x["score"], reverse=True)
    return [s["name"] for s in scored[:max_results]]


class ToolSearchTool(Tool):
    """
    对应 ToolSearchTool —— 搜索延迟加载的工具。

    源: src/tools/ToolSearchTool/ToolSearchTool.ts
    """
    name = "ToolSearch"
    description = (
        "Search for deferred tools by keyword. Supports 'select:<tool_name>' for "
        "direct selection, comma-separated multi-select, and keyword search with "
        "scoring over tool names, search hints, and descriptions. "
        "Use for discovering MCP tools and other deferred-load tools."
    )
    search_hint = "search for deferred tools by name or keyword"

    def __init__(self, tool_registry=None):
        super().__init__()
        self._tool_registry = tool_registry

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "Query to find deferred tools. Use 'select:<tool_name>' "
                        "for direct selection, or keywords to search."
                    ),
                },
                "max_results": {
                    "type": "integer",
                    "description": "Maximum number of results to return (default: 5)",
                    "default": 5,
                },
            },
            "required": ["query"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return True

    def is_concurrency_safe(self, input_data: dict) -> bool:
        return True

    async def call(self, input_data: dict, context) -> ToolResult:
        """对应 ToolSearchTool.call()"""
        query = input_data["query"]
        max_results = input_data.get("max_results", 5)

        if self._tool_registry is None:
            return ToolResult(
                content="ToolSearch: no tool registry available",
                is_error=True,
            )

        all_tools = self._tool_registry.get_all()

        # deferred tools: 扩展点为条件启用的工具。当前简化实现中，
        # 搜索所有注册的工具（未来可以标记哪些是 deferred）
        deferred_tools = all_tools

        total_deferred = len(deferred_tools)

        # select:<name> 直接选择（支持逗号多选）
        select_match = re.match(r'^select:(.+)$', query, re.IGNORECASE)
        if select_match:
            requested = [s.strip() for s in select_match.group(1).split(",") if s.strip()]
            found = []
            missing = []
            all_names = [t.name for t in all_tools]
            deferred_names = [t.name for t in deferred_tools]

            for tool_name in requested:
                if tool_name in all_names:
                    if tool_name not in found:
                        found.append(tool_name)
                else:
                    missing.append(tool_name)

            if not found:
                return ToolResult(
                    content=f"No matching deferred tools found for: {', '.join(missing)}",
                )

            if missing:
                return ToolResult(
                    content=(
                        f"Selected: {', '.join(found)}\n"
                        f"Not found: {', '.join(missing)}\n"
                        f"Total deferred tools: {total_deferred}"
                    ),
                )

            return ToolResult(
                content=(
                    f"Selected: {', '.join(found)}\n"
                    f"Total deferred tools: {total_deferred}"
                ),
            )

        # 关键词搜索
        matches = _search_tools_with_keywords(query, deferred_tools, all_tools, max_results)

        if not matches:
            return ToolResult(
                content=f"No matching deferred tools found for \"{query}\". "
                        f"{total_deferred} deferred tools available.",
            )

        return ToolResult(
            content=(
                f"Found {len(matches)} match(es) for \"{query}\":\n"
                + "\n".join(f"  - {name}" for name in matches)
                + f"\n\nTotal deferred tools: {total_deferred}"
            ),
        )
