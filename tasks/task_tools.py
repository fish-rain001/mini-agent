"""
Task 工具 —— 让 LLM 可以创建、监控、停止后台任务。

对应 Claude Code:
  - TaskCreateTool  → src/tools/TaskCreateTool/
  - TaskOutputTool  → src/tools/TaskOutputTool/
  - TaskStopTool    → src/tools/TaskStopTool/
"""

from typing import Optional

from tools.base import Tool, ToolResult
from .types import TaskState
from .store import TaskStore
from .runner import TaskRunner


class TaskCreateTool(Tool):
    """
    创建后台任务。

    LLM 可以调用此工具启动一个后台 bash 命令或 agent 子任务，
    然后继续处理其他事情，稍后通过 TaskOutput 检查结果。
    """
    name = "TaskCreate"
    description = "Launch a background task (bash command or agent sub-task). Returns a task ID for later output checking."
    search_hint = "background task spawn async"

    def __init__(self, task_store: TaskStore, task_runner: TaskRunner,
                 config=None, tool_registry=None):
        super().__init__()
        self.store = task_store
        self.runner = task_runner
        self.config = config
        self.tool_registry = tool_registry

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "description": {
                    "type": "string",
                    "description": "Description of what this task does",
                },
                "command": {
                    "type": "string",
                    "description": "The shell command to run (for 'bash' type)",
                },
                "prompt": {
                    "type": "string",
                    "description": "The agent prompt to run (for 'agent' type)",
                },
                "kind": {
                    "type": "string",
                    "enum": ["bash", "agent"],
                    "description": "Task kind: 'bash' for shell command, 'agent' for sub-agent",
                    "default": "bash",
                },
                "timeout": {
                    "type": "integer",
                    "description": "Timeout in seconds",
                },
            },
            "required": ["description"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return False

    async def call(self, input_data: dict, context) -> ToolResult:
        description = input_data["description"]
        kind = input_data.get("kind", "bash")
        command = input_data.get("command", "")
        prompt = input_data.get("prompt", "")
        timeout = input_data.get("timeout", 300)

        if kind == "bash" and not command:
            return ToolResult(content="Error: 'command' is required for bash tasks", is_error=True)
        if kind == "agent" and not prompt:
            return ToolResult(content="Error: 'prompt' is required for agent tasks", is_error=True)

        task_type = "local_bash" if kind == "bash" else "local_agent"

        # agent 类型必须有 config/registry，否则 run_agent 里 AgentLoop(None, None) 会炸
        if kind == "agent" and (self.config is None or self.tool_registry is None):
            return ToolResult(
                content="Error: agent tasks require config and tool_registry",
                is_error=True,
            )

        task = self.store.create(task_type, description)

        # 启动后台任务
        self.runner.launch(
            task,
            command=command,
            user_message=prompt,
            config=self.config,
            tool_registry=self.tool_registry,
            cwd=context.working_dir,
            timeout_s=timeout,
        )

        return ToolResult(
            content=(
                f"Task created: {task.id}\n"
                f"  Type: {kind}\n"
                f"  Status: {task.status}\n"
                f"  Description: {description}\n\n"
                f"Use TaskOutput(task_id='{task.id}') to check the result.\n"
                f"Use TaskStop(task_id='{task.id}') to stop it."
            ),
        )


class TaskOutputTool(Tool):
    """
    读取后台任务输出 —— 对应 TaskOutputTool + tailFile 模式。

    优先读取磁盘输出文件（对应 getTaskOutputPath + tailFile），
    fallback 到内存中的 task.output。
    """
    name = "TaskOutput"
    description = "Get the current output of a background task. Returns output and status."
    search_hint = "task output result check"

    def __init__(self, task_store: TaskStore, task_runner: TaskRunner = None):
        super().__init__()
        self.store = task_store
        self.runner = task_runner

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "task_id": {
                    "type": "string",
                    "description": "The task ID to get output from",
                },
            },
            "required": ["task_id"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return True

    async def call(self, input_data: dict, context) -> ToolResult:
        task_id = input_data["task_id"]
        task = self.store.get(task_id)

        if task is None:
            return ToolResult(
                content=f"Error: Task not found: {task_id}",
                is_error=True,
            )

        if self.runner:
            output = self.runner.read_output_file(task_id)
        else:
            output = task.output or "(no output yet)"

        if not output:
            output = task.output or "(no output yet)"

        return ToolResult(
            content=(
                f"Task: {task_id}\n"
                f"  Status: {task.status}\n"
                f"  {task.summary()}\n"
                f"  Output:\n{output}"
            ),
        )


class TaskStopTool(Tool):
    """
    停止后台任务。
    """
    name = "TaskStop"
    description = "Stop a running background task. Kills the process if still running."
    search_hint = "task stop kill cancel"

    def __init__(self, task_store: TaskStore, task_runner: TaskRunner):
        super().__init__()
        self.store = task_store
        self.runner = task_runner

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "task_id": {
                    "type": "string",
                    "description": "The task ID to stop",
                },
            },
            "required": ["task_id"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return False

    async def call(self, input_data: dict, context) -> ToolResult:
        task_id = input_data["task_id"]
        task = self.store.get(task_id)

        if task is None:
            return ToolResult(
                content=f"Error: Task not found: {task_id}",
                is_error=True,
            )
        if task.is_terminal():
            return ToolResult(
                content=f"Task {task_id} is already in terminal state: {task.status}",
            )

        self.runner.stop(task_id)
        return ToolResult(content=f"Task {task_id} stopped (was: {task.status}).")
