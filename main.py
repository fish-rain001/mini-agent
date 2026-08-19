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

    # ---- Memory ----
    memory_store = MemoryStore("memory")

    # ---- Skills ----
    skill_loader = SkillLoader(config.full_skills_dir)
    skills = skill_loader.load_all()
    if skills:
        print(f"[Loaded {len(skills)} skills: {', '.join(s.name for s in skills)}]")

    # ---- Tasks ----
    task_store = TaskStore()
    task_runner = TaskRunner(task_store)
    task_poller = TaskPoller(task_store)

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
        AgentTool(config=config, tool_registry=registry),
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
        TaskCreateTool(task_store, task_runner),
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

        # 对应 cc-haha: /resume 命令恢复上次对话
        if user_input.lower() == "/resume":
            latest = session_resume.get_latest()
            if latest and not latest.get("error"):
                sid = latest["session_id"]
                todos = latest.get("todos", [])
                agent = latest.get("agent_setting", {})
                print(f"[Resumed session {sid}]")
                if todos:
                    print(f"  Task progress: {len(todos)} items")
                    for t in todos[-5:]:
                        if isinstance(t, dict):
                            print(f"    [{t.get('status', '?')}] {t.get('content', '')[:80]}")
                if agent:
                    print(f"  Agent: {agent.get('agent_type', 'default')} / {agent.get('model', 'default')}")
                continue
            else:
                print("[No previous session to resume]")
                continue

        print()
        async for chunk in loop.run(user_input):
            print(chunk, end="", flush=True)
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
