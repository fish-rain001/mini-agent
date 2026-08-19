"""
Hook 系统 —— 对应 cc-haha src/utils/hooks.ts + src/schemas/hooks.ts

支持 27 个 HookEvent，4 种 HookCommand 类型。
独立于 permissions 模块，被 Agent Loop 和权限系统共同使用。
"""

from .types import (
    HookEvent,
    HookCommand,
    HookCommandType,
    HookMatcher,
    HookInput,
    HookOutput,
    HookDecision,
    HookResult,
    ACTIVE_HOOK_EVENTS,
)
from .engine import execute_hooks
from .loader import load_hook_configs
from .async_registry import (
    PendingAsyncHook,
    register_pending_async_hook,
    get_pending_async_hooks,
    remove_delivered_async_hooks,
    check_for_async_hook_responses,
    finalize_pending_async_hooks,
    clear_all_async_hooks,
)
from .config_manager import (
    get_hook_event_metadata,
    group_hooks_by_event_and_matcher,
    get_sorted_matchers_for_event,
    get_hooks_for_matcher,
    capture_hooks_config_snapshot,
    update_hooks_config_snapshot,
    get_hooks_config_from_snapshot,
)
from .session_hooks import (
    FunctionHook,
    SessionHookMatcher,
    SessionStore,
    add_session_hook,
    add_function_hook,
    remove_session_hook,
    remove_function_hook,
    get_session_hooks,
    get_session_function_hooks,
    clear_session_hooks,
)
from .frontmatter_hooks import (
    register_frontmatter_hooks,
    register_skill_hooks,
    register_agent_hooks,
)

__all__ = [
    # types
    "HookEvent",
    "HookCommand",
    "HookCommandType",
    "HookMatcher",
    "HookInput",
    "HookOutput",
    "HookDecision",
    "HookResult",
    "ACTIVE_HOOK_EVENTS",
    # engine
    "execute_hooks",
    # loader
    "load_hook_configs",
    # async_registry
    "PendingAsyncHook",
    "register_pending_async_hook",
    "get_pending_async_hooks",
    "remove_delivered_async_hooks",
    "check_for_async_hook_responses",
    "finalize_pending_async_hooks",
    "clear_all_async_hooks",
    # config_manager
    "get_hook_event_metadata",
    "group_hooks_by_event_and_matcher",
    "get_sorted_matchers_for_event",
    "get_hooks_for_matcher",
    "capture_hooks_config_snapshot",
    "update_hooks_config_snapshot",
    "get_hooks_config_from_snapshot",
    # session_hooks
    "FunctionHook",
    "SessionHookMatcher",
    "SessionStore",
    "add_session_hook",
    "add_function_hook",
    "remove_session_hook",
    "remove_function_hook",
    "get_session_hooks",
    "get_session_function_hooks",
    "clear_session_hooks",
    # frontmatter_hooks
    "register_frontmatter_hooks",
    "register_skill_hooks",
    "register_agent_hooks",
]
