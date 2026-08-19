"""
Session Hooks —— 1:1 复刻 cc-haha-main src/utils/hooks/sessionHooks.ts

管理会话级别的临时 hook 存储。Session hooks 是内存中的、临时的，
在会话/Agent 结束时自动清除。

核心功能:
  - add_session_hook(): 向 session 添加 command/prompt hook
  - add_function_hook(): 添加函数回调 hook
  - remove_session_hook(): 移除特定 hook
  - remove_function_hook(): 按 ID 移除函数 hook
  - get_session_hooks(): 获取 session 的所有 hook（排除 function hook）
  - get_session_function_hooks(): 仅获取 function hook
  - clear_session_hooks(): 清除 session 的所有 hook
"""

from typing import Any, Callable, Dict, List, Optional
from dataclasses import dataclass, field


# ═══════════════════════════════════════════════════════════════════
# 类型定义 —— 对应 SessionStore / SessionHookMatcher 等
# ═══════════════════════════════════════════════════════════════════

@dataclass
class FunctionHook:
    """对应 FunctionHook 类型 —— 函数回调 hook，不可持久化"""
    type: str = "function"
    id: str = ""
    timeout: float = 5.0
    callback: Optional[Callable] = None
    error_message: str = ""
    status_message: str = ""


@dataclass
class SessionHookMatcher:
    """对应 SessionHookMatcher"""
    matcher: str = ""
    skill_root: Optional[str] = None
    hooks: List[Dict[str, Any]] = field(default_factory=list)
    # 每个 hook 格式: {"hook": HookCommand|FunctionHook, "on_hook_success": Optional[Callable]}


@dataclass
class SessionStore:
    """对应 SessionStore —— 单个 session 的 hook 存储"""
    hooks: Dict[str, List[SessionHookMatcher]] = field(default_factory=dict)
    # key: HookEvent, value: SessionHookMatcher[]


# ================================================================
# 全局 session hooks 存储 —— 对应 AppState.sessionHooks (Map)
# ================================================================

_session_hooks: Dict[str, SessionStore] = {}


def _get_or_create_store(session_id: str) -> SessionStore:
    """获取或创建 session 的 hook store"""
    if session_id not in _session_hooks:
        _session_hooks[session_id] = SessionStore()
    return _session_hooks[session_id]


# ═══════════════════════════════════════════════════════════════════
# add_session_hook —— 对应 addSessionHook()
# ═══════════════════════════════════════════════════════════════════

def add_session_hook(
    session_id: str,
    event: str,
    matcher: str,
    hook: Dict[str, Any],
    on_hook_success: Optional[Callable] = None,
    skill_root: Optional[str] = None,
) -> None:
    """
    对应 addSessionHook()

    向 session 添加一个 command/prompt hook。
    Session hooks 是临时的、内存中的，会话结束时清除。
    """
    store = _get_or_create_store(session_id)
    event_matchers = store.hooks.get(event, [])

    # 查找已有 matcher 或创建新 matcher
    existing = None
    for m in event_matchers:
        if m.matcher == matcher and m.skill_root == skill_root:
            existing = m
            break

    if existing:
        existing.hooks.append({"hook": hook, "on_hook_success": on_hook_success})
    else:
        event_matchers.append(SessionHookMatcher(
            matcher=matcher,
            skill_root=skill_root,
            hooks=[{"hook": hook, "on_hook_success": on_hook_success}],
        ))

    store.hooks[event] = event_matchers


# ═══════════════════════════════════════════════════════════════════
# add_function_hook —— 对应 addFunctionHook()
# ═══════════════════════════════════════════════════════════════════

def add_function_hook(
    session_id: str,
    event: str,
    matcher: str,
    callback: Callable,
    error_message: str,
    timeout: float = 5.0,
    hook_id: Optional[str] = None,
) -> str:
    """
    对应 addFunctionHook()

    添加函数回调 hook。函数 hook 在内存中执行 TypeScript 回调的等价物，
    用于验证/拦截逻辑。
    """
    import random
    hid = hook_id or f"function-hook-{int(hook_id) if hook_id else random.randint(10000, 99999)}"

    func_hook = FunctionHook(
        type="function",
        id=hid,
        timeout=timeout,
        callback=callback,
        error_message=error_message,
    )

    add_session_hook(session_id, event, matcher, {
        "type": "function",
        "id": hid,
        "timeout": timeout,
    })

    # 将 callback 存储到 store 的 hook 条目中
    store = _get_or_create_store(session_id)
    for m in store.hooks.get(event, []):
        if m.matcher == matcher:
            for h in m.hooks:
                if h["hook"].get("id") == hid:
                    h["hook"]["_callback"] = callback
                    h["hook"]["_error_message"] = error_message

    return hid


# ═══════════════════════════════════════════════════════════════════
# remove_session_hook / remove_function_hook
# ═══════════════════════════════════════════════════════════════════

def remove_session_hook(
    session_id: str,
    event: str,
    hook: Dict[str, Any],
) -> None:
    """
    对应 removeSessionHook() —— 移除特定 hook
    """
    store = _session_hooks.get(session_id)
    if not store:
        return

    event_matchers = store.hooks.get(event, [])
    for matcher in event_matchers:
        matcher.hooks = [
            h for h in matcher.hooks
            if h["hook"] != hook
        ]

    # 清理空的 matcher
    store.hooks[event] = [m for m in event_matchers if m.hooks]
    if not store.hooks[event]:
        del store.hooks[event]


def remove_function_hook(
    session_id: str,
    event: str,
    hook_id: str,
) -> None:
    """
    对应 removeFunctionHook() —— 按 ID 移除函数 hook
    """
    store = _session_hooks.get(session_id)
    if not store:
        return

    event_matchers = store.hooks.get(event, [])
    for matcher in event_matchers:
        matcher.hooks = [
            h for h in matcher.hooks
            if h["hook"].get("id") != hook_id
        ]

    store.hooks[event] = [m for m in event_matchers if m.hooks]
    if not store.hooks[event]:
        del store.hooks[event]


# ═══════════════════════════════════════════════════════════════════
# get_session_hooks / get_session_function_hooks
# ═══════════════════════════════════════════════════════════════════

def get_session_hooks(
    session_id: str,
    event: Optional[str] = None,
) -> Dict[str, List[Dict[str, Any]]]:
    """
    对应 getSessionHooks()

    获取 session 的所有 hook（排除 function hook）。
    返回: { event: [{matcher, hooks, skillRoot?}, ...] }
    """
    store = _session_hooks.get(session_id)
    if not store:
        return {}

    result = {}
    events_to_check = [event] if event else list(store.hooks.keys())

    for evt in events_to_check:
        matchers = store.hooks.get(evt, [])
        converted = []
        for m in matchers:
            # 过滤掉 function hook
            command_hooks = [
                h["hook"] for h in m.hooks
                if h["hook"].get("type") != "function"
            ]
            if command_hooks:
                entry = {"matcher": m.matcher, "hooks": command_hooks}
                if m.skill_root:
                    entry["skill_root"] = m.skill_root
                converted.append(entry)
        if converted:
            result[evt] = converted

    return result


def get_session_function_hooks(
    session_id: str,
    event: Optional[str] = None,
) -> Dict[str, List[Dict[str, Any]]]:
    """
    对应 getSessionFunctionHooks()

    仅获取 session 的 function hook。
    """
    store = _session_hooks.get(session_id)
    if not store:
        return {}

    result = {}
    events_to_check = [event] if event else list(store.hooks.keys())

    for evt in events_to_check:
        matchers = store.hooks.get(evt, [])
        func_matchers = []
        for m in matchers:
            func_hooks = [
                h["hook"] for h in m.hooks
                if h["hook"].get("type") == "function"
            ]
            if func_hooks:
                func_matchers.append({
                    "matcher": m.matcher,
                    "hooks": func_hooks,
                })
        if func_matchers:
            result[evt] = func_matchers

    return result


# ═══════════════════════════════════════════════════════════════════
# clear_session_hooks —— 对应 clearSessionHooks()
# ═══════════════════════════════════════════════════════════════════

def clear_session_hooks(session_id: str) -> None:
    """对应 clearSessionHooks() —— 清除 session 的所有 hook"""
    _session_hooks.pop(session_id, None)
