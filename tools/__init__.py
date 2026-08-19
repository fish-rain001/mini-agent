"""工具系统 —— 对应 Claude Code src/tools/ + tools.ts getAllBaseTools()"""
from .base import Tool, ToolResult, ToolUseContext
from .registry import ToolRegistry
from .bash_tool import BashTool
from .read_tool import ReadTool
from .write_tool import WriteTool
from .edit_tool import EditTool
from .glob_tool import GlobTool
from .grep_tool import GrepTool
from .agent_tool import AgentTool
from .todo_tool import TodoWriteTool
from .web_tools import WebFetchTool, WebSearchTool
from .ask_tool import AskUserQuestionTool
from .plan_tools import EnterPlanModeTool, ExitPlanModeTool
from .notebook_tool import NotebookEditTool
from .brief_tool import BriefTool
from .worktree_tools import EnterWorktreeTool, ExitWorktreeTool
from .tool_search import ToolSearchTool
from .powershell_tool import PowerShellTool
from .mcp_tool import MCPTool
from .mcp_resources import ListMcpResourcesTool, ReadMcpResourceTool
from .send_message import SendMessageTool
from .team_tools import TeamCreateTool, TeamDeleteTool
from .terminal_capture import TerminalCaptureTool
from .verify_plan import VerifyPlanExecutionTool

__all__ = [
    "Tool", "ToolResult", "ToolUseContext",
    "ToolRegistry",
    "BashTool", "ReadTool", "WriteTool", "EditTool", "GlobTool", "GrepTool",
    "AgentTool", "TodoWriteTool",
    "WebFetchTool", "WebSearchTool",
    "AskUserQuestionTool",
    "EnterPlanModeTool", "ExitPlanModeTool",
    "NotebookEditTool", "BriefTool",
    "EnterWorktreeTool", "ExitWorktreeTool",
    "ToolSearchTool", "PowerShellTool",
    "MCPTool", "ListMcpResourcesTool", "ReadMcpResourceTool",
    "SendMessageTool", "TeamCreateTool", "TeamDeleteTool",
    "TerminalCaptureTool", "VerifyPlanExecutionTool",
]
