"""
Task Framework — 状态机 + 轮询 + 通知注入。
对齐 Claude Code src/utils/task/framework.ts。

职责:
  1. update_task_state()    — 不可变风格的任务状态更新
  2. evict_terminal_tasks() — 清理已通知的终态任务
  3. poll_tasks()           — 每次轮询检查终态任务，生成通知
  4. TaskPoller             — 在 Agent Loop 每轮迭代调用

集成方式:
  AgentLoop._run_loop() 每轮开始时:
    notifications = poller.poll(store)
    将 notifications 作为 tool_result 注入到 messages 中
"""

import time
from typing import Callable, Dict, List, Optional

from .types import TaskState
from .store import TaskStore

# 终端任务在内存中保留多久再清理
STOPPED_DISPLAY_S = 3.0


def update_task_state(
    store: TaskStore,
    task_id: str,
    updater: Callable[[TaskState], TaskState],
) -> Optional[TaskState]:
    """
    不可变风格更新任务状态 —— 对齐 updateTaskState()。

    从 store 取出 task，应用 updater（返回新对象），再存回 store。
    如果 updater 返回同一个对象（无变化），跳过存储。
    """
    task = store.get(task_id)
    if task is None:
        return None
    updated = updater(task)
    if updated is not task:
        store._tasks[task_id] = updated
    return updated


def evict_terminal_tasks(store: TaskStore):
    """
    清理已通知的终态任务 —— 对齐 evictTerminalTask()。

    条件:
      1. 状态为 terminal（completed / failed / killed）
      2. notified == True
      3. 终态已超过 STOPPED_DISPLAY_S 秒
    """
    now = time.time()
    to_remove = []
    for task_id, task in list(store._tasks.items()):
        if not task.is_terminal():
            continue
        if not task.notified:
            continue
        if task.end_time is None:
            to_remove.append(task_id)
            continue
        if now - task.end_time > STOPPED_DISPLAY_S:
            to_remove.append(task_id)

    for tid in to_remove:
        del store._tasks[tid]


def build_completion_notification(task: TaskState) -> dict:
    """
    构建任务完成通知消息 —— 对齐 enqueueTaskNotification()。

    生成一条 user 消息，告诉 LLM 任务已完成。
    不需要 XML <task-notification> 格式——一段格式化文本就够。

    注意必须是普通 user 消息，不能是 tool_result：
      - 用空 tool_use_id → API 400（找不到配对的 tool_use）
      - 用创建任务那次调用的 tool_use_id → 同一个 id 有两条 tool_result，
        同样 400（那次调用已经收到过 "Task created: ..." 的结果了）
    """
    exit_info = ""
    if task.exit_code is not None and task.status != "killed":
        exit_info = f", exit code {task.exit_code}"

    status_text = {
        "completed": "completed successfully",
        "failed": "failed",
        "killed": "was stopped",
    }.get(task.status, task.status)

    duration = ""
    if task.end_time and task.start_time:
        duration = f", took {task.end_time - task.start_time:.1f}s"

    return {
        "role": "user",
        "content": (
            f"[Background Task {task.id} {status_text}{exit_info}{duration}]\n"
            f"  Description: {task.description}\n"
            f"  Use TaskOutput(task_id='{task.id}') to read the full output."
        ),
    }


class TaskPoller:
    """
    后台任务轮询器。

    每轮 Agent Loop 迭代调用 poll() 一次：
      1. 扫描所有任务，发现新终态 → 生成通知
      2. 清理已通知的旧终态任务
    """

    def __init__(self, task_store: TaskStore):
        self.store = task_store

    def poll(self) -> List[dict]:
        notifications: List[dict] = []

        # 1. 检查新终态任务 → 生成通知
        for task in self.store.list_all():
            if task.is_terminal() and not task.notified:
                task.notified = True
                notifications.append(build_completion_notification(task))

        # 2. 清理已通知的旧终态任务
        evict_terminal_tasks(self.store)

        return notifications

    def poll_and_inject(self, messages: List[dict]) -> bool:
        """
        轮询并将通知注入到消息列表末尾。

        Returns:
            True 如果有通知被注入（调用方可能需要跳过本轮的 LLM 调用）。
            实际上通知作为 tool_result 注入，不会中断正常流程。
        """
        notifications = self.poll()
        if notifications:
            messages.extend(notifications)
            return True
        return False

    def force_notify(self, task: TaskState):
        """手动注入某任务的完成通知（用于异常路径）"""
        if not task.notified:
            task.notified = True
        # 通知会由 poll() 在下一轮发现，不需要额外操作
