"""文件写入工具"""

import os
from typing import Optional

from .base import Tool, ToolResult


class WriteTool(Tool):
    name = "Write"
    description = "Write content to a file. Overwrites existing files."
    search_hint = "file writing creation"

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "file_path": {
                    "type": "string",
                    "description": "The absolute path to write the file to",
                },
                "content": {
                    "type": "string",
                    "description": "The content to write to the file",
                },
            },
            "required": ["file_path", "content"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return False

    async def call(self, input_data: dict, context) -> ToolResult:
        file_path = input_data["file_path"]
        content = input_data["content"]

        if not os.path.isabs(file_path):
            file_path = os.path.join(context.working_dir, file_path)

        try:
            # 确保目录存在
            os.makedirs(os.path.dirname(file_path) or ".", exist_ok=True)

            existed = os.path.exists(file_path)

            with open(file_path, "w", encoding="utf-8") as f:
                f.write(content)

            status = "Updated" if existed else "Created"
            lines = content.count("\n") + 1
            size = len(content.encode("utf-8"))

            return ToolResult(
                content=f"{status} {file_path} ({lines} lines, {size} bytes)"
            )
        except Exception as e:
            return ToolResult(
                content=f"Error writing file: {str(e)}",
                is_error=True,
            )

    def get_activity_description(self, input_data: dict) -> Optional[str]:
        path = input_data.get("file_path", "")
        return f"Writing {os.path.basename(path)}" if path else None
