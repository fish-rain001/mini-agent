"""
Hook 配置管理器 —— 1:1 复刻 cc-haha-main

对应源文件:
  - src/utils/hooks/hooksConfigManager.ts  (事件元数据 + 分组逻辑)
  - src/utils/hooks/hooksConfigSnapshot.ts (配置快照管理)

核心功能:
  - get_hook_event_metadata(): 每个 hook 事件的 summary + description + matcher 元数据
  - group_hooks_by_event_and_matcher(): 将 hooks 按事件→匹配器分组
  - capture_hooks_config_snapshot(): 启动时捕获配置快照
  - get_hooks_config_from_snapshot(): 读取快照
"""

import json
import os
from typing import Any, Dict, List, Optional


# ═══════════════════════════════════════════════════════════════════
# Hook 事件元数据 —— 对应 getHookEventMetadata()
# ═══════════════════════════════════════════════════════════════════

_HOOK_EVENT_METADATA: Dict[str, Dict[str, Any]] = {
    "PreToolUse": {
        "summary": "Before tool execution",
        "description": (
            "Input to command is JSON of tool call arguments.\n"
            "Exit code 0 - stdout/stderr not shown\n"
            "Exit code 2 - show stderr to model and block tool call\n"
            "Other exit codes - show stderr to user only but continue with tool call"
        ),
        "field_to_match": "tool_name",
    },
    "PostToolUse": {
        "summary": "After tool execution",
        "description": (
            'Input to command is JSON with fields "inputs" (tool call arguments) '
            'and "response" (tool call response).\n'
            "Exit code 0 - stdout shown in transcript mode\n"
            "Exit code 2 - show stderr to model immediately\n"
            "Other exit codes - show stderr to user only"
        ),
        "field_to_match": "tool_name",
    },
    "PostToolUseFailure": {
        "summary": "After tool execution fails",
        "description": (
            "Input to command is JSON with tool_name, tool_input, tool_use_id, "
            "error, error_type, is_interrupt, and is_timeout.\n"
            "Exit code 0 - stdout shown in transcript mode\n"
            "Exit code 2 - show stderr to model immediately\n"
            "Other exit codes - show stderr to user only"
        ),
        "field_to_match": "tool_name",
    },
    "PermissionRequest": {
        "summary": "When a permission dialog is displayed",
        "description": (
            "Input to command is JSON with tool_name, tool_input, and tool_use_id.\n"
            "Output JSON with hookSpecificOutput containing decision to allow or deny.\n"
            "Exit code 0 - use hook decision if provided\n"
            "Other exit codes - show stderr to user only"
        ),
        "field_to_match": "tool_name",
    },
    "PermissionDenied": {
        "summary": "After permission is denied",
        "description": (
            "Input to command is JSON with tool_name, tool_input, tool_use_id, and reason.\n"
            'Return {"hookSpecificOutput":{"hookEventName":"PermissionDenied","retry":true}} '
            "to tell the model it may retry."
        ),
        "field_to_match": "tool_name",
    },
    "UserPromptSubmit": {
        "summary": "When the user submits a prompt",
        "description": (
            "Input to command is JSON with original user prompt text.\n"
            "Exit code 0 - stdout shown to model\n"
            "Exit code 2 - block processing and show stderr to user only\n"
            "Other exit codes - show stderr to user only"
        ),
        "field_to_match": None,
    },
    "SessionStart": {
        "summary": "When a new session is started",
        "description": (
            "Input to command is JSON with session start source.\n"
            "Exit code 0 - stdout shown to model\n"
            "Other exit codes - show stderr to user only"
        ),
        "field_to_match": "source",
    },
    "SessionEnd": {
        "summary": "When a session is ending",
        "description": (
            "Input to command is JSON with session end reason.\n"
            "Exit code 0 - command completes successfully\n"
            "Other exit codes - show stderr to user only"
        ),
        "field_to_match": "reason",
    },
    "Stop": {
        "summary": "Right before agent concludes its response",
        "description": (
            "Exit code 0 - stdout/stderr not shown\n"
            "Exit code 2 - show stderr to model and continue conversation\n"
            "Other exit codes - show stderr to user only"
        ),
        "field_to_match": None,
    },
    "SubagentStart": {
        "summary": "When a subagent (Agent tool call) is started",
        "description": (
            "Input to command is JSON with agent_id and agent_type.\n"
            "Exit code 0 - stdout shown to subagent\n"
            "Other exit codes - show stderr to user only"
        ),
        "field_to_match": "agent_type",
    },
    "SubagentStop": {
        "summary": "Right before a subagent concludes its response",
        "description": (
            "Input to command is JSON with agent_id, agent_type, and agent_transcript_path.\n"
            "Exit code 0 - stdout/stderr not shown\n"
            "Exit code 2 - show stderr to subagent and continue\n"
            "Other exit codes - show stderr to user only"
        ),
        "field_to_match": "agent_type",
    },
    "PreCompact": {
        "summary": "Before conversation compaction",
        "description": (
            "Input to command is JSON with compaction details.\n"
            "Exit code 0 - stdout appended as custom compact instructions\n"
            "Exit code 2 - block compaction\n"
            "Other exit codes - show stderr to user only but continue"
        ),
        "field_to_match": "trigger",
    },
    "PostCompact": {
        "summary": "After conversation compaction",
        "description": (
            "Input to command is JSON with compaction details and the summary.\n"
            "Exit code 0 - stdout shown to user\n"
            "Other exit codes - show stderr to user only"
        ),
        "field_to_match": "trigger",
    },
    "Notification": {
        "summary": "When notifications are sent",
        "description": (
            "Input to command is JSON with notification message and type.\n"
            "Exit code 0 - stdout/stderr not shown\n"
            "Other exit codes - show stderr to user only"
        ),
        "field_to_match": "notification_type",
    },
    "StopFailure": {
        "summary": "When the turn ends due to an API error",
        "description": (
            "Fires instead of Stop when an API error ended the turn. "
            "Fire-and-forget — hook output and exit codes are ignored."
        ),
        "field_to_match": "error",
    },
    "TeammateIdle": {
        "summary": "When a teammate is about to go idle",
        "description": (
            "Input to command is JSON with teammate_name and team_name.\n"
            "Exit code 0 - stdout/stderr not shown\n"
            "Exit code 2 - show stderr to teammate and prevent idle\n"
            "Other exit codes - show stderr to user only"
        ),
        "field_to_match": None,
    },
    "TaskCreated": {
        "summary": "When a task is being created",
        "description": (
            "Input to command is JSON with task_id, task_subject, task_description.\n"
            "Exit code 0 - stdout/stderr not shown\n"
            "Exit code 2 - show stderr to model and prevent task creation\n"
            "Other exit codes - show stderr to user only"
        ),
        "field_to_match": None,
    },
    "TaskCompleted": {
        "summary": "When a task is being marked as completed",
        "description": (
            "Input to command is JSON with task_id, task_subject, task_description.\n"
            "Exit code 0 - stdout/stderr not shown\n"
            "Exit code 2 - show stderr to model and prevent task completion\n"
            "Other exit codes - show stderr to user only"
        ),
        "field_to_match": None,
    },
    "WorktreeCreate": {
        "summary": "Create an isolated worktree",
        "description": (
            "Input to command is JSON with name (suggested worktree slug).\n"
            "Stdout should contain the absolute path to the created worktree directory.\n"
            "Exit code 0 - worktree created successfully\n"
            "Other exit codes - worktree creation failed"
        ),
        "field_to_match": None,
    },
    "WorktreeRemove": {
        "summary": "Remove a previously created worktree",
        "description": (
            "Input to command is JSON with worktree_path.\n"
            "Exit code 0 - worktree removed successfully\n"
            "Other exit codes - show stderr to user only"
        ),
        "field_to_match": None,
    },
}


def get_hook_event_metadata(tool_names: List[str] = None) -> Dict[str, Dict[str, Any]]:
    """
    对应 getHookEventMetadata()

    返回所有 hook 事件的元数据（summary + description + 匹配器字段）。
    对于 tool_name 匹配器的事件，填充 tool_names。
    """
    if tool_names is None:
        tool_names = []

    result = {}
    for event, meta in _HOOK_EVENT_METADATA.items():
        result[event] = dict(meta)
        # 为 tool_name 匹配器填充可选值
        if meta.get("field_to_match") == "tool_name" and tool_names:
            result[event]["values"] = list(tool_names)
    return result


# ═══════════════════════════════════════════════════════════════════
# Hook 分组 —— 对应 groupHooksByEventAndMatcher()
# ═══════════════════════════════════════════════════════════════════

def group_hooks_by_event_and_matcher(
    all_hooks: Dict[str, List[Any]],
) -> Dict[str, Dict[str, List[Dict]]]:
    """
    对应 groupHooksByEventAndMatcher()

    将 hooks 按事件 → 匹配器 两级分组。
    返回: { event: { matcher: [hook_config, ...] } }
    """
    grouped: Dict[str, Dict[str, List[Dict]]] = {}

    # 初始化所有已知事件
    for event in _HOOK_EVENT_METADATA:
        grouped[event] = {}

    for event, matchers in all_hooks.items():
        if event not in grouped:
            grouped[event] = {}

        for matcher_config in matchers:
            matcher = matcher_config.get("matcher", "")
            hooks = matcher_config.get("hooks", [])

            if matcher not in grouped[event]:
                grouped[event][matcher] = []

            for hook in hooks:
                grouped[event][matcher].append({
                    "event": event,
                    "config": hook,
                    "matcher": matcher,
                })

    return grouped


def get_sorted_matchers_for_event(
    grouped: Dict[str, Dict[str, List[Dict]]],
    event: str,
) -> List[str]:
    """对应 getSortedMatchersForEvent() —— 获取事件的排序后匹配器列表"""
    matchers = list(grouped.get(event, {}).keys())
    # 空 matcher 排在最后（兜底）
    matchers.sort(key=lambda m: (0 if m else 1, m))
    return matchers


def get_hooks_for_matcher(
    grouped: Dict[str, Dict[str, List[Dict]]],
    event: str,
    matcher: Optional[str],
) -> List[Dict]:
    """对应 getHooksForMatcher() —— 获取特定事件+匹配器的 hook 列表"""
    key = matcher or ""
    return grouped.get(event, {}).get(key, [])


# ═══════════════════════════════════════════════════════════════════
# 配置快照 —— 对应 hooksConfigSnapshot.ts
# ═══════════════════════════════════════════════════════════════════

_initial_hooks_config: Optional[Dict] = None


def capture_hooks_config_snapshot(settings_path: str = "") -> None:
    """
    对应 captureHooksConfigSnapshot()

    在应用启动时捕获 hooks 配置快照。
    从 settings.json 读取 hooks 部分。
    """
    global _initial_hooks_config

    if settings_path and os.path.isfile(settings_path):
        try:
            with open(settings_path, "r", encoding="utf-8") as f:
                settings = json.load(f)
            _initial_hooks_config = settings.get("hooks", {})
        except Exception:
            _initial_hooks_config = {}
    else:
        _initial_hooks_config = {}


def update_hooks_config_snapshot(settings_path: str = "") -> None:
    """
    对应 updateHooksConfigSnapshot()

    当 settings.json 被外部修改后更新快照。
    """
    global _initial_hooks_config
    _initial_hooks_config = None  # 强制下次重新读取
    capture_hooks_config_snapshot(settings_path)


def get_hooks_config_from_snapshot() -> Dict:
    """
    对应 getHooksConfigFromSnapshot()

    获取当前 hooks 配置快照。如果快照不存在则自动创建。
    """
    global _initial_hooks_config
    if _initial_hooks_config is None:
        capture_hooks_config_snapshot()
    return _initial_hooks_config or {}
