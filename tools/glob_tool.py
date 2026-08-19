"""Glob 文件模式匹配工具"""

import os
import glob as py_glob
from typing import Optional

from .base import Tool, ToolResult


class GlobTool(Tool):
    name = "Glob"
    description = "Fast file pattern matching. Supports glob patterns like '**/*.py' or 'src/**/*.ts'."
    search_hint = "file search pattern matching"

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "The glob pattern to match files against",
                },
                "path": {
                    "type": "string",
                    "description": "The directory to search in (defaults to working dir)",
                },
            },
            "required": ["pattern"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return True

    def is_concurrency_safe(self, input_data: dict) -> bool:
        return True  # 只读搜索，并发安全

    async def call(self, input_data: dict, context) -> ToolResult:
        pattern = input_data["pattern"]
        search_path = input_data.get("path", context.working_dir)

        if not os.path.isabs(search_path):
            search_path = os.path.join(context.working_dir, search_path)

        try:
            full_pattern = os.path.join(search_path, pattern)
            # 用 recursive=True 支持 **
            matches = sorted(py_glob.glob(full_pattern, recursive=True))

            # 过滤掉隐藏文件和目录
            matches = [m for m in matches if not os.path.basename(m).startswith(".")]

            if not matches:
                return ToolResult(content="No files matched.")

            # 限制返回数量
            max_results = 200
            truncated = len(matches) > max_results
            matches = matches[:max_results]

            lines = [f"Found {len(matches)} files:"] + matches
            if truncated:
                lines.append(f"... (truncated from {len(matches) + (200 if truncated else 0)} total)")

            return ToolResult(content="\n".join(lines))

        except Exception as e:
            return ToolResult(
                content=f"Glob error: {str(e)}",
                is_error=True,
            )

    def get_activity_description(self, input_data: dict) -> Optional[str]:
        pattern = input_data.get("pattern", "")
        return f"Searching for {pattern}" if pattern else None
