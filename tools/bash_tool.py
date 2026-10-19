"""Bash 工具 —— 执行 shell 命令"""

import asyncio
import os
import subprocess
import sys
from typing import Optional

from .base import Tool, ToolResult
from .terminal_capture import record_command


class BashTool(Tool):
    name = "Bash"
    description = "Execute a bash command in the working directory. Returns stdout/stderr output."
    search_hint = "shell command execution terminal"

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "The bash command to execute",
                },
                "description": {
                    "type": "string",
                    "description": "Clear, concise description of what this command does",
                },
                "timeout": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 600000,
                    "description": "Optional timeout in milliseconds (max 600000)",
                },
                "working_dir": {
                    "type": "string",
                    "description": "Optional working directory override",
                },
            },
            "required": ["command"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        """检测只读命令（用于自动允许权限）"""
        cmd = input_data.get("command", "").strip()
        read_only_prefixes = (
            "ls ", "cat ", "head ", "tail ", "find ", "grep ", "wc ",
            "git status", "git log", "git diff", "git branch",
            "echo ", "pwd", "whoami", "which ", "type ",
            "node -v", "python --version", "npm list",
        )
        return any(cmd.startswith(p) for p in read_only_prefixes)

    async def call(self, input_data: dict, context) -> ToolResult:
        command = input_data["command"]
        description = input_data.get("description", "")
        timeout_ms = input_data.get("timeout", 120000) / 1000.0
        cwd = input_data.get("working_dir", context.working_dir)

        proc = None
        try:
            # Windows 兼容：用 shell=True
            proc = await asyncio.wait_for(
                asyncio.create_subprocess_shell(
                    command,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=cwd,
                ),
                timeout=5,  # 进程启动超时
            )

            stdout, stderr = await asyncio.wait_for(
                proc.communicate(),
                timeout=timeout_ms,
            )

            # Windows 终端默认 GBK
            encoding = sys.getdefaultencoding()
            out_text = stdout.decode(encoding, errors="replace").strip()
            err_text = stderr.decode(encoding, errors="replace").strip()

            result_parts = []
            if out_text:
                result_parts.append(out_text)
            if err_text:
                result_parts.append(f"[stderr]\n{err_text}")

            content = "\n".join(result_parts) if result_parts else f"Command completed (exit code: {proc.returncode})"

            record_command(command, cwd, proc.returncode or 0, out_text, err_text)

            return ToolResult(
                content=content,
                is_error=proc.returncode != 0 and not out_text,
            )

        except asyncio.CancelledError:
            # 用户 Ctrl+C（request_abort 取消了这个 tool task）。终止子进程后
            # re-raise，让取消继续向上传播到 _execute_tool 的兜底。Windows 上
            # kill() 与 terminate() 等价，都是 TerminateProcess（无 SIGTERM）。
            if proc is not None and proc.returncode is None:
                proc.kill()
            raise
        except asyncio.TimeoutError:
            return ToolResult(
                content=f"Command timed out after {timeout_ms}s: {command}",
                is_error=True,
            )
        except Exception as e:
            return ToolResult(
                content=f"Command failed: {str(e)}",
                is_error=True,
            )

    def get_activity_description(self, input_data: dict) -> Optional[str]:
        cmd = input_data.get("command", "")
        return cmd[:100] if cmd else None
