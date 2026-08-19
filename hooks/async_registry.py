"""
AsyncHookRegistry —— 1:1 复刻 cc-haha-main src/utils/hooks/AsyncHookRegistry.ts

管理异步 hook 的注册、轮询、响应检测和清理。

核心功能:
  - register_pending_async_hook(): 注册一个异步运行的 hook
  - check_for_async_hook_responses(): 轮询所有 pending hook 的 stdout，检测 JSON 响应
  - finalize_pending_async_hooks(): 会话结束时清理所有 pending hook
  - remove_delivered_async_hooks(): 移除已投递的 hook
"""

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional


# ================================================================
# PendingAsyncHook —— 对应 PendingAsyncHook 类型
# ================================================================

@dataclass
class PendingAsyncHook:
    """对应 PendingAsyncHook"""
    process_id: str
    hook_id: str
    hook_name: str
    hook_event: str  # HookEvent | 'StatusLine' | 'FileSuggestion'
    tool_name: Optional[str] = None
    plugin_id: Optional[str] = None
    start_time: float = 0.0
    timeout: float = 15.0  # 默认 15s
    command: str = ""
    response_attachment_sent: bool = False

    # Python 特有：存储进程对象和输出回调
    _process: Any = field(default=None, repr=False)
    _stdout_callback: Optional[Callable] = field(default=None, repr=False)
    _stderr_callback: Optional[Callable] = field(default=None, repr=False)
    _stop_progress_callback: Optional[Callable] = field(default=None, repr=False)


# ================================================================
# 全局注册表 —— 对应 const pendingHooks = new Map()
# ================================================================

_pending_hooks: Dict[str, PendingAsyncHook] = {}


def register_pending_async_hook(
    process_id: str,
    hook_id: str,
    hook_name: str,
    hook_event: str,
    command: str,
    timeout: float = 15.0,
    tool_name: Optional[str] = None,
    plugin_id: Optional[str] = None,
    process: Any = None,
    stdout_callback: Optional[Callable] = None,
    stderr_callback: Optional[Callable] = None,
) -> None:
    """
    对应 registerPendingAsyncHook()

    注册一个异步运行的 hook。当 hook 命令在后台执行时调用此函数，
    将其加入全局注册表以便后续轮询检查响应。
    """
    hook = PendingAsyncHook(
        process_id=process_id,
        hook_id=hook_id,
        hook_name=hook_name,
        hook_event=hook_event,
        tool_name=tool_name,
        plugin_id=plugin_id,
        start_time=time.time(),
        timeout=timeout,
        command=command,
        response_attachment_sent=False,
        _process=process,
        _stdout_callback=stdout_callback,
        _stderr_callback=stderr_callback,
    )
    _pending_hooks[process_id] = hook


def get_pending_async_hooks() -> List[PendingAsyncHook]:
    """对应 getPendingAsyncHooks() —— 返回所有未投递响应的 hook"""
    return [h for h in _pending_hooks.values() if not h.response_attachment_sent]


def remove_delivered_async_hooks(process_ids: List[str]) -> None:
    """对应 removeDeliveredAsyncHooks() —— 移除已投递响应的 hook"""
    for pid in process_ids:
        hook = _pending_hooks.get(pid)
        if hook and hook.response_attachment_sent:
            _pending_hooks.pop(pid, None)


async def check_for_async_hook_responses() -> List[Dict[str, Any]]:
    """
    对应 checkForAsyncHookResponses()

    轮询所有 pending hook，检查 stdout 中是否有 JSON 响应。
    返回已完成且解析成功的响应列表。

    流程:
      1. 遍历所有 pending hook
      2. 检查进程状态（running/completed/killed）
      3. 已完成 → 解析 stdout JSON 行 → 标记 response_attachment_sent → 返回响应
      4. 已杀死/无输出 → 移除
    """
    responses = []
    to_remove = []

    for pid, hook in list(_pending_hooks.items()):
        # 检查进程状态
        proc = hook._process
        if proc is None:
            to_remove.append(pid)
            continue

        # 检查是否已完成
        if hasattr(proc, 'returncode') and proc.returncode is not None:
            exit_code = proc.returncode

            if hook.response_attachment_sent:
                to_remove.append(pid)
                continue

            # 读取 stdout
            stdout = ""
            stderr = ""
            if hook._stdout_callback:
                try:
                    stdout = await hook._stdout_callback()
                except Exception:
                    stdout = ""
            if hook._stderr_callback:
                try:
                    stderr = hook._stderr_callback()
                except Exception:
                    stderr = ""

            if not stdout.strip():
                to_remove.append(pid)
                continue

            # 解析 JSON 行（对应源码逐行扫描 stdout 查找 JSON）
            import json as json_module
            response = {}
            for line in stdout.split("\n"):
                line = line.strip()
                if line.startswith("{"):
                    try:
                        parsed = json_module.loads(line)
                        if "async" not in parsed:
                            response = parsed
                            break
                    except json_module.JSONDecodeError:
                        pass

            hook.response_attachment_sent = True
            responses.append({
                "process_id": pid,
                "response": response,
                "hook_name": hook.hook_name,
                "hook_event": hook.hook_event,
                "tool_name": hook.tool_name,
                "plugin_id": hook.plugin_id,
                "stdout": stdout,
                "stderr": stderr,
                "exit_code": exit_code,
            })
            to_remove.append(pid)

        # 检查超时
        elif time.time() - hook.start_time > hook.timeout:
            if hasattr(proc, 'kill'):
                try:
                    proc.kill()
                except Exception:
                    pass
            to_remove.append(pid)

    # 清理
    for pid in to_remove:
        hook = _pending_hooks.pop(pid, None)
        if hook and hook._stop_progress_callback:
            hook._stop_progress_callback()

    return responses


async def finalize_pending_async_hooks() -> None:
    """
    对应 finalizePendingAsyncHooks()

    会话结束时清理所有 pending hook。
    已完成的 → 记录结果；运行中的 → kill。
    """
    for pid, hook in list(_pending_hooks.items()):
        proc = hook._process
        if proc is not None:
            if hasattr(proc, 'returncode') and proc.returncode is not None:
                # 已完成
                pass
            else:
                # 运行中 → kill
                if hasattr(proc, 'kill'):
                    try:
                        proc.kill()
                    except Exception:
                        pass
        if hook._stop_progress_callback:
            hook._stop_progress_callback()

    _pending_hooks.clear()


def clear_all_async_hooks() -> None:
    """对应 clearAllAsyncHooks() —— 测试用"""
    for hook in _pending_hooks.values():
        if hook._stop_progress_callback:
            hook._stop_progress_callback()
    _pending_hooks.clear()
