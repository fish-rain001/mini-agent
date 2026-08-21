"""
Task 磁盘输出管理。

提供:
  - 统一的任务输出文件路径
  - 尾部读取（大文件只读尾部，不爆上下文）
  - 磁盘上限保护
"""

import os
import tempfile
from pathlib import Path

# 5GB 磁盘上限
MAX_TASK_OUTPUT_BYTES = 5 * 1024 * 1024 * 1024
MAX_TASK_OUTPUT_BYTES_DISPLAY = "5GB"

DEFAULT_MAX_READ_BYTES = 8 * 1024 * 1024  # 8MB

# 任务输出目录的工作目录（由 main.py 初始化时设置，跟随项目目录）
_working_dir = None


def set_task_output_working_dir(working_dir: str) -> None:
    """由 main.py 初始化时调用，让任务输出跟随项目目录"""
    global _working_dir
    _working_dir = working_dir


def get_task_output_dir() -> str:
    if _working_dir:
        d = os.path.join(_working_dir, ".claude", "tmp", "tasks")
    else:
        d = os.path.join(tempfile.gettempdir(), "mini-agent-tasks")
    os.makedirs(d, exist_ok=True)
    return d


def get_task_output_path(task_id: str) -> str:
    return os.path.join(get_task_output_dir(), f"{task_id}.out")


def ensure_output_file(task_id: str) -> str:
    path = get_task_output_path(task_id)
    if not os.path.exists(path):
        Path(path).touch()
    return path


def get_task_output(
    task_id: str,
    max_bytes: int = DEFAULT_MAX_READ_BYTES,
) -> str:
    """
    读取输出文件。小于 max_bytes 返回全文，超过则只返回尾部。
    """
    path = get_task_output_path(task_id)
    if not os.path.exists(path):
        return "(no output file)"

    try:
        file_size = os.path.getsize(path)
        if file_size == 0:
            return "(empty)"

        with open(path, "r", encoding="utf-8", errors="replace") as f:
            if file_size <= max_bytes:
                return f.read()
            f.seek(max(0, file_size - max_bytes))
            content = f.read()
            omitted_kb = (file_size - max_bytes) // 1024
            return f"[{omitted_kb}KB of earlier output omitted]\n{content}"

    except Exception as e:
        return f"(error reading output: {e})"


def get_task_output_size(task_id: str) -> int:
    path = get_task_output_path(task_id)
    if not os.path.exists(path):
        return 0
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def cleanup_task_output(task_id: str):
    path = get_task_output_path(task_id)
    try:
        os.unlink(path)
    except OSError:
        pass
