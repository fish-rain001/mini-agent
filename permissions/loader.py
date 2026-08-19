"""
权限配置加载器 —— 对应 cc-haha src/utils/permissions/permissionsLoader.ts

从 settings.json 加载权限模式、规则和 hook 配置。
"""

import json
import os
from typing import Dict, List, Tuple

from .types import (
    HookCommand,
    HookMatcher,
    HookType,
    PermissionMode,
    ToolPermissionContext,
)


def load_settings(project_root: str) -> Tuple[ToolPermissionContext, List[HookMatcher]]:
    """
    加载 settings.json 中的权限和 hook 配置。

    返回:
      - ToolPermissionContext: 权限运行时快照
      - List[HookMatcher]: PermissionRequest hook 配置

    对应源码 permissionsLoader 的加载逻辑。
    """
    settings_path = os.path.join(project_root, "settings.json")

    if not os.path.isfile(settings_path):
        return _default_context(), []

    try:
        with open(settings_path, "r", encoding="utf-8") as f:
            settings = json.load(f)
    except (json.JSONDecodeError, IOError):
        return _default_context(), []

    perm_config = settings.get("permissions", {})

    # ---- 权限模式 ----
    mode_str = perm_config.get("mode", "default")
    try:
        mode = PermissionMode(mode_str)
    except ValueError:
        mode = PermissionMode.DEFAULT

    # ---- 权限规则 ----
    rules_config = perm_config.get("rules", {})
    allow_rules = _parse_rules(rules_config.get("allow", []))
    deny_rules = _parse_rules(rules_config.get("deny", []))
    ask_rules = _parse_rules(rules_config.get("ask", []))

    # ---- 额外工作目录 ----
    extra_dirs_list = perm_config.get("additionalWorkingDirectories", [])
    extra_dirs = {d: d for d in extra_dirs_list if isinstance(d, str)}

    # ---- bypass 权限开关 ----
    bypass_available = perm_config.get("allowBypassPermissions", True)

    context = ToolPermissionContext(
        mode=mode,
        additional_working_directories=extra_dirs,
        always_allow_rules=allow_rules,
        always_deny_rules=deny_rules,
        always_ask_rules=ask_rules,
        is_bypass_permissions_mode_available=bypass_available,
    )

    # ---- Hook 配置 ----
    hooks_config = settings.get("hooks", {})
    permission_request_hooks = hooks_config.get("PermissionRequest", [])
    hook_matchers = _parse_hook_matchers(permission_request_hooks)

    return context, hook_matchers


def load_all_hooks(project_root: str) -> Dict[str, List[HookMatcher]]:
    """加载所有 hook 事件（不仅是 PermissionRequest）"""
    settings_path = os.path.join(project_root, "settings.json")
    if not os.path.isfile(settings_path):
        return {}

    try:
        with open(settings_path, "r", encoding="utf-8") as f:
            hooks_config = json.load(f).get("hooks", {})
    except (json.JSONDecodeError, IOError):
        return {}

    result = {}
    for event_name, matchers in hooks_config.items():
        result[event_name] = _parse_hook_matchers(matchers)
    return result


# ═══════════════════════════════════════════════════════════════════
# 规则解析
# ═══════════════════════════════════════════════════════════════════

def _parse_rules(rule_strings: list) -> Dict[str, List[str]]:
    if not rule_strings:
        return {}
    return {"projectSettings": [str(r).strip() for r in rule_strings if r and str(r).strip()]}


# ═══════════════════════════════════════════════════════════════════
# Hook 配置解析 —— 对应 cc-haha HookMatcher + HookCommand
# ═══════════════════════════════════════════════════════════════════

def _parse_hook_matchers(matchers_config: list) -> List[HookMatcher]:
    """解析 settings.json 中的 hooks 配置"""
    result = []
    for entry in matchers_config:
        if not isinstance(entry, dict):
            continue

        matcher_pattern = entry.get("matcher", "")
        hooks_raw = entry.get("hooks", [])

        commands = [_parse_hook_command(h) for h in hooks_raw if isinstance(h, dict)]
        commands = [c for c in commands if c is not None]

        result.append(HookMatcher(
            matcher=matcher_pattern,
            hooks=commands,
        ))

    return result


def _parse_hook_command(raw: dict) -> HookCommand:
    """解析单条 hook 指令"""
    type_str = raw.get("type", "command")
    try:
        hook_type = HookType(type_str)
    except ValueError:
        hook_type = HookType.COMMAND

    return HookCommand(
        type=hook_type,
        command=raw.get("command", ""),
        prompt=raw.get("prompt", ""),
        url=raw.get("url", ""),
        timeout=raw.get("timeout", 30),
        if_condition=raw.get("if") or None,
        async_mode=raw.get("async", False),
        status_message=raw.get("statusMessage", ""),
        once=raw.get("once", False),
        model=raw.get("model") or None,
        headers=raw.get("headers") or {},
    )


# ═══════════════════════════════════════════════════════════════════
# 默认配置
# ═══════════════════════════════════════════════════════════════════

def _default_context() -> ToolPermissionContext:
    return ToolPermissionContext(
        mode=PermissionMode.DEFAULT,
        always_allow_rules={
            "projectSettings": ["Read", "Glob", "Grep", "WebSearch", "WebFetch", "TodoWrite", "TaskOutput"],
        },
        always_ask_rules={
            "projectSettings": ["Bash", "Write", "Edit", "Agent", "NotebookEdit"],
        },
    )
