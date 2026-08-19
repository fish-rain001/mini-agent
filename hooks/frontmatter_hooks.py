"""
Frontmatter Hooks —— 1:1 复刻 cc-haha-main src/utils/hooks/registerFrontmatterHooks.ts

从 SKILL.md 或 Agent 定义的 frontmatter 中注册 hooks。
这些 hooks 在 session/agent 生命周期内有效，结束时自动清理。

核心功能:
  - register_frontmatter_hooks(): 解析 frontmatter 的 hooks 配置并注册为 session hooks
  - 对于 Agent: Stop hook → SubagentStop (子 agent 触发 SubagentStop，不是 Stop)
"""

from typing import Any, Dict, List, Optional

from hooks.session_hooks import add_session_hook

# 所有已知 hook 事件列表（对应 HOOK_EVENTS）
_HOOK_EVENTS = [
    "PreToolUse", "PostToolUse", "PostToolUseFailure",
    "PermissionRequest", "PermissionDenied",
    "UserPromptSubmit",
    "SessionStart", "SessionEnd",
    "Stop", "StopFailure",
    "SubagentStart", "SubagentStop",
    "PreCompact", "PostCompact",
    "Notification",
    "TeammateIdle",
    "TaskCreated", "TaskCompleted",
    "WorktreeCreate", "WorktreeRemove",
    "Elicitation", "ElicitationResult",
    "ConfigChange", "InstructionsLoaded",
    "CwdChanged", "FileChanged",
    "Setup",
]


def register_frontmatter_hooks(
    session_id: str,
    hooks: Dict[str, Any],
    source_name: str = "",
    is_agent: bool = False,
) -> int:
    """
    对应 registerFrontmatterHooks()

    从 frontmatter (agent 或 skill) 注册 hooks 到 session-scoped hooks。
    这些 hooks 在 session/agent 持续期间有效，结束时自动清除。

    Args:
        session_id: Session ID（agent 的 agent ID，skill 的 session ID）
        hooks: frontmatter 中的 hooks 配置，格式为 { event: [{matcher, hooks:[...]}] }
        source_name: 可读的来源名称（如 "agent 'my-agent'"）
        is_agent: 如果为 True，Stop hook 转换为 SubagentStop

    Returns:
        注册的 hook 数量
    """
    if not hooks or not isinstance(hooks, dict):
        return 0

    hook_count = 0

    for event in _HOOK_EVENTS:
        matchers = hooks.get(event)
        if not matchers or not isinstance(matchers, list) or len(matchers) == 0:
            continue

        # 对于 Agent: Stop → SubagentStop
        target_event = event
        if is_agent and event == "Stop":
            target_event = "SubagentStop"

        for matcher_config in matchers:
            if not isinstance(matcher_config, dict):
                continue

            matcher = matcher_config.get("matcher", "")
            hook_list = matcher_config.get("hooks", [])

            if not hook_list or not isinstance(hook_list, list):
                continue

            for hook in hook_list:
                if not isinstance(hook, dict):
                    continue
                add_session_hook(
                    session_id=session_id,
                    event=target_event,
                    matcher=matcher,
                    hook=hook,
                )
                hook_count += 1

    return hook_count


def register_skill_hooks(
    session_id: str,
    skill_frontmatter: Dict[str, Any],
    skill_name: str = "",
) -> int:
    """
    注册 Skill 的 frontmatter hooks。

    SKILL.md 的 frontmatter 可以包含 hooks 字段:
    ```yaml
    hooks:
      PreToolUse:
        - matcher: "Write"
          hooks:
            - type: command
              command: "python check.py"
    ```

    这些 hooks 在 skill 加载时注册，session 结束时自动清除。
    """
    hooks_config = skill_frontmatter.get("hooks")
    if not hooks_config:
        return 0

    return register_frontmatter_hooks(
        session_id=session_id,
        hooks=hooks_config,
        source_name=f"skill '{skill_name}'",
        is_agent=False,
    )


def register_agent_hooks(
    agent_id: str,
    agent_frontmatter: Dict[str, Any],
    agent_name: str = "",
) -> int:
    """
    注册 Agent 的 frontmatter hooks。

    Agent 定义（.claude/agents/*.md）的 frontmatter 可以包含 hooks。
    Agent hooks 的 Stop → SubagentStop 转换自动处理。
    """
    hooks_config = agent_frontmatter.get("hooks")
    if not hooks_config:
        return 0

    return register_frontmatter_hooks(
        session_id=agent_id,
        hooks=hooks_config,
        source_name=f"agent '{agent_name}'",
        is_agent=True,
    )
