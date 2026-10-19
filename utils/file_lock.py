"""
跨平台独占锁 —— 移植自 OpenHarness utils/file_lock.py，并补上进程内互斥层。

用于串行化共享文件上的「读-改-写」序列（mailbox inbox、requests.json 等）。

两层锁，缺一不可：
  1. 进程内 threading.Lock（按路径）—— 同进程的线程/协程互斥
  2. 平台文件锁（fcntl / msvcrt）  —— 跨进程互斥

为什么必须加第 1 层（原实现没有）:
  OpenHarness 的 swarm 队友跑在**子进程**里，只靠文件锁就够。mini-agent 的
  子 agent 是**同进程协程**，而 Windows 的 msvcrt.locking 是按进程而非按句柄
  判定的 —— 同进程第二个线程锁同一区间会立刻抛 OSError(36) "Resource
  deadlock avoided"，而不是排队等待。实测 12 线程并发 send 会丢 29/180 条。

与原实现的其它差异（仅适配，不改逻辑）:
  - 原文件依赖 openharness.platforms.get_platform()，改用 platform.system()
  - 异常类名 SwarmLockError → FileLockError（本项目不叫 swarm）

注意：进程内用的是 RLock，同线程重入不会自锁，但重入时仍会再次尝试平台
文件锁。当前调用方（mailbox send/drain）没有嵌套使用。
"""

from __future__ import annotations

import platform
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Iterator


class FileLockError(RuntimeError):
    """文件锁失败的基类"""


class FileLockUnavailableError(FileLockError):
    """当前平台不支持文件锁"""


# 按锁文件路径缓存的进程内互斥量
_process_locks: Dict[str, threading.RLock] = {}
_process_locks_guard = threading.Lock()


def _get_process_lock(key: str) -> threading.RLock:
    with _process_locks_guard:
        lock = _process_locks.get(key)
        if lock is None:
            lock = threading.RLock()
            _process_locks[key] = lock
        return lock


@contextmanager
def exclusive_file_lock(lock_path: Path) -> Iterator[None]:
    """在 with 块期间持有对 lock_path 的独占锁（进程内 + 跨进程）"""
    path = Path(lock_path)
    with _get_process_lock(str(path.absolute())):
        system = platform.system()
        if system == "Windows":
            with _exclusive_windows_lock(path):
                yield
            return
        if system in ("Darwin", "Linux"):
            with _exclusive_posix_lock(path):
                yield
            return
        raise FileLockUnavailableError(f"file locking is not supported on {system!r}")


@contextmanager
def _exclusive_posix_lock(lock_path: Path) -> Iterator[None]:
    try:
        import fcntl
    except ImportError as exc:
        raise FileLockUnavailableError(f"fcntl not available: {exc}") from exc

    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.touch(exist_ok=True)
    with lock_path.open("a+b") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


@contextmanager
def _exclusive_windows_lock(lock_path: Path) -> Iterator[None]:
    try:
        import msvcrt
    except ImportError as exc:
        raise FileLockUnavailableError(f"msvcrt not available: {exc}") from exc

    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as lock_file:
        # msvcrt.locking 要求文件以二进制打开且锁定的字节区间必须存在。
        # 这里锁住第一个字节，覆盖整个临界区。
        lock_file.seek(0)
        if lock_path.stat().st_size == 0:
            lock_file.write(b"\0")
            lock_file.flush()
        lock_file.seek(0)
        msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
        try:
            yield
        finally:
            lock_file.seek(0)
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
