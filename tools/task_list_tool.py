"""
TaskListTool —— 对应 cc-haha-main src/tools/TaskListTool/。

LLM 用此工具扫描 .tasks/ 目录，发现可用任务。
"""

from tools.base import Tool, ToolResult
from tasks.task_list import TaskList


class TaskListTool(Tool):
    """
    列出任务目录中的任务。

    用法:
      - TaskList()             → 列出所有任务
      - TaskList(filter="available") → 只列出可抢占的任务
      - TaskList(filter="mine") → 只列出当前 agent 占用的任务
    """

    name = "TaskList"
    description = (
        "List tasks from the .tasks/ directory. "
        "Use to discover available work, check task status, or review your claimed tasks. "
        "Available tasks are those with status 'pending', no owner, and all dependencies completed."
    )

    def __init__(self, project_dir: str = None):
        super().__init__()
        self._project_dir = project_dir or "."

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "filter": {
                    "type": "string",
                    "enum": ["all", "available", "mine"],
                    "description": (
                        "Filter tasks: 'all' = all tasks, "
                        "'available' = pending + no owner + dependencies met, "
                        "'mine' = tasks you have claimed."
                    ),
                },
            },
        }

    def is_read_only(self, input_data: dict) -> bool:
        return True

    async def call(self, input_data: dict, context) -> ToolResult:
        # 优先跟随 context.working_dir —— 进 worktree 后任务队列要跟着进隔离区，
        # 构造时固定的 _project_dir 只作为兜底（context 没传 working_dir 时）
        tl = TaskList(getattr(context, "working_dir", None) or self._project_dir)
        filter_type = input_data.get("filter", "available")

        if filter_type == "mine":
            agent_name = context.extra.get("agent_name", "main")
            tasks = tl.list_by_owner(agent_name)
        elif filter_type == "available":
            tasks = tl.list_available()
        else:
            tasks = tl.list_all()

        if not tasks:
            return ToolResult(content="No tasks found.")

        lines = [f"{len(tasks)} task(s):\n"]
        for t in tasks:
            owner_str = f" (owner: {t.owner})" if t.owner else ""
            blocked_str = f" [blocked by: {', '.join(t.blocked_by)}]" if t.blocked_by else ""
            lines.append(
                f"  [{t.status}] {t.id}: {t.subject or t.description[:80]}"
                f"{owner_str}{blocked_str}"
            )
        return ToolResult(content="\n".join(lines))
