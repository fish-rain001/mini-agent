"""
Mini-Agent 入口点 —— Claude Code 核心功能的 Python 复刻。

用法:
    python main.py                    # 交互模式
    python main.py "你的问题"          # 单次查询
    python main.py --demo             # 演示模式

架构（借鉴 Claude Code）:
    main.py → AgentLoop.run() → while True:
        ├── MicroCompact.compact()       (清除旧 tool_result)
        ├── CompactManager.check_and_compact()  (调 LLM 生成摘要)
        ├── PromptBuilder.build()        (动态构建 system prompt)
        ├── Anthropic API
        └── Tool.call()  (Bash/Read/Write/Edit/Glob/Grep/Skill/Task*)
"""

import asyncio
import os
import signal
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agent.config import Config
from agent.loop import AgentLoop
from prompt import PromptBuilder
from tools.registry import ToolRegistry
from tools.bash_tool import BashTool
from tools.read_tool import ReadTool
from tools.write_tool import WriteTool
from tools.edit_tool import EditTool
from tools.glob_tool import GlobTool
from tools.grep_tool import GrepTool
from tools.agent_tool import AgentTool
from tools.todo_tool import TodoWriteTool
from tools.web_tools import WebFetchTool, WebSearchTool
from tools.ask_tool import AskUserQuestionTool
from tools.plan_tools import EnterPlanModeTool, ExitPlanModeTool
from tools.notebook_tool import NotebookEditTool
from tools.brief_tool import BriefTool
from tools.worktree_tools import EnterWorktreeTool, ExitWorktreeTool
from tools.tool_search import ToolSearchTool
from tools.powershell_tool import PowerShellTool
from tools.mcp_tool import MCPTool
from tools.mcp_resources import ListMcpResourcesTool, ReadMcpResourceTool
from tools.send_message import SendMessageTool
from tools.team_tools import TeamCreateTool, TeamDeleteTool
from tools.terminal_capture import TerminalCaptureTool
from tools.verify_plan import VerifyPlanExecutionTool
from services.mcp_client import McpClientManager
from services.extract_memories import ExtractMemoriesService
from skills.loader import SkillLoader
from skills.skill_tool import SkillTool
from memory.store import MemoryStore
from tasks.store import TaskStore
from tasks.runner import TaskRunner
from tasks.task_tools import TaskCreateTool, TaskOutputTool, TaskStopTool
from tools.task_list_tool import TaskListTool
from tools.task_update_tool import TaskUpdateTool
from tasks.framework import TaskPoller
from session import TranscriptStore, SessionResume, DreamService, SessionMetadata
from claude_md import ClaudeMdLoader
from permissions import load_settings, PermissionContext
from hooks import load_hook_configs, HookEvent


def build_everything(config: Config):
    """
    构建所有组件 —— 对应 Claude Code 启动时的依赖注入。

    Returns:
        (registry, prompt_builder, task_store, task_runner)
    """

    # ---- CLAUDE.md（对齐 claudemd.ts getMemoryFiles） ----
    claude_md = ClaudeMdLoader(config.working_dir)
    loaded = claude_md.load_all()
    if loaded:
        print(f"[Loaded {len(loaded)} CLAUDE.md files: {', '.join(f.path for f in loaded[:5])}]")

    # ---- Memory（跟随 working_dir，对齐其他组件） ----
    memory_store = MemoryStore(os.path.join(config.working_dir, "memory"))

    # ---- Skills ----
    skill_loader = SkillLoader(config.full_skills_dir)
    skills = skill_loader.load_all()
    if skills:
        print(f"[Loaded {len(skills)} skills: {', '.join(s.name for s in skills)}]")

    # ---- Tasks ----
    task_store = TaskStore()
    task_runner = TaskRunner(task_store)
    task_poller = TaskPoller(task_store)

    # 任务输出目录跟随 working_dir（而非全局系统 temp）
    from tasks.disk_output import set_task_output_working_dir
    set_task_output_working_dir(config.working_dir)

    # ---- Mailbox（Agent 间通信） ----
    from tools.mailbox import init_mailbox
    init_mailbox(config.working_dir)

    # ---- MCP Client Manager（对齐 cc-haha MCP 连接管理） ----
    mcp_manager = McpClientManager()
    mcp_manager.load_from_plugin(config.working_dir)

    # ---- Session（对齐 sessionStorage.ts + autoDream/） ----
    transcript_store = TranscriptStore(config.working_dir)
    session_resume = SessionResume(transcript_store)
    dream_service = DreamService(transcript_store, str(memory_store.memory_dir))
    session_metadata = SessionMetadata(config.working_dir)

    # ---- Tools ----
    registry = ToolRegistry()
    # 顺序对齐 getAllBaseTools(): Agent, TaskOutput, Bash, Glob, Grep, ExitPlan, Read, Edit, Write, ...
    registry.register_all([
        AgentTool(config=config, tool_registry=registry,
                  task_store=task_store, task_runner=task_runner),
        TaskOutputTool(task_store, task_runner),
        BashTool(),
        GlobTool(),
        GrepTool(),
        ExitPlanModeTool(),
        ReadTool(),
        EditTool(),
        WriteTool(),
        NotebookEditTool(),
        WebFetchTool(),
        TodoWriteTool(),
        WebSearchTool(),
        TaskStopTool(task_store, task_runner),
        AskUserQuestionTool(),
        EnterPlanModeTool(),
        TaskCreateTool(task_store, task_runner, config=config, tool_registry=registry),
        BriefTool(),
        # ---- 新增工具（对齐 cc-haha-main 工具集） ----
        EnterWorktreeTool(),
        ExitWorktreeTool(),
        ToolSearchTool(tool_registry=registry),
        PowerShellTool(),
        MCPTool(mcp_manager=mcp_manager),
        ListMcpResourcesTool(mcp_manager=mcp_manager),
        ReadMcpResourceTool(mcp_manager=mcp_manager),
        SendMessageTool(),
        TeamCreateTool(),
        TeamDeleteTool(),
        TerminalCaptureTool(),
        VerifyPlanExecutionTool(),
        TaskListTool(project_dir=config.working_dir),
        TaskUpdateTool(project_dir=config.working_dir),
    ])

    # SkillTool needs config + registry (for fork mode)
    registry.register(
        SkillTool(skill_loader, tool_registry=registry, config=config)
    )

    # ---- Prompt ----
    prompt_builder = PromptBuilder(
        registry, skill_loader, memory_store,
        claude_md_loader=claude_md,
        session_resume=session_resume,
    )

    # ---- Permissions（对应 permissionsLoader + PermissionContext） ----
    perm_context_tpc, _ = load_settings(config.working_dir)
    settings_path = os.path.join(config.working_dir, "settings.json")
    api_config = {
        "api_key": config.api_key,
        "base_url": config.base_url or "",
        "model_id": config.model_id,
    }

    # ---- Hooks（加载所有 hook 事件，不仅 PermissionRequest） ----
    from hooks.config_manager import capture_hooks_config_snapshot
    capture_hooks_config_snapshot(os.path.join(config.working_dir, "settings.json"))

    all_hook_configs = load_hook_configs(config.working_dir)
    perm_hook_matchers = all_hook_configs.get(HookEvent.PERMISSION_REQUEST, [])

    permission_ctx = PermissionContext(
        tool_permission_context=perm_context_tpc,
        hook_matchers=perm_hook_matchers,
        working_dir=config.working_dir,
        settings_path=settings_path,
        api_config=api_config,
    )

    if all_hook_configs:
        total = sum(len(matchers) for matchers in all_hook_configs.values())
        events = list(all_hook_configs.keys())
        print(f"[Loaded {total} hook configs for {len(events)} events: {', '.join(e.value for e in events[:5])}...]")

    # ---- Agent Loop ----
    loop = AgentLoop(
        config, registry,
        prompt_builder=prompt_builder,
        claude_md_loader=claude_md,
        skill_loader=skill_loader,
        permission_context=permission_ctx,
        hook_configs=all_hook_configs,
        transcript_store=transcript_store,
        task_poller=task_poller,
        session_metadata=session_metadata,
    )

    # ---- Dream 配置 ----
    dream_service.configure(config, registry)

    # ---- Memory Extraction（对话后自动提取记忆） ----
    extract_memories = ExtractMemoriesService(config=config, tool_registry=registry)

    return loop, registry, memory_store, task_store, dream_service, session_resume, extract_memories


# ================================================================
# 运行模式
# ================================================================

def _format_time(mtime) -> str:
    """把时间戳（秒）格式化成可读字符串"""
    try:
        from datetime import datetime
        return datetime.fromtimestamp(float(mtime)).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return "未知时间"


def _handle_resume(user_input: str, session_resume) -> None:
    """
    处理 /resume 命令（对齐 cc-haha-main：项目 = 工作目录）。

    - /resume             → 列出当前项目（working_dir）的所有会话
    - /resume <编号>      → 恢复对应编号的会话
    - /resume <关键词>    → 模糊匹配 goal，恢复第一个匹配的会话
    """
    args = user_input.split(maxsplit=1)
    sessions = session_resume.list_sessions()

    # /resume 不带参数 → 列出所有会话
    if len(args) == 1:
        if not sessions:
            print("[当前项目没有可恢复的对话]")
            return
        print("\n可恢复的对话（当前项目，按时间倒序）:")
        print("-" * 74)
        for i, s in enumerate(sessions, 1):
            goal = (s.get("goal", "") or "(无标题)")[:48]
            t = _format_time(s.get("mtime", 0))
            count = s.get("message_count", 0)
            print(f"  [{i}] {goal:<48s} {t}  {count} 条消息")
        print("-" * 74)
        print("输入 /resume <编号> 恢复，如 /resume 1；或 /resume <关键词> 搜索")
        return

    # /resume <参数>
    target = args[1].strip()
    if not sessions:
        print("[当前项目没有可恢复的对话]")
        return

    # 数字 → 按编号
    if target.isdigit():
        idx = int(target) - 1
        if 0 <= idx < len(sessions):
            sid = sessions[idx]["id"]
        else:
            print(f"[无效编号: {target}，共 {len(sessions)} 个对话]")
            return
    else:
        # 关键词 → 模糊匹配 goal
        matches = [s for s in sessions
                   if target.lower() in (s.get("goal", "") or "").lower()]
        if not matches:
            print(f"[没有匹配 '{target}' 的对话]")
            return
        sid = matches[0]["id"]

    # 恢复
    result = session_resume.resume(sid)
    if result and not result.get("error"):
        print(f"[Resumed session {sid}]")
        todos = result.get("todos", [])
        agent = result.get("agent_setting", {})
        if todos:
            print(f"  Task progress: {len(todos)} items")
            for t in todos[-5:]:
                if isinstance(t, dict):
                    print(f"    [{t.get('status', '?')}] {t.get('content', '')[:80]}")
        if agent:
            print(f"  Agent: {agent.get('agent_type', 'default')} / {agent.get('model', 'default')}")
    else:
        err = result.get("error", "未知错误") if result else "未知错误"
        print(f"[恢复失败: {err}]")


async def run_interactive(config: Config):
    """交互模式 —— 持续对话"""
    loop, registry, memory_store, task_store, dream_service, session_resume, extract_memories = build_everything(config)

    memories = memory_store.load_all()
    if memories:
        print(f"[Loaded {len(memories)} memories]")

    # 对应 cc-haha: 启动时检查该不该做 dream
    if dream_service.should_run():
        print("[Dream: consolidating memories from past sessions...]")
        dream_result = await dream_service.run_dream()
        if dream_result:
            print(f"[Dream done: {dream_result[:200]}...]" if len(dream_result or "") > 200 else f"[Dream done: {dream_result}]")

    print("\n" + "=" * 60)
    print("  Mini-Agent —— Claude Code 核心功能复刻")
    print(f"  Model:     {config.model_id}")
    print(f"  Tools:     {len(registry)} loaded")
    print(f"  Skills:    {config.full_skills_dir}")
    print(f"  Memory:    {len(memories)} items")
    print(f"  Tasks:     ready")
    print("=" * 60)
    print("\nType your message (or /exit to quit):\n")

    while True:
        try:
            user_input = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye!")
            break

        if not user_input:
            continue
        if user_input.lower() in ("/exit", "/quit"):
            print("Goodbye!")
            break

        # 对应 cc-haha: /resume 命令恢复对话（列出当前项目会话，支持编号/关键词选择）
        if user_input.lower() == "/resume" or user_input.lower().startswith("/resume "):
            _handle_resume(user_input, session_resume)
            continue

        # ---- 多行输入：非命令的普通文本，继续读直到空行结束 ----
        if not user_input.startswith("/"):
            lines = [user_input]
            while True:
                try:
                    nxt = input("... ").strip()
                except (EOFError, KeyboardInterrupt):
                    break
                if not nxt:
                    break  # 空行 = 结束输入
                lines.append(nxt)
            user_input = "\n".join(lines)

        print()
        # 运行期间把 Ctrl+C 接到 abort_signal —— 对应 cc-haha 的 ESC → abortController.abort()。
        # 只在 agent 运行时替换处理器，回到输入提示符后恢复原行为（Ctrl+C 退出）。
        prev_sigint = signal.signal(
            signal.SIGINT, lambda _sig, _frm: loop.request_abort()
        )
        try:
            async for chunk in loop.run(user_input):
                print(chunk, end="", flush=True)
        finally:
            signal.signal(signal.SIGINT, prev_sigint)
        print()

        # 对话结束后自动提取记忆（后台，不阻塞）
        try:
            messages = loop._last_context.messages if hasattr(loop, '_last_context') and loop._last_context else []
            if messages:
                asyncio.create_task(_extract_memories_async(extract_memories, messages))
        except Exception:
            pass  # 提取失败不影响主流程


async def _extract_memories_async(extract_memories, messages):
    """后台异步提取记忆"""
    try:
        result = await extract_memories.extract(messages)
        if result:
            print(f"\n[Memory extraction: {result[:100]}...]" if len(result or "") > 100 else f"\n[Memory extraction: {result}]")
    except Exception:
        pass


async def run_single_query(config: Config, query: str):
    """单次查询模式"""
    loop, _, _, _, _, _, _ = build_everything(config)
    async for chunk in loop.run(query):
        print(chunk, end="", flush=True)
    print()


async def run_demo(config: Config):
    """演示模式"""
    loop, _, _, _, _, _, _ = build_everything(config)

    demo_query = (
        "请列出当前目录的文件结构，然后创建一个 hello.py 文件，"
        "输出 'Hello from Mini-Agent!'"
    )

    print("\n" + "=" * 60)
    print("  Mini-Agent Demo")
    print(f"  Query: {demo_query}")
    print("=" * 60 + "\n")

    async for chunk in loop.run(demo_query):
        print(chunk, end="", flush=True)
    print()


def main():
    config = Config.from_env()

    if len(sys.argv) > 1:
        arg = sys.argv[1]
        if arg == "--demo":
            asyncio.run(run_demo(config))
        elif arg in ("-h", "--help"):
            print(__doc__)
        else:
            query = " ".join(sys.argv[1:])
            asyncio.run(run_single_query(config, query))
    else:
        try:
            asyncio.run(run_interactive(config))
        except KeyboardInterrupt:
            print("\nGoodbye!")


if __name__ == "__main__":
    main()
