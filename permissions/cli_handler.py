"""
CLI 交互式权限处理 —— 对应 cc-haha interactiveHandler.ts。

简化为终端 I/O 版本：
  1. 打印权限请求描述
  2. 等待用户输入
  3. 解析用户回复 → PermissionDecision

对应源码 adapters/common/permission.ts 的解析逻辑。
"""

from __future__ import annotations

import asyncio
import sys
from typing import Any, Dict, List, Optional

from .types import (
    PermissionAllowDecision,
    PermissionAskDecision,
    PermissionBehavior,
    PermissionDenyDecision,
    PermissionResult,
    PermissionRuleValue,
    PermissionUpdate,
    PermissionUpdateDestination,
    OtherReason,
)


async def handle_interactive_permission(
    ask_decision: PermissionAskDecision,
    tool_name: str,
    tool_input: Dict[str, Any],
    permission_context,  # PermissionContext
) -> PermissionResult:
    """
    对应 interactiveHandler.handleInteractivePermission()。

    向用户展示权限请求，等待用户决定。

    流程：
      1. 打印工具名和操作描述
      2. 打印选项：1-允许一次  2-永久允许  3-拒绝
      3. 等待用户输入
      4. 解析 → 返回 PermissionDecision
    """
    # ---- 显示权限请求 ----
    _print_permission_request(ask_decision, tool_name, tool_input)

    # ---- 等待用户输入 ----
    user_input = await _read_user_input()

    # ---- 解析用户回复 ----
    decision = parse_permission_command(user_input)

    if decision is None:
        # 无法解析，默认拒绝
        return PermissionDenyDecision(
            message=f"无法识别的回复: '{user_input}'，已拒绝",
            decision_reason=OtherReason(reason="user_input_unrecognized"),
        )

    if "requestId" in decision:
        return _dispatch_decision(decision, tool_name, tool_input, permission_context)

    return PermissionDenyDecision(
        message="无法解析权限决策",
        decision_reason=OtherReason(reason="parse_error"),
    )


# ═══════════════════════════════════════════════════════════════════
# 显示权限请求
# ═══════════════════════════════════════════════════════════════════

def _print_permission_request(
    ask_decision: PermissionAskDecision,
    tool_name: str,
    tool_input: Dict[str, Any],
) -> None:
    """打印权限请求到终端"""
    print("\n" + "=" * 60)
    print(f"  🔒 权限请求: {tool_name}")
    print("=" * 60)

    # 显示操作描述
    if ask_decision.message:
        print(f"  {ask_decision.message}")

    # 显示工具输入摘要
    _print_input_summary(tool_name, tool_input)

    print("")
    print("  回复:")
    print("    1 / y / allow       → 允许一次")
    print("    2 / always           → 永久允许（本次会话有效）")
    print("    3 / n / deny         → 拒绝")
    print("=" * 60)
    print("", end="", flush=True)


def _print_input_summary(tool_name: str, tool_input: Dict[str, Any]) -> None:
    """打印工具输入的关键信息"""
    if tool_name == "Bash":
        cmd = tool_input.get("command", "")
        print(f"  💻 命令: {cmd[:120]}")
    elif tool_name in ("Write", "Edit"):
        file_path = tool_input.get("file_path", "")
        print(f"  📄 文件: {file_path}")
    elif tool_name == "Read":
        file_path = tool_input.get("file_path", "")
        print(f"  📖 读取: {file_path}")
    elif tool_name == "Agent":
        desc = tool_input.get("description", "")
        print(f"  🤖 子Agent: {desc[:120]}")


# ═══════════════════════════════════════════════════════════════════
# 用户输入读取
# ═══════════════════════════════════════════════════════════════════

async def _read_user_input() -> str:
    """异步读取一行用户输入"""
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, sys.stdin.readline)


# ═══════════════════════════════════════════════════════════════════
# 用户回复解析 —— 对应 parsePermissionCommand() (permission.ts:13-41)
# ═══════════════════════════════════════════════════════════════════

def parse_permission_command(text: str) -> Optional[Dict[str, Any]]:
    """
    对应 parsePermissionCommand()。

    支持:
      数字:   1, 2, 3
      英文:   allow, always, deny, y, yes, n, no
      中文:   允许, 永久允许, 拒绝
      命令:   /allow <id>, /always <id>, /deny <id>
    """
    trimmed = text.strip()

    # ---- /allow /always /deny 命令格式 ----
    match = __import__('re').match(r'^/(allow|always|allow-always|deny)\s+(\S+)', trimmed, __import__('re').IGNORECASE)
    if match:
        action = match.group(1).lower()
        request_id = match.group(2)
        if action in ("deny",):
            return {"requestId": request_id, "allowed": False}
        if action in ("always", "allow-always"):
            return {"requestId": request_id, "allowed": True, "rule": "always"}
        return {"requestId": request_id, "allowed": True}

    # ---- 快捷回复 ----
    shortcut = trimmed.lower()

    # 允许一次
    if shortcut in ("1", "/1", "allow", "/allow", "y", "yes",
                     "允许", "允许一次", "同意", "批准"):
        return {"allowed": True}

    # 永久允许
    if shortcut in ("2", "/2", "always", "/always",
                     "allow-always", "/allow-always",
                     "永久允许", "一直允许"):
        return {"allowed": True, "rule": "always"}

    # 拒绝
    if shortcut in ("3", "/3", "deny", "/deny", "n", "no",
                     "拒绝", "不允许", "否"):
        return {"allowed": False}

    return None


# ═══════════════════════════════════════════════════════════════════
# 决策分发
# ═══════════════════════════════════════════════════════════════════

def _dispatch_decision(
    decision: Dict[str, Any],
    tool_name: str,
    tool_input: Dict[str, Any],
    permission_context,
) -> PermissionResult:
    """根据解析结果构建 PermissionDecision"""

    allowed = decision.get("allowed", False)
    rule = decision.get("rule")  # "always" 或 None

    if not allowed:
        # 用户拒绝
        permission_context._log_decision({
            "decision": "reject",
            "source": {"type": "user_reject", "hasFeedback": False},
        })
        return PermissionDenyDecision(
            message="用户拒绝",
            decision_reason=OtherReason(reason="user_deny"),
        )

    # 用户允许
    if rule == "always":
        # 永久允许 → 写一条规则到 settings.json
        rule_str = tool_name
        content = _extract_command_content(tool_name, tool_input)
        if content:
            rule_str = f"{tool_name}:{content}"

        # 写文件持久化
        permission_context.persist_permissions(rule_str, behavior="allow")

        permission_context._log_decision({
            "decision": "approve",
            "source": {"type": "user", "permanent": True},
        })
    else:
        permission_context._log_decision({
            "decision": "approve",
            "source": {"type": "user", "permanent": False},
        })

    return PermissionAllowDecision(
        updated_input=tool_input,
        decision_reason=OtherReason(reason="user_allow"),
    )


def _extract_command_content(tool_name: str, tool_input: Dict[str, Any]) -> Optional[str]:
    """提取规则的内容部分"""
    if tool_name == "Bash":
        cmd = tool_input.get("command", "").strip()
        # 取第一个词作为规则内容
        parts = cmd.split()
        return parts[0] if parts else None
    return None
