"""
权限系统类型定义 —— 严格对应 cc-haha src/types/permissions.ts。

每个类型都标注了对应的源码类型名。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Union

# ═══════════════════════════════════════════════════════════════════
# PermissionBehavior —— 对应 PermissionBehavior (permissions.ts:44)
# ═══════════════════════════════════════════════════════════════════


class PermissionBehavior(str, Enum):
    """三个基本权限动作 —— 对应 TS 的 'allow' | 'deny' | 'ask'"""
    ALLOW = "allow"
    DENY = "deny"
    ASK = "ask"


# ═══════════════════════════════════════════════════════════════════
# PermissionMode —— 对应 PermissionMode (permissions.ts:24-36)
# ═══════════════════════════════════════════════════════════════════

class PermissionMode(str, Enum):
    """用户选择的权限策略"""
    DEFAULT = "default"
    ACCEPT_EDITS = "acceptEdits"
    BYPASS_PERMISSIONS = "bypassPermissions"
    PLAN = "plan"
    DONT_ASK = "dontAsk"


# ═══════════════════════════════════════════════════════════════════
# PermissionRuleSource —— 对应 PermissionRuleSource (permissions.ts:54-62)
# ═══════════════════════════════════════════════════════════════════

class PermissionRuleSource(str, Enum):
    """规则来源 —— 决定优先级和持久化位置"""
    USER_SETTINGS = "userSettings"
    PROJECT_SETTINGS = "projectSettings"
    LOCAL_SETTINGS = "localSettings"
    CLI_ARG = "cliArg"
    SESSION = "session"


# ═══════════════════════════════════════════════════════════════════
# PermissionRuleValue —— 对应 PermissionRuleValue (permissions.ts:67-70)
# ═══════════════════════════════════════════════════════════════════

@dataclass
class PermissionRuleValue:
    """一条规则的匹配条件"""
    tool_name: str                          # 工具名，如 "Bash"
    rule_content: Optional[str] = None      # 可选的命令/路径内容，如 "npm test"


# ═══════════════════════════════════════════════════════════════════
# PermissionRule —— 对应 PermissionRule (permissions.ts:75-79)
# ═══════════════════════════════════════════════════════════════════

@dataclass
class PermissionRule:
    """完整的一条权限规则"""
    source: PermissionRuleSource
    rule_behavior: PermissionBehavior
    rule_value: PermissionRuleValue


# ═══════════════════════════════════════════════════════════════════
# PermissionDecisionReason —— 对应 PermissionDecisionReason (permissions.ts:271-324)
# ═══════════════════════════════════════════════════════════════════

@dataclass
class RuleReason:
    type: str = "rule"
    rule: Optional[PermissionRule] = None

@dataclass
class ModeReason:
    type: str = "mode"
    mode: Optional[PermissionMode] = None

@dataclass
class HookReason:
    type: str = "hook"
    hook_name: str = "PermissionRequest"
    reason: Optional[str] = None

@dataclass
class SafetyCheckReason:
    type: str = "safetyCheck"
    reason: str = ""

@dataclass
class OtherReason:
    type: str = "other"
    reason: str = ""


PermissionDecisionReason = Union[RuleReason, ModeReason, HookReason, SafetyCheckReason, OtherReason]


# ═══════════════════════════════════════════════════════════════════
# PermissionDecision —— 对应 PermissionDecision (permissions.ts:241-246)
# ═══════════════════════════════════════════════════════════════════


@dataclass
class PermissionAllowDecision:
    """对应 PermissionAllowDecision (permissions.ts:174-184)"""
    behavior: str = "allow"
    updated_input: Optional[Dict[str, Any]] = None
    decision_reason: Optional[PermissionDecisionReason] = None
    tool_use_id: Optional[str] = None


@dataclass
class PermissionAskDecision:
    """对应 PermissionAskDecision (permissions.ts:199-226)"""
    behavior: str = "ask"
    message: str = ""
    updated_input: Optional[Dict[str, Any]] = None
    decision_reason: Optional[PermissionDecisionReason] = None
    suggestions: Optional[List[PermissionUpdate]] = None
    bypass_immune: bool = False  # 对应步骤 1e/1f/1g: 即使 bypassPermissions 模式也必须问用户


@dataclass
class PermissionDenyDecision:
    """对应 PermissionDenyDecision (permissions.ts:231-237)"""
    behavior: str = "deny"
    message: str = ""
    decision_reason: Optional[PermissionDecisionReason] = None
    tool_use_id: Optional[str] = None


# ═══════════════════════════════════════════════════════════════════
# PermissionResult —— 对应 PermissionResult (permissions.ts:251-266)
# ═══════════════════════════════════════════════════════════════════

@dataclass
class PermissionPassthroughResult:
    """对应 permission.ts 中的 passthrough 行为"""
    behavior: str = "passthrough"
    message: str = ""
    decision_reason: Optional[PermissionDecisionReason] = None
    suggestions: Optional[List[PermissionUpdate]] = None


PermissionDecision = Union[PermissionAllowDecision, PermissionAskDecision, PermissionDenyDecision]
PermissionResult = Union[PermissionAllowDecision, PermissionAskDecision, PermissionDenyDecision, PermissionPassthroughResult]


# ═══════════════════════════════════════════════════════════════════
# PermissionUpdate —— 对应 PermissionUpdate (permissions.ts:98-131)
# ═══════════════════════════════════════════════════════════════════

class PermissionUpdateDestination(str, Enum):
    USER_SETTINGS = "userSettings"
    PROJECT_SETTINGS = "projectSettings"
    LOCAL_SETTINGS = "localSettings"
    SESSION = "session"
    CLI_ARG = "cliArg"


@dataclass
class AddRulesUpdate:
    type: str = "addRules"
    destination: PermissionUpdateDestination = PermissionUpdateDestination.SESSION
    rules: List[PermissionRuleValue] = field(default_factory=list)
    behavior: PermissionBehavior = PermissionBehavior.ALLOW


PermissionUpdate = AddRulesUpdate  # 简化版，只实现 addRules


# ═══════════════════════════════════════════════════════════════════
# ToolPermissionContext —— 对应 ToolPermissionContext (permissions.ts:427-441)
# ═══════════════════════════════════════════════════════════════════

@dataclass
class ToolPermissionContext:
    """权限检查的运行时配置快照"""
    mode: PermissionMode = PermissionMode.DEFAULT
    additional_working_directories: Dict[str, str] = field(default_factory=dict)
    always_allow_rules: Dict[str, List[str]] = field(default_factory=dict)
    always_deny_rules: Dict[str, List[str]] = field(default_factory=dict)
    always_ask_rules: Dict[str, List[str]] = field(default_factory=dict)
    is_bypass_permissions_mode_available: bool = True
    should_avoid_permission_prompts: bool = False


# ═══════════════════════════════════════════════════════════════════
# Hook 相关类型 —— 对应 cc-haha hooks.ts + schemas/hooks.ts
# ═══════════════════════════════════════════════════════════════════

class HookType(str, Enum):
    """对应 cc-haha HookCommand 的 type 字段"""
    COMMAND = "command"     # shell 命令
    PROMPT = "prompt"       # LLM 评估
    AGENT = "agent"         # 子 Agent
    HTTP = "http"           # HTTP POST


@dataclass
class HookCommand:
    """一条具体的 hook 指令 —— 对应 cc-haha HookCommand"""
    type: HookType = HookType.COMMAND
    command: str = ""                       # command 类型：shell 命令
    prompt: str = ""                        # prompt/agent 类型：提示词
    url: str = ""                           # http 类型：URL
    timeout: int = 30                       # 超时秒数（cc-haha 用秒）
    if_condition: Optional[str] = None      # 条件过滤，如 "Bash(git push*)"
    async_mode: bool = False                # 是否后台运行不阻塞
    status_message: str = ""                # 执行时显示的提示文字
    once: bool = False                      # 跑一次就删除
    model: Optional[str] = None             # prompt/agent 类型：指定模型
    headers: Dict[str, str] = field(default_factory=dict)  # http 类型：自定义头


@dataclass
class HookMatcher:
    """一组 hook 指令 + 匹配条件 —— 对应 cc-haha HookMatcher"""
    matcher: str = ""                       # 匹配工具名，"Bash"、"Write|Edit"、"" 匹配所有
    hooks: List[HookCommand] = field(default_factory=list)


@dataclass
class HookInput:
    """传给 hook 脚本的 JSON 输入 —— 对应 PermissionRequestHookInput"""
    hook_event_name: str = "PermissionRequest"
    session_id: str = ""
    transcript_path: str = ""
    cwd: str = ""
    permission_mode: Optional[str] = None
    tool_name: str = ""
    tool_input: Dict[str, Any] = field(default_factory=dict)
    permission_suggestions: Optional[List[Dict[str, Any]]] = None


@dataclass
class HookResult:
    """hook 的返回结果 —— 对应 cc-haha hookSpecificOutput.decision"""
    behavior: str = ""                      # "allow" | "deny" | ""
    message: str = ""                       # 拒绝时的原因
    updated_input: Optional[Dict[str, Any]] = None
    updated_permissions: List[Dict[str, Any]] = field(default_factory=list)
    interrupt: bool = False                 # deny 时是否中断 LLM
