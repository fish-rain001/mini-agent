"""
权限系统 —— 对应 cc-haha src/utils/permissions/ + src/hooks/toolPermission/

模块结构:
  - types.py:      类型定义（对应 src/types/permissions.ts）
  - context.py:    权限决策引擎（对应 permissions.ts + PermissionContext.ts）
  - hooks.py:      钩子执行（对应 hooks.ts executePermissionRequestHooks）
  - cli_handler.py: CLI 交互式处理（对应 interactiveHandler.ts + permission.ts）
  - loader.py:     settings.json 加载（对应 permissionsLoader.ts）
"""

from .types import (
    PermissionBehavior,
    PermissionMode,
    PermissionAllowDecision,
    PermissionAskDecision,
    PermissionDenyDecision,
    PermissionResult,
    HookMatcher,
    HookCommand,
    HookType,
    ToolPermissionContext,
)
from .context import PermissionContext
from .loader import load_settings

__all__ = [
    "PermissionBehavior",
    "PermissionMode",
    "PermissionAllowDecision",
    "PermissionAskDecision",
    "PermissionDenyDecision",
    "PermissionResult",
    "HookMatcher",
    "HookCommand",
    "HookType",
    "ToolPermissionContext",
    "PermissionContext",
    "load_settings",
]
