"""
TaskUpdateTool —— 对应 cc-haha-main src/tools/TaskUpdateTool/。

LLM 用此工具占用（claim）、更新、完成或释放任务。
"""

from tools.base import Tool, ToolResult
from tasks.task_list import TaskList


class TaskUpdateTool(Tool):
    """
    更新任务状态。

    用法:
      - TaskUpdate(task_id="a_abc123", action="claim")    → 抢占任务
      - TaskUpdate(task_id="a_abc123", action="complete") → 标记完成
      - TaskUpdate(task_id="a_abc123", action="release")  → 释放任务
    """

    name = "TaskUpdate"
    description = (
        "Claim, complete, or release a task from the .tasks/ directory. "
        "Use 'claim' to take ownership of an available task. "
        "Use 'complete' when finished. "
        "Use 'release' to give up a claimed task."
    )

    def __init__(self, project_dir: str = None):
        super().__init__()
        self._project_dir = project_dir or "."

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "task_id": {
                    "type": "string",
                    "description": "The task ID to update (e.g. a_abc12345)"
                },
                "action": {
                    "type": "string",
                    "enum": ["claim", "complete", "release"],
                    "description": "Action to perform on the task"
                },
            },
            "required": ["task_id", "action"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return False

    async def call(self, input_data: dict, context) -> ToolResult:
        # 优先跟随 context.working_dir —— 进 worktree 后任务队列要跟着进隔离区，
        # 构造时固定的 _project_dir 只作为兜底（context 没传 working_dir 时）
        tl = TaskList(getattr(context, "working_dir", None) or self._project_dir)
        task_id = input_data["task_id"]
        action = input_data["action"]
        agent_name = context.extra.get("agent_name", "main")

        if action == "claim":
            task = tl.claim_task(task_id, agent_name)
            if task is None:
                return ToolResult(
                    content=f"Failed to claim task '{task_id}'. "
                            f"It may already be claimed, not pending, or has unmet dependencies.",
                    is_error=True,
                )
            return ToolResult(
                content=f"Task '{task_id}' claimed by {agent_name}.\n"
                        f"Subject: {task.subject}\n"
                        f"Description: {task.description}"
            )

        elif action == "complete":
            task = tl.complete_task(task_id)
            if task is None:
                return ToolResult(content=f"Task '{task_id}' not found.", is_error=True)
            return ToolResult(content=f"Task '{task_id}' marked as completed.")

        elif action == "release":
            task = tl.release_task(task_id)
            if task is None:
                return ToolResult(content=f"Task '{task_id}' not found.", is_error=True)
            return ToolResult(content=f"Task '{task_id}' released back to pending.")

        return ToolResult(content=f"Unknown action: {action}", is_error=True)
