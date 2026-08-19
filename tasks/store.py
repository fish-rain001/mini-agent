"""
Task 内存存储 —— 管理所有正在运行和已完成的任务。

对应 Claude Code AppState 中的 tasks 管理。
"""

from typing import Dict, List, Optional

from .types import TaskState, TaskType, generate_task_id


class TaskStore:
    """
    Task 内存存储。

    维护所有任务的运行时状态。任务不会持久化到磁盘。
    """

    def __init__(self):
        self._tasks: Dict[str, TaskState] = {}

    def create(
        self,
        task_type: TaskType,
        description: str,
        tool_use_id: Optional[str] = None,
    ) -> TaskState:
        """创建一个新任务（状态: pending）"""
        task_id = generate_task_id(task_type)
        task = TaskState(
            id=task_id,
            type=task_type,
            description=description,
            tool_use_id=tool_use_id,
        )
        self._tasks[task_id] = task
        return task

    def get(self, task_id: str) -> Optional[TaskState]:
        return self._tasks.get(task_id)

    def list_all(self) -> List[TaskState]:
        return list(self._tasks.values())

    def list_running(self) -> List[TaskState]:
        return [t for t in self._tasks.values() if t.status == "running"]

    def list_terminal(self) -> List[TaskState]:
        return [t for t in self._tasks.values() if t.is_terminal()]

    def remove(self, task_id: str) -> bool:
        """移除一个终端状态的任务"""
        task = self._tasks.get(task_id)
        if task and task.is_terminal():
            del self._tasks[task_id]
            return True
        return False

    def __len__(self) -> int:
        return len(self._tasks)
