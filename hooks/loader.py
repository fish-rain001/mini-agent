"""
Hook 配置加载器 —— 从 settings.json 加载所有 hook 配置
"""

import json
import os
from typing import Dict, List

from .types import HookCommand, HookCommandType, HookEvent, HookMatcher


def load_hook_configs(project_root: str) -> Dict[HookEvent, List[HookMatcher]]:
    """加载 settings.json 中所有 hook 配置"""
    settings_path = os.path.join(project_root, "settings.json")
    result: Dict[HookEvent, List[HookMatcher]] = {}

    if not os.path.isfile(settings_path):
        return result

    try:
        with open(settings_path, "r", encoding="utf-8") as f:
            hooks_config = json.load(f).get("hooks", {})
    except (json.JSONDecodeError, IOError):
        return result

    for event_name, matchers in hooks_config.items():
        try:
            event = HookEvent(event_name)
        except ValueError:
            continue

        parsed = _parse_matchers(matchers)
        if parsed:
            result[event] = parsed

    return result


def _parse_matchers(matchers_config: list) -> List[HookMatcher]:
    result = []
    for entry in matchers_config:
        if not isinstance(entry, dict):
            continue
        matcher = entry.get("matcher", "")
        hooks_raw = entry.get("hooks", [])
        commands = [_parse_command(h) for h in hooks_raw if isinstance(h, dict)]
        result.append(HookMatcher(matcher=matcher, hooks=[c for c in commands if c is not None]))
    return result


def _parse_command(raw: dict) -> HookCommand:
    type_str = raw.get("type", "command")
    try:
        hook_type = HookCommandType(type_str)
    except ValueError:
        hook_type = HookCommandType.COMMAND

    return HookCommand(
        type=hook_type,
        command=raw.get("command", ""),
        shell=raw.get("shell", "bash"),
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
