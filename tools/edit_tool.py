"""文件编辑工具 —— 精确字符串替换"""

import os
from typing import Optional

from .base import Tool, ToolResult


class EditTool(Tool):
    name = "Edit"
    description = "Perform exact string replacement in a file. old_string must match exactly once."
    search_hint = "file editing modification patch"

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "file_path": {
                    "type": "string",
                    "description": "The absolute path to the file to modify",
                },
                "old_string": {
                    "type": "string",
                    "description": "The exact text to replace (must be unique in file)",
                },
                "new_string": {
                    "type": "string",
                    "description": "The replacement text",
                },
                "replace_all": {
                    "type": "boolean",
                    "description": "Replace all occurrences (default: False)",
                    "default": False,
                },
            },
            "required": ["file_path", "old_string", "new_string"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return False

    async def call(self, input_data: dict, context) -> ToolResult:
        file_path = input_data["file_path"]
        old_string = input_data["old_string"]
        new_string = input_data["new_string"]
        replace_all = input_data.get("replace_all", False)

        if not os.path.isabs(file_path):
            file_path = os.path.join(context.working_dir, file_path)

        try:
            with open(file_path, "r", encoding="utf-8") as f:
                original = f.read()

            if old_string == new_string:
                return ToolResult(
                    content="Error: old_string and new_string are identical",
                    is_error=True,
                )

            count = original.count(old_string)
            if count == 0:
                return ToolResult(
                    content=f"Error: old_string not found in {file_path}",
                    is_error=True,
                )
            if not replace_all and count > 1:
                return ToolResult(
                    content=f"Error: old_string found {count} times. Use replace_all=True or make it more specific.",
                    is_error=True,
                )

            result = original.replace(old_string, new_string)

            with open(file_path, "w", encoding="utf-8") as f:
                f.write(result)

            replaced = count if replace_all else 1
            return ToolResult(
                content=f"Edited {file_path}: {replaced} replacement(s)"
            )
        except Exception as e:
            return ToolResult(
                content=f"Error editing file: {str(e)}",
                is_error=True,
            )

    def get_activity_description(self, input_data: dict) -> Optional[str]:
        path = input_data.get("file_path", "")
        return f"Editing {os.path.basename(path)}" if path else None
