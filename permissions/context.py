"""
权限检查引擎 —— 严格对应 cc-haha src/utils/permissions/permissions.ts

核心函数对标：
  - check_rule_based_permissions() → checkRuleBasedPermissions() (permissions.ts:1071)
  - has_permissions_to_use_tool()   → hasPermissionsToUseTool()    (permissions.ts:473)

包含 PermissionContext，对应 createPermissionContext() (PermissionContext.ts:96)
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

from .types import (
    HookMatcher,
    HookReason,
    ModeReason,
    OtherReason,
    PermissionAllowDecision,
    PermissionAskDecision,
    PermissionBehavior,
    PermissionDecisionReason,
    PermissionDenyDecision,
    PermissionMode,
    PermissionResult,
    PermissionRule,
    PermissionRuleSource,
    PermissionRuleValue,
    PermissionUpdate,
    PermissionUpdateDestination,
    RuleReason,
    SafetyCheckReason,
    ToolPermissionContext,
)


# ═══════════════════════════════════════════════════════════════════
# 工具白名单 —— 对应 cc-haha 的只读工具列表
# ═══════════════════════════════════════════════════════════════════

_READONLY_TOOLS = {"Read", "Glob", "Grep", "WebSearch", "WebFetch", "TodoWrite", "TaskOutput"}


# ═══════════════════════════════════════════════════════════════════
# check_rule_based_permissions()
# 对应 permissions.ts:1071 checkRuleBasedPermissions
# ═══════════════════════════════════════════════════════════════════

async def check_rule_based_permissions(
    tool_name: str,
    tool_input: Dict[str, Any],
    context: ToolPermissionContext,
) -> Optional[PermissionResult]:
    """
    逐步规则检查 —— 不需要用户交互。

    对应源码的步骤 1a-1g，每一步匹配后立即返回。

    返回 None 表示"规则层面没有意见，交给模式决定"。
    返回 PermissionResult 表示"规则给出了明确命令"。
    """
    content = _extract_rule_content(tool_name, tool_input)

    # ---- 步骤 1a: deny 规则 (permissions.ts step 1a) ----
    deny_result = _check_rules(
        tool_name, content, context.always_deny_rules,
        PermissionBehavior.DENY
    )
    if deny_result is not None:
        return deny_result

    # ---- 步骤 1b: ask 规则 (permissions.ts step 1b) ----
    ask_result = _check_rules(
        tool_name, content, context.always_ask_rules,
        PermissionBehavior.ASK
    )
    if ask_result is not None:
        return ask_result

    # ---- 步骤 1c: 工具安全检查 ----
    #    合并了 deny/ask(immune)/allow/None 四种返回
    #    对应 cc-haha 各工具的 checkPermissions() + content rules + safety check
    safety = _tool_safety_check(tool_name, tool_input)
    if safety is not None:
        return safety

    # 规则没有意见
    return None


# ═══════════════════════════════════════════════════════════════════
# has_permissions_to_use_tool()
# 对应 permissions.ts:473 hasPermissionsToUseTool
# ═══════════════════════════════════════════════════════════════════

async def has_permissions_to_use_tool(
    tool_name: str,
    tool_input: Dict[str, Any],
    context: ToolPermissionContext,
) -> PermissionResult:
    """
    完整权限决策 —— 规则检查 + 模式转换。

    对应源码 hasPermissionsToUseTool() → hasPermissionsToUseToolInner()
    """

    # ---- 先跑规则检查 (对应源码调用 hasPermissionsToUseToolInner) ----
    rule_result = await check_rule_based_permissions(tool_name, tool_input, context)

    if rule_result is not None:
        decision = rule_result
    else:
        # 规则没意见，进入模式 + allow 规则判断
        decision = _apply_mode_and_allow_rules(tool_name, tool_input, context)

    # ---- 模式转换（对应源码 hasPermissionsToUseTool 的后处理） ----

    # 对应源码 bypassPermissions 模式: deny 规则不可绕过, 但 ask → allow
    #    例外: 步骤 1e/1f/1g 标记 bypass_immune 的 ask 必须问用户
    if (
        context.mode == PermissionMode.BYPASS_PERMISSIONS
        and isinstance(decision, PermissionAskDecision)
        and not decision.bypass_immune
    ):
        return PermissionAllowDecision(
            updated_input=tool_input,
            decision_reason=ModeReason(mode=PermissionMode.BYPASS_PERMISSIONS),
        )

    # 对应源码 plan 模式: 非只读工具 ask → deny
    if (
        context.mode == PermissionMode.PLAN
        and isinstance(decision, PermissionAskDecision)
        and tool_name not in _READONLY_TOOLS
    ):
        return PermissionDenyDecision(
            message=f"[plan mode] 拒绝 {tool_name}，plan 模式只允许只读操作",
            decision_reason=ModeReason(mode=PermissionMode.PLAN),
        )

    # 对应源码 dontAsk 模式: ask → deny
    if (
        context.mode == PermissionMode.DONT_ASK
        and isinstance(decision, PermissionAskDecision)
    ):
        return PermissionDenyDecision(
            message=f"[dontAsk mode] 自动拒绝: {decision.message}",
            decision_reason=ModeReason(mode=PermissionMode.DONT_ASK),
        )

    # 对应源码 acceptEdits 模式: ask + 编辑工具 → 重新检查
    if (
        context.mode == PermissionMode.ACCEPT_EDITS
        and isinstance(decision, PermissionAskDecision)
        and tool_name in ("Edit", "Write")
    ):
        recheck = _tool_safety_check(tool_name, tool_input)
        if recheck is None or isinstance(recheck, PermissionAllowDecision):
            return PermissionAllowDecision(
                updated_input=tool_input,
                decision_reason=ModeReason(mode=PermissionMode.ACCEPT_EDITS),
            )

    # 对应源码 shouldAvoidPermissionPrompts (headless/异步代理): ask → deny
    if (
        context.should_avoid_permission_prompts
        and isinstance(decision, PermissionAskDecision)
    ):
        return PermissionDenyDecision(
            message=f"[headless mode] 自动拒绝: {decision.message}",
            decision_reason=OtherReason(reason="headless"),
        )

    return decision


# ═══════════════════════════════════════════════════════════════════
# _apply_mode_and_allow_rules()
# 对应 permissions.ts step 2a-2b-3
# ═══════════════════════════════════════════════════════════════════

def _apply_mode_and_allow_rules(
    tool_name: str,
    tool_input: Dict[str, Any],
    context: ToolPermissionContext,
) -> PermissionResult:
    """模式 override + allow 规则"""

    # ---- 步骤 2a: bypassPermissions 模式 → 强制 allow ----
    if context.mode == PermissionMode.BYPASS_PERMISSIONS:
        return PermissionAllowDecision(
            updated_input=tool_input,
            decision_reason=ModeReason(mode=PermissionMode.BYPASS_PERMISSIONS),
        )

    # ---- 步骤 2a: plan 模式 + 只读工具 → allow ----
    if context.mode == PermissionMode.PLAN and tool_name in _READONLY_TOOLS:
        return PermissionAllowDecision(
            updated_input=tool_input,
            decision_reason=ModeReason(mode=PermissionMode.PLAN),
        )

    # ---- plan 模式 + 写工具 → deny ----
    if context.mode == PermissionMode.PLAN:
        return PermissionDenyDecision(
            message=f"[plan mode] 拒绝 {tool_name}，plan 模式只允许只读操作",
            decision_reason=ModeReason(mode=PermissionMode.PLAN),
        )

    # ---- 步骤 2b: allow 规则 ----
    content = _extract_rule_content(tool_name, tool_input)
    allow_result = _check_rules(
        tool_name, content, context.always_allow_rules,
        PermissionBehavior.ALLOW
    )
    if allow_result is not None:
        return allow_result

    # ---- 步骤 3: 默认 ask ----
    return PermissionAskDecision(
        message=f"是否允许执行 {tool_name}?",
        updated_input=tool_input,
    )


# ═══════════════════════════════════════════════════════════════════
# 规则匹配 —— 对应 permissions.ts 中 checkRule 逻辑
# ═══════════════════════════════════════════════════════════════════

def _check_rules(
    tool_name: str,
    content: Optional[str],
    rules_by_source: Dict[str, List[str]],
    target_behavior: PermissionBehavior,
) -> Optional[PermissionResult]:
    """
    遍历所有来源的规则，检查是否匹配。

    rules_by_source 格式: { "userSettings": ["Bash", "Bash:npm test"], ... }

    匹配逻辑：
      "Bash"           → 匹配所有 Bash 调用
      "Bash:npm test"  → 只匹配 Bash 执行 npm test
      "Edit:*"         → 匹配所有 Edit 调用
    """
    for source, rules in rules_by_source.items():
        for rule_str in rules:
            if _rule_matches(rule_str, tool_name, content):
                # 确定来源枚举
                try:
                    rule_source = PermissionRuleSource(source)
                except ValueError:
                    rule_source = PermissionRuleSource.SESSION

                rule = PermissionRule(
                    source=rule_source,
                    rule_behavior=target_behavior,
                    rule_value=PermissionRuleValue(
                        tool_name=tool_name,
                        rule_content=content,
                    ),
                )

                if target_behavior == PermissionBehavior.ALLOW:
                    return PermissionAllowDecision(
                        updated_input=None,
                        decision_reason=RuleReason(rule=rule),
                    )
                elif target_behavior == PermissionBehavior.DENY:
                    return PermissionDenyDecision(
                        message=f"被规则拒绝: {source} → {rule_str}",
                        decision_reason=RuleReason(rule=rule),
                    )
                elif target_behavior == PermissionBehavior.ASK:
                    return PermissionAskDecision(
                        message=f"需要确认: {tool_name}",
                        decision_reason=RuleReason(rule=rule),
                    )

    return None


def _rule_matches(rule_str: str, tool_name: str, content: Optional[str]) -> bool:
    """
    判断一条规则字符串是否匹配当前工具调用。

    rule_str 格式: "ToolName" 或 "ToolName:content"
    例如:
      "Bash"          → 匹配所有 Bash
      "Bash:npm test" → 匹配 Bash 且输入中的 command 包含 "npm test"
      "Edit"          → 匹配所有 Edit
    """
    if ":" in rule_str:
        rule_tool, rule_content = rule_str.split(":", 1)
        rule_tool = rule_tool.strip()
        rule_content = rule_content.strip()

        if rule_tool != tool_name:
            return False

        if rule_content == "*":
            return True

        if content is not None:
            return rule_content.lower() in content.lower()

        return False
    else:
        return rule_str.strip() == tool_name


def _extract_rule_content(tool_name: str, tool_input: Dict[str, Any]) -> Optional[str]:
    """从工具输入中提取用于规则匹配的内容字符串"""
    if tool_name == "Bash":
        return tool_input.get("command", "")
    elif tool_name in ("Edit", "Write", "Read"):
        return tool_input.get("file_path", "")
    return ""


# ═══════════════════════════════════════════════════════════════════
# 工具安全检查 —— 对应各工具 checkPermissions() + 内容风险 + 敏感路径
# ═══════════════════════════════════════════════════════════════════

def _tool_safety_check(tool_name: str, tool_input: Dict[str, Any]) -> Optional[PermissionResult]:
    """
    工具内置安全检查 —— 合并了原 1c-1g 的所有逻辑。

    对应 cc-haha 中每个工具自己的 checkPermissions() 方法:
      - BashTool.checkPermissions()
      - FileEditTool.checkPermissions()
      - FileWriteTool.checkPermissions()

    返回:
      - PermissionDenyDecision  → 工具拒绝（对应步骤 1d）
      - PermissionAskDecision   → 危险操作，必须确认（bypass_immune=True）
      - PermissionAllowDecision → 工具确认安全
      - None → 工具没有意见
    """

    # =================================================================
    # Bash 安全检查
    # =================================================================
    if tool_name == "Bash":
        command = tool_input.get("command", "").strip()

        # 优先级: deny > immune ask > allow
        # 所以 deny 和危险模式检查在先，只读白名单在后

        # -- 极度危险命令 → 工具直接拒绝 --
        extremely_dangerous = ("mkfs", "dd if=/dev/zero", ":(){ :|:& };:")
        if any(command.startswith(p) for p in extremely_dangerous):
            return PermissionDenyDecision(
                message=f"Bash 工具拒绝执行: {command[:80]}",
                decision_reason=SafetyCheckReason(reason="极度危险命令"),
            )

        # -- 危险前缀 → 必须确认 --
        dangerous_prefixes = ("sudo", "chmod 777", "rm -rf /")
        if any(command.startswith(p) for p in dangerous_prefixes):
            return PermissionAskDecision(
                message=f"危险命令: {command[:80]}",
                decision_reason=SafetyCheckReason(reason="危险命令前缀"),
                bypass_immune=True,
            )

        # -- 管道到特权执行 → 必须确认 --
        if "| bash" in command or "| sh" in command or "| sudo" in command:
            return PermissionAskDecision(
                message=f"管道到特权执行: {command[:80]}",
                decision_reason=SafetyCheckReason(reason="管道到特权执行"),
                bypass_immune=True,
            )

        # -- 下载并管道执行 → 必须确认 --
        if ("curl" in command or "wget" in command) and ("|" in command):
            return PermissionAskDecision(
                message=f"下载并管道执行: {command[:80]}",
                decision_reason=SafetyCheckReason(reason="下载并管道执行"),
                bypass_immune=True,
            )

        # -- 输出重定向 → 必须确认 --
        if ">" in command or ">>" in command:
            return PermissionAskDecision(
                message=f"命令包含输出重定向: {command[:80]}",
                decision_reason=SafetyCheckReason(reason="输出重定向"),
                bypass_immune=True,
            )

        # -- 只读命令白名单（最后检查，因为优先级最低） --
        readonly_prefixes = (
            "ls", "dir", "cat", "echo", "pwd", "whoami",
            "git status", "git diff", "git log", "git branch",
            "which", "type", "where",
        )
        if any(command.startswith(p) for p in readonly_prefixes):
            return PermissionAllowDecision(
                updated_input=tool_input,
                decision_reason=SafetyCheckReason(reason="只读命令"),
            )

        return None

    # =================================================================
    # Write / Edit 安全检查
    # =================================================================
    if tool_name in ("Write", "Edit"):
        file_path = tool_input.get("file_path", "")

        # 敏感路径和文件
        sensitive = (
            ".git/", ".gitconfig",
            ".claude/",
            ".env", ".env.local", ".env.production",
            "settings.json", "package-lock.json",
            "id_rsa", "id_ed25519", "known_hosts",
            ".bashrc", ".zshrc", ".profile", "bash_profile", "fish.config",
        )
        if any(p in file_path for p in sensitive):
            return PermissionAskDecision(
                message=f"敏感文件: {file_path}",
                decision_reason=SafetyCheckReason(reason="敏感文件路径"),
                bypass_immune=True,
            )

        return None

    # =================================================================
    # Read 始终安全
    # =================================================================
    if tool_name == "Read":
        return PermissionAllowDecision(
            updated_input=tool_input,
            decision_reason=SafetyCheckReason(reason="只读操作"),
        )

    return None


# ═══════════════════════════════════════════════════════════════════
# PermissionContext —— 对应 PermissionContext.ts createPermissionContext()
# ═══════════════════════════════════════════════════════════════════

class PermissionContext:
    """
    权限检查上下文 —— 对应 PermissionContext.ts 的 ctx 对象。

    封装：
      - has_permissions_to_use_tool() 调用
      - runHooks(): 执行 PermissionRequest hooks
      - buildAllow() / buildDeny(): 构造决策结果
      - persistPermissions(): 持久化用户的选择
    """

    def __init__(
        self,
        tool_permission_context: ToolPermissionContext,
        hook_matchers: Optional[List[HookMatcher]] = None,
        working_dir: str = ".",
        settings_path: str = "",
        api_config: Optional[Dict[str, str]] = None,
    ):
        self.tpc = tool_permission_context
        self.hook_matchers = hook_matchers or []
        self.working_dir = working_dir
        self.settings_path = settings_path
        self.api_config = api_config or {}

        # 记录决策历史
        self.decisions: List[Dict[str, Any]] = []

    # ---- 对应 hasPermissionsToUseTool 的入口 ----

    async def check_permission(
        self,
        tool_name: str,
        tool_input: Dict[str, Any],
    ) -> PermissionResult:
        """完整的权限检查流程"""
        return await has_permissions_to_use_tool(
            tool_name=tool_name,
            tool_input=tool_input,
            context=self.tpc,
        )

    # ---- 对应 runHooks() (PermissionContext.ts:216-262) ----

    async def run_hooks(
        self,
        tool_name: str,
        tool_input: Dict[str, Any],
        permission_mode: Optional[str] = None,
        suggestions: Optional[List[Dict[str, Any]]] = None,
    ) -> Optional[PermissionResult]:
        """
        对应 PermissionContext.runHooks()。

        执行匹配当前工具的 PermissionRequest hooks。
        返回第一个 hook 的有效决策。如果没有 hook 返回决策，返回 None。
        """
        from hooks import HookEvent, HookInput, execute_hooks

        hook_input = HookInput(
            hook_event_name=HookEvent.PERMISSION_REQUEST.value,
            cwd=self.working_dir,
            permission_mode=permission_mode or self.tpc.mode.value,
            tool_name=tool_name,
            tool_input=tool_input,
        )

        async for hook_result in execute_hooks(
            HookEvent.PERMISSION_REQUEST, hook_input, self.hook_matchers,
            match_query=tool_name, working_dir=self.working_dir,
            api_config=self.api_config if self.api_config else None,
        ):
            if hook_result.output and hook_result.output.decision:
                d = hook_result.output.decision
            else:
                continue

            if d.behavior == "allow":
                return await self._handle_hook_allow(
                    tool_name=tool_name,
                    updated_input=d.updated_input or tool_input,
                    updated_permissions=d.updated_permissions,
                )
            elif d.behavior == "deny":
                self._log_decision({
                    "decision": "reject",
                    "source": {"type": "hook"},
                })
                return PermissionDenyDecision(
                    message=d.message or "被 hook 拒绝",
                    decision_reason=HookReason(
                        hook_name="PermissionRequest",
                        reason=d.message,
                    ),
                )

        return None

    # ---- 对应 handleHookAllow() (PermissionContext.ts:243-262) ----

    async def _handle_hook_allow(
        self,
        tool_name: str,
        updated_input: Dict[str, Any],
        updated_permissions: List[Dict[str, Any]],
    ) -> PermissionResult:
        """对应 handleHookAllow —— 处理 hook 的 allow 决策"""
        # 如果 hook 返回了权限更新建议，持久化
        if updated_permissions:
            self.persist_permissions(updated_permissions)

        self._log_decision({
            "decision": "approve",
            "source": {"type": "hook", "permanent": bool(updated_permissions)},
        })

        return PermissionAllowDecision(
            updated_input=updated_input,
            decision_reason=HookReason(hook_name="PermissionRequest"),
        )

    # ---- 对应 buildAllow() / buildDeny() (PermissionContext.ts:264-305) ----

    def build_allow(
        self,
        updated_input: Dict[str, Any],
        decision_reason: Optional[PermissionDecisionReason] = None,
    ) -> PermissionAllowDecision:
        """对应 buildAllow()"""
        return PermissionAllowDecision(
            updated_input=updated_input,
            decision_reason=decision_reason or OtherReason(reason="user"),
        )

    def build_deny(
        self,
        message: str,
        decision_reason: Optional[PermissionDecisionReason] = None,
    ) -> PermissionDenyDecision:
        """对应 buildDeny()"""
        return PermissionDenyDecision(
            message=message,
            decision_reason=decision_reason or OtherReason(reason="user"),
        )

    # ---- 对应 persistPermissions() → 写 settings.json 文件 ----

    def persist_permissions(self, rule_str: str, behavior: str = "allow") -> None:
        """
        将用户选择的"永久"规则写入 settings.json 文件。

        对应 cc-haha 中 persistPermissionUpdates() 写入 settings.json 的逻辑。
        """
        if not self.settings_path or not os.path.exists(self.settings_path):
            # 没有 settings.json 路径，回退到内存
            return self._persist_to_memory(rule_str, behavior)

        import json

        # 读取当前文件
        with open(self.settings_path, "r", encoding="utf-8") as f:
            settings = json.load(f)

        # 导航到 permissions.rules.{behavior}
        perm = settings.setdefault("permissions", {})
        rules = perm.setdefault("rules", {})
        rule_list = rules.setdefault(behavior, [])

        # 追加规则（不重复）
        if rule_str not in rule_list:
            rule_list.append(rule_str)

        # 写回文件
        with open(self.settings_path, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2, ensure_ascii=False)

        # 同步更新内存中的规则
        session_rules = self.tpc.always_allow_rules.setdefault("projectSettings", [])
        if rule_str not in session_rules:
            session_rules.append(rule_str)

    def _persist_to_memory(self, rule_str: str, behavior: str = "allow") -> None:
        """settings.json 不存在时的内存回退"""
        if behavior == "allow":
            target = self.tpc.always_allow_rules
        elif behavior == "deny":
            target = self.tpc.always_deny_rules
        else:
            target = self.tpc.always_ask_rules
        session_rules = target.setdefault("session", [])
        if rule_str not in session_rules:
            session_rules.append(rule_str)

    # ---- 对应 logDecision() (PermissionContext.ts:113-147) ----

    def _log_decision(self, args: Dict[str, Any]) -> None:
        self.decisions.append(args)
