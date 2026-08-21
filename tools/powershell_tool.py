"""
PowerShellTool —— 1:1 复刻 cc-haha-main src/tools/PowerShellTool/

核心功能:
  - 通过 subprocess 执行 PowerShell 命令
  - 安全验证: 危险命令检测、只读白名单、管道风险
  - 超时和后台执行支持
"""

import asyncio
import os
import sys
from typing import Optional
from tools.base import Tool, ToolResult
from tools.terminal_capture import record_command


# ---- 只读 PowerShell cmdlet 白名单（对应 readOnlyValidation.ts） ----

_READONLY_CMDLETS = {
    "Get-Content", "Get-ChildItem", "Get-Item", "Get-Location",
    "Get-Process", "Get-Service", "Get-Command", "Get-Help",
    "Get-Date", "Get-Variable", "Get-EventLog", "Get-WmiObject",
    "Get-ExecutionPolicy", "Get-PSDrive", "Get-PSProvider",
    "Select-Object", "Where-Object", "Sort-Object", "Format-List",
    "Format-Table", "Measure-Object", "Group-Object",
    "Compare-Object", "Tee-Object", "ForEach-Object",
    "Out-String", "Out-File", "Export-Csv", "Export-Clixml",
    "Test-Path", "Test-Connection", "Resolve-Path",
    "Write-Output", "Write-Host", "Write-Debug", "Write-Verbose",
    "Read-Host", "Wait-Process", "Wait-Event",
}

# ---- 危险操作模式（对应 powershellSecurity.ts） ----

_DANGEROUS_PATTERNS = [
    "Remove-Item", "rm ", "del ", "rd ", "rmdir ",
    "Format-", "Clear-Content", "Clear-Variable",
    "Set-ExecutionPolicy", "Stop-Process", "Stop-Service",
    "Restart-Computer", "Stop-Computer",
    "Disable-", "Unregister-", "Uninstall-",
    "Invoke-WebRequest", "Invoke-RestMethod", "iwr ", "irm ",
    "Start-BitsTransfer", "New-Object System.Net.WebClient",
    "[System.Net.WebClient]",
    "-EncodedCommand", "-enc ",
    "IEX ", "Invoke-Expression",
]

# ---- 安全关注模式（对应 powershellPermissions.ts 的 5 步检查） ----

_SAFETY_CONCERN_PATTERNS = [
    # 子表达式
    "$(", "@(",
    # splatting
    "@PSBoundParameters", "@args",
    # 成员调用
    ".GetType()", ".Invoke(", ".GetMembers(",
    # 赋值
    " = ", "+=", "-=", "*=", "/=",
    # 脚本块
    "{", "}",
]


class PowerShellTool(Tool):
    """
    对应 PowerShellTool (PowerShellTool.tsx)

    在 Windows 上通过 powershell.exe 执行 PowerShell 命令，
    包含与 cc-haha-main 相同的安全验证逻辑。
    """
    name = "PowerShell"
    description = (
        "Executes a PowerShell command on Windows. "
        "Use this for Windows-specific system administration tasks "
        "that cannot be accomplished with Bash. "
        "Prefer dedicated tools (Read, Write, Edit, Glob, Grep) "
        "over PowerShell for file operations."
    )
    search_hint = "run powershell commands on windows"

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "The PowerShell command to execute",
                },
                "timeout": {
                    "type": "integer",
                    "description": "Optional timeout in milliseconds (max 600000, default 120000)",
                    "default": 120000,
                },
                "description": {
                    "type": "string",
                    "description": (
                        "Clear, concise description of what this command does in active voice. "
                        "Required for non-readonly commands."
                    ),
                },
                "run_in_background": {
                    "type": "boolean",
                    "description": "Set to true to run this command in the background.",
                    "default": False,
                },
            },
            "required": ["command"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return self._check_readonly(input_data.get("command", ""))

    def is_concurrency_safe(self, input_data: dict) -> bool:
        return self.is_read_only(input_data)

    def is_destructive(self, input_data: dict) -> bool:
        return not self.is_read_only(input_data)

    def _check_readonly(self, command: str) -> bool:
        """对应 readOnlyValidation.ts —— 判断命令是否只读"""
        cmd_lower = command.lower().strip()

        # 检查危险模式
        for pattern in _DANGEROUS_PATTERNS:
            if pattern.lower() in cmd_lower:
                return False

        # 检查安全关注模式
        for pattern in _SAFETY_CONCERN_PATTERNS:
            if pattern.lower() in cmd_lower:
                return False

        return True

    def _check_dangerous(self, command: str) -> Optional[str]:
        """
        对应 powershellSecurity.ts —— 检查极度危险命令。
        返回 None 表示安全，返回字符串表示危险原因。
        """
        cmd_lower = command.lower().strip()

        # 极度危险: 格式化磁盘、删除系统文件
        extremely_dangerous = [
            "format-", "clear-disk", "initialize-disk",
            "remove-item $env:windir", "remove-item /windows",
            "remove-item -recurse -force c:\\",
        ]
        for pattern in extremely_dangerous:
            if pattern in cmd_lower:
                return f"Extremely dangerous command detected: {command[:100]}"

        # 危险: 编码命令、IEX
        dangerous = [
            "-encodedcommand", "-enc ", "iex ", "invoke-expression",
        ]
        for pattern in dangerous:
            if pattern in cmd_lower:
                return f"Dangerous pattern detected: {pattern}"

        return None

    def _get_user_facing_name(self, input_data: dict) -> str:
        """对应 userFacingName"""
        return input_data.get("description", "").strip() or self.name

    def user_facing_name(self, input_data: dict = None) -> str:
        if input_data:
            return self._get_user_facing_name(input_data)
        return self.name

    async def call(self, input_data: dict, context) -> ToolResult:
        """对应 PowerShellTool call() —— 执行 PowerShell 命令"""
        import platform

        # 平台检查
        if platform.system() != "Windows":
            return ToolResult(
                content="PowerShellTool is only available on Windows. Use BashTool for cross-platform commands.",
                is_error=True,
            )

        command = input_data["command"]
        timeout_ms = min(input_data.get("timeout", 120000), 600000)
        description = input_data.get("description", "")

        # 安全检查
        danger = self._check_dangerous(command)
        if danger:
            return ToolResult(content=f"Permission denied: {danger}", is_error=True)

        # 后台执行
        if input_data.get("run_in_background"):
            return await self._run_background(command, description, timeout_ms, context)

        # 前台执行
        return await self._run_foreground(command, timeout_ms, context)

    async def _run_foreground(self, command: str, timeout_ms: int, context) -> ToolResult:
        """对应 PowerShellTool 的前台执行路径"""
        try:
            proc = await asyncio.create_subprocess_shell(
                f'powershell.exe -NoProfile -NonInteractive -Command "{command}"',
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=context.working_dir if hasattr(context, 'working_dir') else ".",
            )

            try:
                stdout_bytes, stderr_bytes = await asyncio.wait_for(
                    proc.communicate(),
                    timeout=timeout_ms / 1000.0,
                )
            except asyncio.TimeoutError:
                try:
                    proc.kill()
                except Exception:
                    pass
                return ToolResult(
                    content=f"Command timed out after {timeout_ms}ms: {command[:100]}...",
                    is_error=True,
                )

            stdout = stdout_bytes.decode(sys.getdefaultencoding(), errors="replace")
            stderr = stderr_bytes.decode(sys.getdefaultencoding(), errors="replace")

            cwd = context.working_dir if hasattr(context, 'working_dir') else "."
            record_command(command, cwd, proc.returncode or 0, stdout, stderr)

            if proc.returncode != 0:
                return ToolResult(
                    content=(
                        f"Command exited with code {proc.returncode}\n\n"
                        f"STDOUT:\n{stdout}\n\nSTDERR:\n{stderr}"
                    ),
                    is_error=True,
                )

            return ToolResult(content=stdout if stdout else "(no output)")

        except FileNotFoundError:
            return ToolResult(
                content="PowerShell is not available on this system.",
                is_error=True,
            )
        except Exception as e:
            return ToolResult(
                content=f"Error executing PowerShell command: {e}",
                is_error=True,
            )

    async def _run_background(
        self, command: str, description: str, timeout_ms: int, context
    ) -> ToolResult:
        """对应 PowerShellTool 的后台执行路径"""
        # 跟随 working_dir 的项目临时目录（而非全局系统 temp）
        output_dir = os.path.join(context.working_dir, ".claude", "tmp", "ps-tasks")
        os.makedirs(output_dir, exist_ok=True)

        import hashlib
        task_id = hashlib.md5(command.encode()).hexdigest()[:8]
        output_path = os.path.join(output_dir, f"{task_id}.out")

        async def _bg_run():
            try:
                proc = await asyncio.create_subprocess_shell(
                    f'powershell.exe -NoProfile -NonInteractive -Command "{command}"',
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout_bytes, stderr_bytes = await asyncio.wait_for(
                    proc.communicate(),
                    timeout=timeout_ms / 1000.0,
                )
                with open(output_path, "w", encoding="utf-8") as f:
                    f.write(stdout_bytes.decode(sys.getdefaultencoding(), errors="replace"))
                    if stderr_bytes:
                        f.write("\n\n[STDERR]\n")
                        f.write(stderr_bytes.decode(sys.getdefaultencoding(), errors="replace"))
            except asyncio.TimeoutError:
                with open(output_path, "w", encoding="utf-8") as f:
                    f.write(f"[Timeout after {timeout_ms}ms]")
            except Exception as e:
                with open(output_path, "w", encoding="utf-8") as f:
                    f.write(f"[Error: {e}]")

        asyncio.create_task(_bg_run())

        return ToolResult(
            content=(
                f"Background PowerShell task created: {task_id}\n"
                f"  Command: {description or command[:100]}\n"
                f"  Output: {output_path}\n\n"
                f"Use TaskOutput to check the result."
            ),
        )
