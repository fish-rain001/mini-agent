"""
TodoWriteTool —— 对应 Claude Code src/tools/TodoWriteTool/TodoWriteTool.ts。

让 LLM 创建和维护任务清单，帮助用户跟踪进度。

对应源码:
  - inputSchema: TodoListSchema (Zod)
  - checkPermissions: 永远 allow（不需要权限）
  - prompt(): 返回 PROMPT 常量（工具使用指导）
"""

from tools.base import Tool, ToolResult


class TodoWriteTool(Tool):
    name = "TodoWrite"
    description = (
        "Create and update a task list for the current session. "
        "Use to track progress on multi-step tasks."
    )
    search_hint = "task list checklist todo plan"

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "todos": {
                    "type": "array",
                    "description": "The updated todo list",
                    "items": {
                        "type": "object",
                        "properties": {
                            "content": {"type": "string", "description": "Task description"},
                            "status": {
                                "type": "string",
                                "enum": ["pending", "in_progress", "completed"],
                                "description": "Task status",
                            },
                            "activeForm": {
                                "type": "string",
                                "description": "Present-tense label shown while in progress",
                            },
                        },
                        "required": ["content", "status", "activeForm"],
                    },
                },
            },
            "required": ["todos"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return False

    async def call(self, input_data: dict, context) -> ToolResult:
        todos = input_data.get("todos", [])

        # 格式化输出
        lines = ["## Task List"]
        status_icons = {"pending": "  ", "in_progress": "→ ", "completed": "✓ "}
        for t in todos:
            icon = status_icons.get(t.get("status", "pending"), "  ")
            lines.append(f"- {icon}{t.get('activeForm', t.get('content', ''))}")

        return ToolResult(
            content="\n".join(lines),
            context_modifier=lambda ctx: ctx.extra.update({"_todos": todos}),
        )

    def prompt(self) -> str:
        return (
            f"- {self.name}: Create and update a task list for your current session. "
            "Keep one item in_progress at a time. Mark completed when done. "
            "Send the full list each call — it replaces the previous one."
        )

    async def check_permissions(self, input_data: dict, context) -> dict:
        return {"behavior": "allow", "updatedInput": input_data}
