"""文件读取工具"""

import os
from typing import Optional

from .base import Tool, ToolResult


class ReadTool(Tool):
    name = "Read"
    description = "Read a file from the local filesystem. Returns content with line numbers."
    search_hint = "file reading content view"

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "file_path": {
                    "type": "string",
                    "description": "The absolute path to the file to read",
                },
                "offset": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Starting line number (0-based)",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Maximum number of lines to read (default 2000)",
                },
            },
            "required": ["file_path"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return True

    def is_concurrency_safe(self, input_data: dict) -> bool:
        return True  # 读取操作，并发安全

    async def call(self, input_data: dict, context) -> ToolResult:
        file_path = input_data["file_path"]
        offset = input_data.get("offset", 0)
        limit = input_data.get("limit", 2000)

        if not os.path.isabs(file_path):
            file_path = os.path.join(context.working_dir, file_path)

        try:
            if not os.path.exists(file_path):
                return ToolResult(
                    content=f"Error: File not found: {file_path}",
                    is_error=True,
                )
            if os.path.isdir(file_path):
                return ToolResult(
                    content=f"Error: Path is a directory: {file_path}",
                    is_error=True,
                )

            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()

            if offset > 0:
                lines = lines[offset:]
            if limit and limit < len(lines):
                lines = lines[:limit]

            # 加行号（1-based）
            numbered = [f"{offset + i + 1:6}\t{line}" for i, line in enumerate(lines)]

            return ToolResult(content="".join(numbered))

        except UnicodeDecodeError:
            # 二进制文件
            file_size = os.path.getsize(file_path)
            return ToolResult(
                content=f"[Binary file: {file_path} ({file_size} bytes)]"
            )
        except Exception as e:
            return ToolResult(
                content=f"Error reading file: {str(e)}",
                is_error=True,
            )

    def get_activity_description(self, input_data: dict) -> Optional[str]:
        path = input_data.get("file_path", "")
        return f"Reading {os.path.basename(path)}" if path else None
