"""
Task 类型定义 —— 对应 Claude Code src/Task.ts

任务生命周期:
  pending → running → completed
                    → failed
                    → killed

任务类型:
  local_bash     — 后台 shell 命令
  local_agent    — 后台 agent 子任务
"""

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

# 简化版：只保留核心类型
TaskType = str  # "local_bash" | "local_agent"
TaskStatus = str  # "pending" | "running" | "completed" | "failed" | "killed"

# Task ID 前缀（对应 Claude Code 的 TASK_ID_PREFIXES）
TASK_ID_PREFIXES = {
    "local_bash": "b",
    "local_agent": "a",
}

import random
import string

def generate_task_id(task_type: TaskType) -> str:
    """生成 task ID（前缀 + 8 位随机字符）"""
    prefix = TASK_ID_PREFIXES.get(task_type, "x")
    suffix = "".join(random.choices(string.ascii_lowercase + string.digits, k=8))
    return f"{prefix}_{suffix}"


@dataclass
class TaskState:
    """单个任务的状态 —— 对应 TaskStateBase"""
    id: str
    type: TaskType
    status: TaskStatus = "pending"
    description: str = ""
    tool_use_id: Optional[str] = None   # 关联的 tool_use ID
    start_time: float = field(default_factory=time.time)
    end_time: Optional[float] = None
    output: str = ""                    # 累积输出（内存中）
    exit_code: Optional[int] = None
    extra: dict = field(default_factory=dict)  # 元数据（如 output_file 路径）
    notified: bool = False              # 是否已发送完成通知
    # ━ Autonomous task discovery ━
    subject: str = ""                   # 任务标题（一行，LLM 用）
    owner: Optional[str] = None         # 占用此任务的 agent name
    blocked_by: list = field(default_factory=list)  # 依赖的任务 ID 列表
    claimed_at: Optional[float] = None  # claim 时间幂—

    def is_terminal(self) -> bool:
        return self.status in ("completed", "failed", "killed")

    def append_output(self, chunk: str):
        self.output += chunk

    def mark_running(self):
        self.status = "running"
        self.start_time = time.time()

    def mark_completed(self, exit_code: int = 0):
        self.status = "completed"
        self.end_time = time.time()
        self.exit_code = exit_code

    def mark_failed(self, exit_code: int = -1):
        self.status = "failed"
        self.end_time = time.time()
        self.exit_code = exit_code

    def mark_killed(self):
        self.status = "killed"
        self.end_time = time.time()

    def summary(self) -> str:
        duration = ""
        if self.end_time:
            duration = f", took {self.end_time - self.start_time:.1f}s"
        return f"[{self.id}] {self.status}: {self.description}{duration}"
