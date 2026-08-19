"""
Hook 类型定义 —— 对应 cc-haha src/entrypoints/sdk/coreTypes.ts + src/schemas/hooks.ts

完整移植所有 27 个 HookEvent、4 种 HookCommand 类型、Hook 输入/输出格式。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


# ═══════════════════════════════════════════════════════════════════
# HookEvent —— 对应 cc-haha HOOK_EVENTS (coreTypes.ts:25-53)
# ═══════════════════════════════════════════════════════════════════

class HookEvent(str, Enum):
    """所有 hook 事件 —— 对应 cc-haha HOOK_EVENTS"""
    PRE_TOOL_USE = "PreToolUse"              # 工具执行前
    POST_TOOL_USE = "PostToolUse"            # 工具执行成功后
    POST_TOOL_USE_FAILURE = "PostToolUseFailure"  # 工具执行失败后
    NOTIFICATION = "Notification"            # 发送通知时
    USER_PROMPT_SUBMIT = "UserPromptSubmit"  # 用户提交消息时
    SESSION_START = "SessionStart"           # 会话开始时
    SESSION_END = "SessionEnd"              # 会话结束时
    STOP = "Stop"                            # Agent 停止响应时
    STOP_FAILURE = "StopFailure"            # 因 API 错误轮次结束时
    SUBAGENT_START = "SubagentStart"         # 子 Agent 开始时
    SUBAGENT_STOP = "SubagentStop"           # 子 Agent 停止时
    PRE_COMPACT = "PreCompact"              # 上下文压缩前
    POST_COMPACT = "PostCompact"            # 上下文压缩后
    PERMISSION_REQUEST = "PermissionRequest"  # 权限弹窗前
    PERMISSION_DENIED = "PermissionDenied"   # 权限被拒绝后
    SETUP = "Setup"                          # 仓库设置期间
    TEAMMATE_IDLE = "TeammateIdle"           # 队友即将空闲时
    TASK_CREATED = "TaskCreated"            # 创建任务时
    TASK_COMPLETED = "TaskCompleted"         # 任务完成时
    ELICITATION = "Elicitation"             # MCP 需要用户输入时
    ELICITATION_RESULT = "ElicitationResult"  # 用户响应 MCP 引导后
    CONFIG_CHANGE = "ConfigChange"           # 配置更改时
    WORKTREE_CREATE = "WorktreeCreate"       # 创建工作树时
    WORKTREE_REMOVE = "WorktreeRemove"       # 移除工作树时
    INSTRUCTIONS_LOADED = "InstructionsLoaded"  # 加载指令文件时
    CWD_CHANGED = "CwdChanged"              # 工作目录更改后
    FILE_CHANGED = "FileChanged"            # 监控的文件更改时


# mini-agent 当前实际会触发的 hook 事件
ACTIVE_HOOK_EVENTS = {
    HookEvent.PRE_TOOL_USE,
    HookEvent.POST_TOOL_USE,
    HookEvent.POST_TOOL_USE_FAILURE,
    HookEvent.USER_PROMPT_SUBMIT,
    HookEvent.SESSION_START,
    HookEvent.SESSION_END,
    HookEvent.STOP,
    HookEvent.PRE_COMPACT,
    HookEvent.PERMISSION_REQUEST,
    HookEvent.PERMISSION_DENIED,
    HookEvent.SUBAGENT_START,
    HookEvent.SUBAGENT_STOP,
    HookEvent.TASK_CREATED,
    HookEvent.TASK_COMPLETED,
}


# ═══════════════════════════════════════════════════════════════════
# HookCommand —— 对应 cc-haha HookCommand (hooks.ts:176-189)
# ═══════════════════════════════════════════════════════════════════

class HookCommandType(str, Enum):
    COMMAND = "command"   # shell 命令
    PROMPT = "prompt"     # LLM 评估
    AGENT = "agent"       # 子 Agent
    HTTP = "http"         # HTTP POST


@dataclass
class HookCommand:
    """一条 hook 指令 —— 对应 cc-haha HookCommand 的四种类型"""
    type: HookCommandType = HookCommandType.COMMAND

    # command 类型
    command: str = ""                       # shell 命令
    shell: str = "bash"                     # shell 解释器

    # prompt / agent 类型
    prompt: str = ""                        # 提示词，$ARGUMENTS 占位符

    # http 类型
    url: str = ""                           # POST URL
    headers: Dict[str, str] = field(default_factory=dict)

    # 通用字段
    timeout: int = 30                       # 超时秒数
    if_condition: Optional[str] = None      # 条件过滤 "Bash(git *)"
    async_mode: bool = False                # 后台运行不阻塞
    status_message: str = ""                # 执行时显示的文字
    once: bool = False                      # 跑一次后移除
    model: Optional[str] = None             # prompt/agent 类型：指定模型


@dataclass
class HookMatcher:
    """一组 hook 指令 + 匹配条件 —— 对应 cc-haha HookMatcher"""
    matcher: str = ""                       # 匹配模式 "Bash"、"Write|Edit"、"" 匹配所有
    hooks: List[HookCommand] = field(default_factory=list)


# ═══════════════════════════════════════════════════════════════════
# Hook 输入/输出 —— 对应 cc-haha coreSchemas.ts
# ═══════════════════════════════════════════════════════════════════

@dataclass
class HookInput:
    """传给 hook 的 JSON 输入 —— 对应 cc-haha BaseHookInput + 事件特有字段"""
    hook_event_name: str = ""
    session_id: str = ""
    transcript_path: str = ""
    cwd: str = ""
    permission_mode: Optional[str] = None

    # PreToolUse / PostToolUse / PermissionRequest 特有
    tool_name: str = ""
    tool_input: Dict[str, Any] = field(default_factory=dict)
    tool_use_id: str = ""

    # UserPromptSubmit 特有
    user_prompt: str = ""

    # Stop 特有
    stop_hook_active: bool = False

    # 通用扩展
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class HookDecision:
    """hook 返回的决策 —— 对应 cc-haha hookSpecificOutput.decision"""
    behavior: str = ""                      # "allow" | "deny" | "block" | ""
    message: str = ""
    updated_input: Optional[Dict[str, Any]] = None
    updated_permissions: List[Dict[str, Any]] = field(default_factory=list)
    interrupt: bool = False                 # deny 时是否中断 LLM


@dataclass
class HookOutput:
    """hook 完整输出 —— 对应 cc-haha HookJSONOutput"""
    decision: Optional[HookDecision] = None
    system_message: str = ""                # 展示给用户的警告
    continue_: bool = True                  # false = 阻止后续操作
    stop_reason: str = ""                   # 阻止原因
    suppress_output: bool = False           # 是否隐藏 hook 输出
    hook_specific_output: Dict[str, Any] = field(default_factory=dict)


@dataclass
class HookResult:
    """hook 执行结果 —— 对应 cc-haha AggregatedHookResult"""
    hook_event: Optional[HookEvent] = None
    output: Optional[HookOutput] = None
    permission_behavior: str = ""           # "allow" | "deny" | ""
    updated_input: Optional[Dict[str, Any]] = None
    retry: bool = False
    error: Optional[str] = None
