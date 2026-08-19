"""
TerminalCaptureTool —— 原创设计

cc-haha-main 中此工具由 feature('TERMINAL_PANEL') 控制（ant-internal stub）。
在 mini-agent 中设计为捕获 BashTool/PowerShellTool 历史输出。

功能:
  - 捕获最近 N 次 shell 执行的 stdout/stderr
  - 支持按命令关键词过滤
  - summary 模式: 命令+退出码+前 200 字符
  - full 模式: 完整输出
"""

import os
from tools.base import Tool, ToolResult


# ---- 全局命令历史记录 ----

_command_history: list = []
_MAX_HISTORY = 100


def record_command(command: str, cwd: str, exit_code: int, stdout: str, stderr: str) -> None:
    """记录一次命令执行"""
    import time
    _command_history.append({
        "command": command,
        "cwd": cwd,
        "exit_code": exit_code,
        "stdout": stdout,
        "stderr": stderr,
        "timestamp": time.time(),
    })
    if len(_command_history) > _MAX_HISTORY:
        _command_history.pop(0)


def get_history() -> list:
    return list(_command_history)


class TerminalCaptureTool(Tool):
    """
    终端输出捕获工具。

    捕获最近执行的 shell 命令的输出，方便 Agent 回顾终端操作结果。
    对应 cc-haha-main 中 feature('TERMINAL_PANEL') 控制的工具。
    """
    name = "TerminalCapture"
    description = (
        "Capture and display recent terminal command outputs. "
        "Use this to review what happened in previous shell (Bash/PowerShell) "
        "executions without re-running commands."
    )
    search_hint = "capture terminal output history"

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "count": {
                    "type": "integer",
                    "description": "Number of recent commands to show (default: 5, max: 20)",
                    "default": 5,
                },
                "filter": {
                    "type": "string",
                    "description": "Filter commands by keyword (case-insensitive)",
                },
                "format": {
                    "type": "string",
                    "enum": ["summary", "full"],
                    "description": (
                        "summary: command + exit code + first 200 chars of output. "
                        "full: complete command output."
                    ),
                    "default": "summary",
                },
            },
        }

    def is_read_only(self, input_data: dict) -> bool:
        return True

    def is_concurrency_safe(self, input_data: dict) -> bool:
        return True

    async def call(self, input_data: dict, context) -> ToolResult:
        count = min(input_data.get("count", 5), 20)
        keyword = input_data.get("filter", "").lower()
        fmt = input_data.get("format", "summary")

        history = get_history()

        # 过滤
        if keyword:
            history = [
                h for h in history
                if keyword in h["command"].lower()
            ]

        # 取最近 N 条
        history = history[-count:]

        if not history:
            return ToolResult(
                content="No terminal history found." + (
                    f" Filter: \"{keyword}\"" if keyword else ""
                ),
            )

        lines = []
        for i, h in enumerate(reversed(history), 1):
            cmd = h["command"]
            cwd = h["cwd"]
            exit_code = h["exit_code"]
            stdout = h.get("stdout", "")
            stderr = h.get("stderr", "")

            combined = stdout
            if stderr:
                combined += f"\n[STDERR]\n{stderr}"

            status = "OK" if exit_code == 0 else f"EXIT {exit_code}"

            if fmt == "summary":
                preview = combined[:200]
                if len(combined) > 200:
                    preview += f"\n... ({len(combined)} total chars)"
                lines.append(
                    f"### [{i}] {cmd}\n"
                    f"- CWD: {cwd}\n"
                    f"- Status: {status}\n\n"
                    f"```\n{preview}\n```\n"
                )
            else:
                lines.append(
                    f"### [{i}] {cmd}\n"
                    f"- CWD: {cwd}\n"
                    f"- Status: {status}\n\n"
                    f"```\n{combined}\n```\n"
                )

        return ToolResult(content="\n---\n".join(lines))
