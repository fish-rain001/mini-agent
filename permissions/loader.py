"""
权限配置加载器 —— 对应 cc-haha src/utils/permissions/permissionsLoader.ts

从 settings.json 加载权限模式、规则和 hook 配置。

分层加载（对齐 Claude Code User + Project 合并）:
  1. 全局默认 settings.json（mini-agent 框架自带）
  2. 项目 settings.json（working_dir 下）
  合并规则：mode 项目优先，rules 合并（项目追加），hooks 合并。
"""

import json
import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .types import (
    HookCommand,
    HookMatcher,
    HookType,
    PermissionMode,
    ToolPermissionContext,
)

# 全局默认 settings.json（mini-agent 框架自带，所有项目共享的基线）
GLOBAL_SETTINGS_PATH = str(Path(__file__).resolve().parent.parent / "settings.json")


def load_settings(project_root: str) -> Tuple[ToolPermissionContext, List[HookMatcher]]:
    """
    加载 settings.json 中的权限和 hook 配置（全局默认 + 项目合并）。

    返回:
      - ToolPermissionContext: 权限运行时快照
      - List[HookMatcher]: PermissionRequest hook 配置

    对应源码 permissionsLoader 的加载逻辑。
    """
    global_ctx, global_hooks = _load_single(GLOBAL_SETTINGS_PATH)
    project_ctx, project_hooks = _load_single(os.path.join(project_root, "settings.json"))

    context = _merge_context(global_ctx, project_ctx)
    hooks = global_hooks + project_hooks
    return context, hooks


def load_all_hooks(project_root: str) -> Dict[str, List[HookMatcher]]:
    """加载所有 hook 事件（全局默认 + 项目合并）"""
    result: Dict[str, List[HookMatcher]] = {}

    for path in (GLOBAL_SETTINGS_PATH, os.path.join(project_root, "settings.json")):
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                hooks_config = json.load(f).get("hooks", {})
        except (json.JSONDecodeError, IOError):
            continue

        for event_name, matchers in hooks_config.items():
            parsed = _parse_hook_matchers(matchers)
            if event_name in result:
                result[event_name] = result[event_name] + parsed
            else:
                result[event_name] = parsed

    return result


# ═══════════════════════════════════════════════════════════════
# 单个 settings.json 加载
# ═══════════════════════════════════════════════════════════════

def _load_single(path: str) -> Tuple[Optional[ToolPermissionContext], List[HookMatcher]]:
    """加载单个 settings.json，返回 (context 或 None, PermissionRequest hooks)"""
    if not os.path.isfile(path):
        return None, []

    try:
        with open(path, "r", encoding="utf-8") as f:
            settings = json.load(f)
    except (json.JSONDecodeError, IOError):
        return None, []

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

    # ---- PermissionRequest hook ----
    hooks_config = settings.get("hooks", {})
    permission_request_hooks = hooks_config.get("PermissionRequest", [])
    hook_matchers = _parse_hook_matchers(permission_request_hooks)

    return context, hook_matchers


def _merge_context(
    global_ctx: Optional[ToolPermissionContext],
    project_ctx: Optional[ToolPermissionContext],
) -> ToolPermissionContext:
    """合并全局 + 项目权限上下文。mode 项目优先，rules 合并。"""
    if global_ctx is None and project_ctx is None:
        return _default_context()
    if global_ctx is None:
        return project_ctx
    if project_ctx is None:
        return global_ctx

    # mode：项目非 default 时优先，否则用全局
    mode = project_ctx.mode if project_ctx.mode != PermissionMode.DEFAULT else global_ctx.mode

    return ToolPermissionContext(
        mode=mode,
        additional_working_directories={**global_ctx.additional_working_directories,
                                         **project_ctx.additional_working_directories},
        always_allow_rules=_merge_rules(global_ctx.always_allow_rules, project_ctx.always_allow_rules),
        always_deny_rules=_merge_rules(global_ctx.always_deny_rules, project_ctx.always_deny_rules),
        always_ask_rules=_merge_rules(global_ctx.always_ask_rules, project_ctx.always_ask_rules),
        is_bypass_permissions_mode_available=(
            global_ctx.is_bypass_permissions_mode_available
            and project_ctx.is_bypass_permissions_mode_available
        ),
    )


def _merge_rules(global_rules: Dict[str, List[str]],
                 project_rules: Dict[str, List[str]]) -> Dict[str, List[str]]:
    """合并规则字典：项目规则追加到全局，去重"""
    merged = {source: list(rules) for source, rules in global_rules.items()}
    for source, rules in project_rules.items():
        if source in merged:
            for r in rules:
                if r not in merged[source]:
                    merged[source].append(r)
        else:
            merged[source] = list(rules)
    return merged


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
