"""
NotebookEditTool —— 对应 Claude Code src/tools/NotebookEditTool/NotebookEditTool.ts。

编辑 Jupyter notebook (.ipynb) 文件。
"""

import json
import os
from tools.base import Tool, ToolResult


class NotebookEditTool(Tool):
    name = "NotebookEdit"
    description = (
        "Edit a single cell in a Jupyter notebook (.ipynb file). "
        "Supports replace, insert, and delete operations on cells."
    )
    search_hint = "jupyter notebook ipynb cell edit"

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "notebook_path": {
                    "type": "string",
                    "description": "Absolute path to the .ipynb file",
                },
                "cell_id": {
                    "type": "string",
                    "description": "The id of the cell to edit (not needed for insert at beginning)",
                },
                "new_source": {
                    "type": "string",
                    "description": "The new source content for the cell",
                },
                "cell_type": {
                    "type": "string",
                    "enum": ["code", "markdown"],
                    "description": "Cell type (required for insert)",
                },
                "edit_mode": {
                    "type": "string",
                    "enum": ["replace", "insert", "delete"],
                    "description": "Edit operation type. Default: replace",
                },
            },
            "required": ["notebook_path", "new_source"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return False

    async def call(self, input_data: dict, context) -> ToolResult:
        file_path = input_data["notebook_path"]
        cell_id = input_data.get("cell_id")
        new_source = input_data["new_source"]
        cell_type = input_data.get("cell_type", "code")
        edit_mode = input_data.get("edit_mode", "replace")

        if not os.path.isabs(file_path):
            file_path = os.path.join(context.working_dir, file_path)

        try:
            with open(file_path, "r", encoding="utf-8") as f:
                nb = json.load(f)

            cells = nb.get("cells", [])

            if edit_mode == "replace":
                for cell in cells:
                    if cell.get("id") == cell_id:
                        cell["source"] = new_source.split("\n")
                        break
                else:
                    return ToolResult(
                        content=f"Cell with id '{cell_id}' not found",
                        is_error=True,
                    )

            elif edit_mode == "insert":
                new_cell = {
                    "cell_type": cell_type,
                    "source": new_source.split("\n"),
                    "metadata": {},
                    "id": cell_id or "",
                }
                if cell_id:
                    # 在指定 cell 之后插入
                    for i, cell in enumerate(cells):
                        if cell.get("id") == cell_id:
                            cells.insert(i + 1, new_cell)
                            break
                else:
                    # 插入到开头
                    cells.insert(0, new_cell)

            elif edit_mode == "delete":
                nb["cells"] = [c for c in cells if c.get("id") != cell_id]

            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(nb, f, indent=1, ensure_ascii=False)

            return ToolResult(content=f"Notebook edited: {file_path} ({edit_mode})")

        except Exception as e:
            return ToolResult(content=f"Notebook error: {str(e)}", is_error=True)

    def get_activity_description(self, input_data: dict) -> str:
        path = input_data.get("notebook_path", "")
        return f"Editing notebook {os.path.basename(path)}" if path else None
