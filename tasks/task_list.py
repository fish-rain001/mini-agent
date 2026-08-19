"""
Autonomous Task Discovery —— 对应 cc-haha-main src/utils/tasks.ts。

基于 .tasks/ 目录的任务持久化 + 文件锁 claim 机制。
Agent 完成当前任务后进入 IDLE 状态，扫描 .tasks/ 查找未占用的任务。

任务文件格式 (.tasks/<task_id>.json):
  {
    "id": "a_abc12345",
    "subject": "修复注册 bug",
    "description": "config.py 的 API_KEY 配错了",
    "type": "local_agent",
    "status": "pending",
    "owner": null,
    "blocked_by": []
  }
"""

import json
import os
import time
from typing import List, Optional

from .types import TaskState, generate_task_id


class TaskList:
    """
    任务列表管理器。

    目录结构:
      <project>/.tasks/
        <task_id>.json    # 每个任务一个 JSON 文件
    """

    def __init__(self, project_dir: str):
        self.tasks_dir = os.path.join(project_dir, ".tasks")
        os.makedirs(self.tasks_dir, exist_ok=True)

    # ━━━ CRUD ━━━

    def _task_path(self, task_id: str) -> str:
        return os.path.join(self.tasks_dir, f"{task_id}.json")

    def create_task(self, subject: str, description: str = "",
                    task_type: str = "local_agent",
                    blocked_by: list = None) -> TaskState:
        """创建新任务，写入 .tasks/ 目录"""
        task_id = generate_task_id(task_type)
        task = TaskState(
            id=task_id, type=task_type,
            subject=subject, description=description or subject,
            blocked_by=blocked_by or [],
            status="pending",
        )
        self._write_task(task)
        return task

    def get_task(self, task_id: str) -> Optional[TaskState]:
        """读取单个任务"""
        path = self._task_path(task_id)
        if not os.path.isfile(path):
            return None
        return self._read_task(path)

    def update_task(self, task: TaskState) -> None:
        """更新任务文件"""
        self._write_task(task)

    def delete_task(self, task_id: str) -> bool:
        """删除任务文件"""
        path = self._task_path(task_id)
        if os.path.isfile(path):
            os.remove(path)
            return True
        return False

    # ━━━ 扫描 ━━━

    def list_all(self) -> List[TaskState]:
        """列出所有任务"""
        tasks = []
        if not os.path.isdir(self.tasks_dir):
            return tasks
        for fname in sorted(os.listdir(self.tasks_dir)):
            if fname.endswith(".json"):
                path = os.path.join(self.tasks_dir, fname)
                task = self._read_task(path)
                if task:
                    tasks.append(task)
        return tasks

    def list_available(self) -> List[TaskState]:
        """
        列出可抢占的任务：
        - status == "pending"
        - owner is None
        - blocked_by 中的所有任务都已完成
        """
        all_tasks = self.list_all()
        task_map = {t.id: t for t in all_tasks}
        available = []
        for task in all_tasks:
            if task.status != "pending":
                continue
            if task.owner is not None:
                continue
            # 检查依赖是否已解决
            blocked = any(
                bid not in task_map or task_map[bid].status != "completed"
                for bid in task.blocked_by
            )
            if not blocked:
                available.append(task)
        return available

    def list_by_owner(self, owner: str) -> List[TaskState]:
        """列出某个 agent 占用的所有任务"""
        return [t for t in self.list_all() if t.owner == owner]

    # ━━━ Claim（文件锁抢占） ━━━

    def claim_task(self, task_id: str, agent_name: str) -> Optional[TaskState]:
        """
        尝试抢占任务。

        使用文件级别的 "先读后写" 策略防止并发冲突：
        1. 读任务文件
        2. 检查是否可抢占（pending + 无 owner）
        3. 写 owner + claimed_at + mark running
        4. 再次读取验证——如果 owner 不是自己，说明被抢了

        返回抢占成功的 TaskState，或 None。
        """
        task = self.get_task(task_id)
        if task is None:
            return None
        if task.status != "pending":
            return None
        if task.owner is not None and task.owner != agent_name:
            return None
        # 检查依赖
        all_tasks = {t.id: t for t in self.list_all()}
        for bid in task.blocked_by:
            if bid not in all_tasks or all_tasks[bid].status != "completed":
                return None

        # 执行抢占
        task.owner = agent_name
        task.claimed_at = time.time()
        task.status = "running"
        self._write_task(task)

        # 验证抢占成功（防止并发写入覆盖）
        verified = self.get_task(task_id)
        if verified and verified.owner == agent_name:
            return verified
        return None

    def release_task(self, task_id: str) -> Optional[TaskState]:
        """释放任务（设回 pending，清除 owner）"""
        task = self.get_task(task_id)
        if task is None:
            return None
        task.owner = None
        task.claimed_at = None
        task.status = "pending"
        self._write_task(task)
        return task

    def complete_task(self, task_id: str) -> Optional[TaskState]:
        """标记任务完成"""
        task = self.get_task(task_id)
        if task is None:
            return None
        task.status = "completed"
        task.end_time = time.time()
        self._write_task(task)
        return task

    # ━━━ 序列化 ━━━

    def _write_task(self, task: TaskState) -> None:
        data = {
            "id": task.id,
            "type": task.type,
            "subject": task.subject,
            "description": task.description,
            "status": task.status,
            "owner": task.owner,
            "blocked_by": task.blocked_by,
            "claimed_at": task.claimed_at,
            "start_time": task.start_time,
            "end_time": task.end_time,
            "exit_code": task.exit_code,
        }
        path = self._task_path(task.id)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    @staticmethod
    def _read_task(path: str) -> Optional[TaskState]:
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return TaskState(
                id=data.get("id", ""),
                type=data.get("type", "local_agent"),
                subject=data.get("subject", ""),
                description=data.get("description", ""),
                status=data.get("status", "pending"),
                owner=data.get("owner"),
                blocked_by=data.get("blocked_by", []),
                claimed_at=data.get("claimed_at"),
                start_time=data.get("start_time", time.time()),
                end_time=data.get("end_time"),
                exit_code=data.get("exit_code"),
            )
        except Exception:
            return None
