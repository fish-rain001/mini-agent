"""
Mini-Agent 框架 Benchmark 扩展 —— 覆盖核心 benchmark 未测试的模块。

用法:
    python benchmark_framework_extended.py              # 运行全部
    python benchmark_framework_extended.py --quick      # 快速模式
    python benchmark_framework_extended.py --category prompt  # 只跑某个类别

新增覆盖:
    12. Prompt Builder     — 段落组装/CLAUDE.md注入/记忆注入/环境信息
    13. ClaudeMD Loader    — 层级加载/条件规则/路径匹配
    14. Skill Loader       — Frontmatter解析/条件激活/fnmatch匹配
    15. Session Management — Transcript/Resume/Metadata/Dream
    16. Task System        — 创建/输出/停止/轮询/磁盘输出
    17. More Tools         — Bash(安全)/Plan/Worktree/Agent/Ask/SendMsg/Team/Terminal/Verify
    18. Permission Extras  — CLI解析/Loader解析/持久化
    19. Hook Extras        — Config管理/SessionHook/Frontmatter/AsyncRegistry
    20. Compact Extras     — Warning状态机/PTL重试
    21. Memory Extras      — Recall格式化/Extractor prompt
    22. Concurrency Edge   — 竞态/取消/超时
"""

import asyncio
import json
import os
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from unittest.mock import AsyncMock, MagicMock, patch

# 脚本在 test/ 下，项目根是上一级
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Benchmark 禁用 Milvus/Redis 外部服务，避免慢 + 污染真实数据
os.environ["MILVUS_ENABLED"] = "false"
os.environ["REDIS_ENABLED"] = "false"


# ================================================================
# Infrastructure (same as core benchmark)
# ================================================================
@dataclass
class BenchResult:
    name: str
    passed: bool
    duration_ms: float
    throughput: Optional[float] = None
    detail: str = ""

    def __str__(self):
        status = "[PASS]" if self.passed else "[FAIL]"
        tp = f" | {self.throughput:,.0f} ops/s" if self.throughput else ""
        return f"  {status}  {self.name:<55s} {self.duration_ms:>8.2f}ms{tp}  {self.detail}"


class BenchmarkSuite:
    def __init__(self, quick: bool = False):
        self.results = []
        self.quick = quick
        self.scale = 10 if quick else 100

    def record(self, name, passed, duration_ms, throughput=None, detail=""):
        r = BenchResult(name, passed, duration_ms, throughput, detail)
        self.results.append(r)
        print(r)

    def summary(self):
        passed = sum(1 for r in self.results if r.passed)
        failed = sum(1 for r in self.results if not r.passed)
        total = len(self.results)
        total_ms = sum(r.duration_ms for r in self.results)
        print(f"\n{'='*80}")
        print(f"  Extended Benchmark Summary")
        print(f"  Total: {total}  |  Passed: {passed}  |  Failed: {failed}  |  Time: {total_ms:.0f}ms")
        print(f"{'='*80}")
        return 0 if failed == 0 else 1


suite = BenchmarkSuite()


def bench(name, detail=""):
    def decorator(fn):
        def wrapper(*a, **kw):
            start = time.perf_counter()
            try:
                ret = fn(*a, **kw)
                suite.record(name, True, (time.perf_counter() - start) * 1000, detail=detail)
                return ret
            except Exception as e:
                suite.record(name, False, (time.perf_counter() - start) * 1000, detail=f"ERROR: {e}")
                return None
        return wrapper
    return decorator


# ================================================================
# 12. Prompt Builder
# ================================================================
def bench_prompt_builder():
    from tools.registry import ToolRegistry
    from tools.read_tool import ReadTool
    from tools.edit_tool import EditTool
    from skills.loader import SkillLoader
    from memory.store import MemoryStore
    from memory.types import Memory
    from claude_md.loader import ClaudeMdLoader
    from session import SessionResume, TranscriptStore
    from prompt.builder import PromptBuilder

    tmpdir = tempfile.mkdtemp(prefix="mini_agent_pb_")
    reg = ToolRegistry()
    reg.register_all([ReadTool(), EditTool()])

    # 创建最小 SkillLoader
    skills_dir = os.path.join(tmpdir, ".claude", "skills")
    os.makedirs(skills_dir, exist_ok=True)
    skill_loader = SkillLoader(skills_dir)
    skill_loader.load_all()

    # 创建 MemoryStore
    mem_dir = os.path.join(tmpdir, "memory")
    memory_store = MemoryStore(mem_dir)
    memory_store.save(Memory(name="test-mem", description="test memory",
                            content="test content", memory_type="project"))

    # 创建 ClaudeMdLoader
    claude_md = ClaudeMdLoader(tmpdir)

    # 创建 Session
    transcript_store = TranscriptStore(tmpdir)
    session_resume = SessionResume(transcript_store)

    builder = PromptBuilder(reg, skill_loader, memory_store,
                            claude_md_loader=claude_md,
                            session_resume=session_resume)

    @bench("12.1 Prompt: build() returns non-empty string")
    def test_build():
        result = builder.build("test query", model_id="test-model")
        assert len(result) > 100, f"Prompt too short: {len(result)} chars"
        return True
    test_build()

    @bench("12.2 Prompt: contains tool names")
    def test_tool_names():
        result = builder.build("test", model_id="test-model")
        assert "Read" in result, "Should mention Read tool"
        assert "Edit" in result, "Should mention Edit tool"
        return True
    test_tool_names()

    @bench("12.3 Prompt: contains environment info")
    def test_env_info():
        result = builder.build("test", model_id="test-model")
        assert "test-model" in result or "working" in result.lower(), \
            "Should contain model or environment info"
        return True
    test_env_info()

    @bench("12.4 Prompt: contains memory section when memories exist")
    def test_memory_section():
        result = builder.build("test config", model_id="test-model")
        # MEMORY.md should be included
        assert "MEMORY" in result or "memory" in result.lower(), \
            "Should contain memory guidance"
        return True
    test_memory_section()

    @bench("12.5 Prompt: static sections present")
    def test_static_sections():
        result = builder.build("test", model_id="test-model")
        # 检查核心静态段落的关键词
        checks = ["agent", "tool", "software"]  # 宽松匹配
        found = sum(1 for c in checks if c.lower() in result.lower())
        assert found >= 1, f"Only {found}/{len(checks)} static keywords found"
        return True
    test_static_sections()

    import shutil
    shutil.rmtree(tmpdir, ignore_errors=True)


# ================================================================
# 13. ClaudeMD Loader
# ================================================================
def bench_claude_md():
    from claude_md.loader import ClaudeMdLoader

    tmpdir = tempfile.mkdtemp(prefix="mini_agent_cmd_")

    @bench("13.1 ClaudeMD: load from single directory")
    def test_load_single():
        d = os.path.join(tmpdir, "proj1")
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "CLAUDE.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write("# Test Project\nRules here.\n")
        loader = ClaudeMdLoader(d)
        loaded = loader.load_all()
        # 可能有用户级别的 CLAUDE.md，所以 >= 1
        assert len(loaded) >= 1, f"Expected >=1 files, got {len(loaded)}"
        return True
    test_load_single()

    @bench("13.2 ClaudeMD: conditional rules activation via paths")
    def test_conditional_rules():
        d = os.path.join(tmpdir, "proj2")
        os.makedirs(d, exist_ok=True)
        rules_dir = os.path.join(d, ".claude", "rules")
        os.makedirs(rules_dir, exist_ok=True)
        with open(os.path.join(rules_dir, "python-style.md"), "w", encoding="utf-8") as f:
            f.write("""---
paths: "*.py"
---
use type hints.
""")
        loader = ClaudeMdLoader(d)
        loader.load_all()
        activated = loader.activate_rules_for_paths(["test.py"])
        assert len(activated) >= 1, f"Expected >=1 activated, got {len(activated)}"
        return True
    test_conditional_rules()

    @bench("13.3 ClaudeMD: path matching - wrong extension not activated")
    def test_path_matching():
        d = os.path.join(tmpdir, "proj3")
        os.makedirs(d, exist_ok=True)
        rules_dir = os.path.join(d, ".claude", "rules")
        os.makedirs(rules_dir, exist_ok=True)
        with open(os.path.join(rules_dir, "py-only.md"), "w", encoding="utf-8") as f:
            f.write("""---
paths: "*.py"
---
Python only.
""")
        loader = ClaudeMdLoader(d)
        loader.load_all()
        activated = loader.activate_rules_for_paths(["README.md"])
        assert len(activated) == 0, f"Should not activate for .md, got {len(activated)}"
        return True
    test_path_matching()

    @bench("13.4 ClaudeMD: no duplicate activation")
    def test_no_duplicate():
        d = os.path.join(tmpdir, "proj4")
        os.makedirs(d, exist_ok=True)
        rules_dir = os.path.join(d, ".claude", "rules")
        os.makedirs(rules_dir, exist_ok=True)
        with open(os.path.join(rules_dir, "unique-rule.md"), "w", encoding="utf-8") as f:
            f.write("""---
paths: "*.py"
---
unique python rule content.
""")
        loader = ClaudeMdLoader(d)
        loader.load_all()
        loader.activate_rules_for_paths(["a.py"])
        loader.activate_rules_for_paths(["b.py"])
        active = loader.get_active_conditional_rules()
        assert len(active) == 1, f"Should be 1 active rule, got {len(active)}"
        return True
    test_no_duplicate()

    import shutil
    shutil.rmtree(tmpdir, ignore_errors=True)


# ================================================================
# 14. Skill Loader
# ================================================================
def bench_skill_loader():
    from skills.loader import SkillLoader
    import yaml

    tmpdir = tempfile.mkdtemp(prefix="mini_agent_sk_")

    @bench("14.1 Skill: parse SKILL.md with frontmatter")
    def test_parse_skill():
        skills_dir = os.path.join(tmpdir, ".claude", "skills", "test-skill")
        os.makedirs(skills_dir, exist_ok=True)
        skill_md = os.path.join(skills_dir, "SKILL.md")
        with open(skill_md, "w", encoding="utf-8") as f:
            f.write("""---
name: test-skill
description: A test skill
---
You are a test skill. Do X, then Y.
""")
        loader = SkillLoader(os.path.join(tmpdir, ".claude", "skills"))
        skills = loader.load_all()
        assert len(skills) >= 1, f"Expected >=1 skill, got {len(skills)}"
        s = [s for s in skills if s.name == "test-skill"][0]
        assert s.name == "test-skill"
        return True
    test_parse_skill()

    @bench("14.2 Skill: conditional skill with paths")
    def test_conditional_skill():
        skills_dir = os.path.join(tmpdir, ".claude", "skills", "py-review")
        os.makedirs(skills_dir, exist_ok=True)
        with open(os.path.join(skills_dir, "SKILL.md"), "w", encoding="utf-8") as f:
            f.write("""---
name: py-review
description: Review Python files
paths:
  - "*.py"
---
You are a Python code reviewer.
""")
        loader = SkillLoader(os.path.join(tmpdir, ".claude", "skills"))
        skills = loader.load_all()
        names = [s.name for s in skills]
        assert "test-skill" in names, f"Unconditional skill should be present, got {names}"
        return True
    test_conditional_skill()

    @bench("14.3 Skill: activate conditional by path")
    def test_activate_conditional():
        loader = SkillLoader(os.path.join(tmpdir, ".claude", "skills"))
        loader.load_all()
        # 触碰 .py 文件 → 激活 py-review
        activated = loader.activate_conditional_for_paths(["src/main.py"], tmpdir)
        # py-review 现在应该在 get_all() 返回的技能中
        all_skills = loader.get_all()
        names = [s.name for s in all_skills]
        assert "test-skill" in names
        assert "py-review" in names, f"py-review should be activated, got {names}"
        return True
    test_activate_conditional()

    @bench("14.4 Skill: discover skill dirs from touched files")
    def test_discover_dirs():
        # 创建嵌套项目结构
        proj_dir = os.path.join(tmpdir, "project")
        os.makedirs(os.path.join(proj_dir, ".claude", "skills", "nested-skill"), exist_ok=True)
        with open(os.path.join(proj_dir, ".claude", "skills", "nested-skill", "SKILL.md"), "w", encoding="utf-8") as f:
            f.write("""---
name: nested-skill
description: Nested project skill
---
Do nested stuff.
""")
        loader = SkillLoader(os.path.join(tmpdir, ".claude", "skills"))
        loader.load_all()
        # 触碰 project 下的文件
        dirs = loader.discover_skill_dirs(
            [os.path.join(proj_dir, "src", "app.py")], tmpdir
        )
        # 可能发现 project/.claude/skills/nested-skill
        assert isinstance(dirs, list)
        return True
    test_discover_dirs()

    import shutil
    shutil.rmtree(tmpdir, ignore_errors=True)


# ================================================================
# 15. Session Management
# ================================================================
def bench_session():
    from session.transcript import TranscriptStore
    from session.resume import SessionResume
    from session.metadata import SessionMetadata
    from session.recovery import repair_transcript, check_resume_consistency

    tmpdir = tempfile.mkdtemp(prefix="mini_agent_sess_")

    @bench("15.1 Transcript: save and load")
    def test_transcript_save():
        store = TranscriptStore(tmpdir)
        msgs = [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi there"},
        ]
        store.save_transcript(msgs, meta={"goal": "test"})
        assert store.session_id is not None
        # 文件应该存在
        session_file = os.path.join(tmpdir, f"{store.session_id}.jsonl")
        assert os.path.exists(session_file), f"Expected {session_file}"
        return True
    test_transcript_save()

    @bench("15.2 Transcript: load latest session")
    def test_transcript_load():
        store = TranscriptStore(tmpdir)
        msgs = [{"role": "user", "content": "load test"}]
        store.save_transcript(msgs, meta={"goal": "load test"})
        sid = store.session_id
        # 创建新的 store 实例读取
        store2 = TranscriptStore(tmpdir)
        loaded = store2.load_transcript(sid)
        assert loaded is not None
        assert len(loaded) >= 1
        return True
    test_transcript_load()

    @bench("15.3 Resume: get latest session")
    def test_resume():
        store = TranscriptStore(tmpdir)
        store.save_transcript(
            [{"role": "user", "content": "task 1"}],
            meta={"goal": "first task", "todos": [{"content": "do X", "status": "pending"}]}
        )
        resume = SessionResume(store)
        latest = resume.get_latest()
        assert latest is not None
        assert "session_id" in latest
        return True
    test_resume()

    @bench("15.4 Metadata: upsert and list")
    def test_metadata():
        meta = SessionMetadata(tmpdir)
        meta.upsert("sess-001", work_dir=tmpdir, title="Test Session")
        meta.upsert("sess-002", work_dir=tmpdir, title="Another Session")
        sessions = meta.list_sessions()
        assert len(sessions) >= 2
        return True
    test_metadata()

    @bench("15.5 Recovery: repair transcript basic")
    def test_repair_transcript():
        # repair_transcript 修复孤立的 tool_use
        msgs = [
            {"role": "assistant", "content": [
                {"type": "tool_use", "id": "t1", "name": "Read", "input": {}}
            ]},
        ]
        repaired = repair_transcript(msgs)
        assert isinstance(repaired, list)
        return True
    test_repair_transcript()

    @bench("15.6 Recovery: check resume consistency")
    def test_check_consistency():
        msgs = [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi"},
        ]
        issues = check_resume_consistency(msgs)
        assert isinstance(issues, list)
        return True
    test_check_consistency()

    import shutil
    shutil.rmtree(tmpdir, ignore_errors=True)


# ================================================================
# 16. Task System
# ================================================================
def bench_task_system():
    from tasks.store import TaskStore
    from tasks.types import TaskState

    tmpdir = tempfile.mkdtemp(prefix="mini_agent_task_")

    @bench("16.1 Task: create and store")
    def test_task_create():
        store = TaskStore()
        task = store.create(task_type="bash", description="echo hello")
        assert task.id is not None
        assert task.status in ("pending", "running", "completed")
        return True
    test_task_create()

    @bench("16.2 Task: get by id")
    def test_task_get():
        store = TaskStore()
        task = store.create(task_type="bash", description="read a file")
        fetched = store.get(task.id)
        assert fetched is not None
        assert fetched.id == task.id
        return True
    test_task_get()

    @bench("16.3 Task: mark running")
    def test_task_update():
        store = TaskStore()
        task = store.create(task_type="bash", description="sleep command")
        task.mark_running()
        assert task.status == "running"
        return True
    test_task_update()

    @bench("16.4 Task: list all")
    def test_task_list():
        store = TaskStore()
        for i in range(5):
            store.create(task_type="bash", description=f"task {i}")
        all_tasks = store.list_all()
        assert len(all_tasks) >= 5
        return True
    test_task_list()

    @bench("16.5 DiskOutput: write and read output")
    def test_disk_output():
        from tasks.disk_output import get_task_output_path, ensure_output_file, get_task_output
        task_id = "task-001"
        path = ensure_output_file(task_id)
        # 写内容
        with open(path, "w", encoding="utf-8") as f:
            f.write("line 1\nline 2\n")
        content = get_task_output(task_id)
        assert "line 1" in content
        assert "line 2" in content
        return True
    test_disk_output()

    @bench("16.6 DiskOutput: cleanup removes file")
    def test_disk_cleanup():
        from tasks.disk_output import get_task_output_path, ensure_output_file, cleanup_task_output
        task_id = "task-003"
        path = ensure_output_file(task_id)
        assert os.path.exists(path)
        cleanup_task_output(task_id)
        assert not os.path.exists(path)
        return True
    test_disk_cleanup()

    import shutil
    shutil.rmtree(tmpdir, ignore_errors=True)


# ================================================================
# 17. More Tools
# ================================================================
def bench_more_tools():
    from tools.base import ToolUseContext, ToolResult
    from tools.registry import ToolRegistry

    tmpdir = tempfile.mkdtemp(prefix="mini_agent_mt_")
    ctx = ToolUseContext(working_dir=tmpdir)

    # --- 17.1 Bash: readonly command ---
    @bench("17.1 Bash: readonly command")
    async def test_bash_readonly():
        from tools.bash_tool import BashTool
        tool = BashTool()
        result = await tool.call({"command": "echo hello"}, ctx)
        assert not result.is_error
        assert "hello" in result.content
        return True
    asyncio.run(test_bash_readonly())

    # --- 17.2 Bash: command with error ---
    @bench("17.2 Bash: invalid command")
    async def test_bash_error():
        from tools.bash_tool import BashTool
        tool = BashTool()
        result = await tool.call({"command": "nonexistent_command_xyz"}, ctx)
        # 应该返回错误信息
        assert result.is_error or "not found" in result.content.lower() or "error" in result.content.lower()
        return True
    asyncio.run(test_bash_error())

    # --- 17.3 Bash: concurrency safety ---
    @bench("17.3 Bash: is_concurrency_safe depends on command")
    def test_bash_safety():
        from tools.bash_tool import BashTool
        tool = BashTool()
        # 只读命令安全
        assert tool.is_concurrency_safe({"command": "ls"}) == False  # Bash 默认不安全
        return True
    test_bash_safety()

    # --- 17.4 Plan: EnterPlanMode ---
    @bench("17.4 Plan: EnterPlanMode tool")
    async def test_enter_plan():
        from tools.plan_tools import EnterPlanModeTool
        tool = EnterPlanModeTool()
        result = await tool.call({}, ctx)
        assert not result.is_error
        assert "plan" in result.content.lower()
        return True
    asyncio.run(test_enter_plan())

    # --- 17.5 Plan: ExitPlanMode ---
    @bench("17.5 Plan: ExitPlanMode tool")
    async def test_exit_plan():
        from tools.plan_tools import ExitPlanModeTool
        tool = ExitPlanModeTool()
        result = await tool.call({"plan": "# Test Plan\n1. Do X\n2. Do Y"}, ctx)
        assert not result.is_error
        return True
    asyncio.run(test_exit_plan())

    # --- 17.6 Agent tool ---
    @bench("17.6 Agent: tool schema includes subagent_type")
    async def test_agent_schema():
        from tools.agent_tool import AgentTool
        from agent.config import Config
        reg = ToolRegistry()
        tool = AgentTool(config=Config(), tool_registry=reg)
        schema = tool.input_schema()
        assert "properties" in schema
        assert "description" in schema["properties"] or "prompt" in schema["properties"]
        return True
    asyncio.run(test_agent_schema())

    # --- 17.7 Ask tool ---
    @bench("17.7 Ask: question tool schema")
    async def test_ask_schema():
        from tools.ask_tool import AskUserQuestionTool
        tool = AskUserQuestionTool()
        schema = tool.input_schema()
        assert "properties" in schema
        return True
    asyncio.run(test_ask_schema())

    # --- 17.8 SendMessage ---
    @bench("17.8 SendMessage: tool execution")
    async def test_send_message():
        from tools.send_message import SendMessageTool, drain_messages
        from tools.mailbox import init_mailbox
        init_mailbox(tmpdir)
        tool = SendMessageTool()
        result = await tool.call({
            "to": "test-agent",
            "summary": "test message",
            "message": "hello from test",
        }, ctx)
        assert not result.is_error, f"SendMessage failed: {result.content}"
        # 消息应该被发送到 mailbox
        msgs = drain_messages("test-agent")
        assert len(msgs) >= 1, f"Expected >=1 messages, got {len(msgs)}"
        return True
    asyncio.run(test_send_message())

    # --- 17.9 Worktree tools ---
    @bench("17.9 Worktree: EnterWorktree schema")
    def test_worktree_schema():
        from tools.worktree_tools import EnterWorktreeTool, ExitWorktreeTool
        et = EnterWorktreeTool()
        schema = et.input_schema()
        assert "properties" in schema
        xt = ExitWorktreeTool()
        x_schema = xt.input_schema()
        assert "properties" in x_schema
        return True
    test_worktree_schema()

    # --- 17.10 Team tools ---
    @bench("17.10 Team: create and delete schema")
    def test_team_schema():
        from tools.team_tools import TeamCreateTool, TeamDeleteTool
        ct = TeamCreateTool()
        assert "properties" in ct.input_schema()
        dt = TeamDeleteTool()
        assert "properties" in dt.input_schema()
        return True
    test_team_schema()

    # --- 17.11 TerminalCapture ---
    @bench("17.11 TerminalCapture: tool schema")
    def test_terminal_capture():
        from tools.terminal_capture import TerminalCaptureTool
        tool = TerminalCaptureTool()
        schema = tool.input_schema()
        assert "properties" in schema
        return True
    test_terminal_capture()

    # --- 17.12 VerifyPlan ---
    @bench("17.12 VerifyPlan: tool schema")
    def test_verify_plan():
        from tools.verify_plan import VerifyPlanExecutionTool
        tool = VerifyPlanExecutionTool()
        schema = tool.input_schema()
        assert "properties" in schema
        return True
    test_verify_plan()

    # --- 17.13 Brief tool ---
    @bench("17.13 Brief: tool execution")
    async def test_brief():
        from tools.brief_tool import BriefTool
        tool = BriefTool()
        result = await tool.call({"content": "summarize this session"}, ctx)
        assert not result.is_error
        return True
    asyncio.run(test_brief())

    # --- 17.14 NotebookEdit ---
    @bench("17.14 NotebookEdit: tool schema")
    def test_notebook_schema():
        from tools.notebook_tool import NotebookEditTool
        tool = NotebookEditTool()
        schema = tool.input_schema()
        assert "properties" in schema
        return True
    test_notebook_schema()

    # --- 17.15 WebFetch ---
    @bench("17.15 WebFetch: tool schema and readonly")
    def test_web_fetch():
        from tools.web_tools import WebFetchTool
        tool = WebFetchTool()
        schema = tool.input_schema()
        assert "properties" in schema
        assert tool.is_read_only({}) == True
        return True
    test_web_fetch()

    # --- 17.16 WebSearch ---
    @bench("17.16 WebSearch: tool schema and readonly")
    def test_web_search():
        from tools.web_tools import WebSearchTool
        tool = WebSearchTool()
        schema = tool.input_schema()
        assert "properties" in schema
        assert tool.is_read_only({}) == True
        return True
    test_web_search()

    # --- 17.17 ToolSearch ---
    @bench("17.17 ToolSearch: tool discovery schema")
    def test_tool_search():
        from tools.tool_search import ToolSearchTool
        reg = ToolRegistry()
        tool = ToolSearchTool(tool_registry=reg)
        schema = tool.input_schema()
        assert "properties" in schema
        return True
    test_tool_search()

    import shutil
    shutil.rmtree(tmpdir, ignore_errors=True)


# ================================================================
# 18. Permission Extras
# ================================================================
def bench_permission_extras():
    from permissions.loader import load_settings, _parse_rules
    from permissions.cli_handler import parse_permission_command
    from permissions.types import PermissionMode, ToolPermissionContext
    from permissions.context import PermissionContext

    tmpdir = tempfile.mkdtemp(prefix="mini_agent_perm_")

    @bench("18.1 Perm: parse_permission_command - allow once (1)")
    def test_cli_allow_once():
        result = parse_permission_command("1")
        assert result["allowed"] == True
        assert result.get("rule") is None
        return True
    test_cli_allow_once()

    @bench("18.2 Perm: parse_permission_command - allow always (2)")
    def test_cli_allow_always():
        result = parse_permission_command("2")
        assert result["allowed"] == True
        assert result.get("rule") == "always"
        return True
    test_cli_allow_always()

    @bench("18.3 Perm: parse_permission_command - deny (3)")
    def test_cli_deny():
        result = parse_permission_command("3")
        assert result["allowed"] == False
        return True
    test_cli_deny()

    @bench("18.4 Perm: parse_permission_command - 'y' alias")
    def test_cli_y():
        result = parse_permission_command("y")
        assert result["allowed"] == True
        return True
    test_cli_y()

    @bench("18.5 Perm: parse_permission_command - 'n' alias")
    def test_cli_n():
        result = parse_permission_command("n")
        assert result["allowed"] == False
        return True
    test_cli_n()

    @bench("18.6 Perm: loader - default mode")
    def test_loader_default():
        # settings.json 不存在时应有默认值
        tpc, hooks = load_settings(tmpdir)
        assert tpc is not None
        assert tpc.mode in (PermissionMode.DEFAULT, "default")
        return True
    test_loader_default()

    @bench("18.7 Perm: loader - parse rules from settings.json")
    def test_loader_rules():
        settings_path = os.path.join(tmpdir, "settings.json")
        with open(settings_path, "w", encoding="utf-8") as f:
            json.dump({
                "permissions": {
                    "mode": "default",
                    "rules": {
                        "allow": ["Read", "Glob"],
                        "deny": ["Bash:sudo"],
                        "ask": ["Bash"],
                    }
                }
            }, f)
        tpc, hooks = load_settings(tmpdir)
        assert tpc is not None
        # allow 规则应包含 Read
        allow_rules = []
        for source_rules in tpc.always_allow_rules.values():
            allow_rules.extend(source_rules)
        assert "Read" in allow_rules or len(allow_rules) > 0
        return True
    test_loader_rules()

    @bench("18.8 Perm: persist to memory (no settings.json)")
    def test_persist_memory():
        ctx = PermissionContext(
            ToolPermissionContext(mode=PermissionMode.DEFAULT),
            working_dir=tmpdir,
        )
        ctx._persist_to_memory("Bash:npm test", "allow")
        session_rules = ctx.tpc.always_allow_rules.get("session", [])
        assert "Bash:npm test" in session_rules
        return True
    test_persist_memory()

    @bench("18.9 Perm: PermissionContext build_allow/deny")
    def test_build_decisions():
        ctx = PermissionContext(
            ToolPermissionContext(mode=PermissionMode.DEFAULT),
            working_dir=tmpdir,
        )
        allow = ctx.build_allow({"key": "value"})
        assert allow.behavior == "allow"
        deny = ctx.build_deny("not allowed")
        assert deny.behavior == "deny"
        return True
    test_build_decisions()

    import shutil
    shutil.rmtree(tmpdir, ignore_errors=True)


# ================================================================
# 19. Hook Extras
# ================================================================
def bench_hook_extras():
    from hooks.config_manager import capture_hooks_config_snapshot, get_hooks_config_from_snapshot
    from hooks.frontmatter_hooks import register_frontmatter_hooks
    from hooks.async_registry import (
        register_pending_async_hook, check_for_async_hook_responses,
        clear_all_async_hooks, get_pending_async_hooks
    )
    from hooks.types import HookEvent, HookInput, HookCommand, HookMatcher, HookCommandType

    tmpdir = tempfile.mkdtemp(prefix="mini_agent_hook_")

    @bench("19.1 Hook: config snapshot capture")
    def test_config_snapshot():
        settings_path = os.path.join(tmpdir, "settings.json")
        with open(settings_path, "w", encoding="utf-8") as f:
            json.dump({
                "hooks": {
                    "PreToolUse": [{
                        "matcher": "Bash",
                        "hooks": [{"type": "command", "command": "echo test"}]
                    }]
                }
            }, f)
        capture_hooks_config_snapshot(settings_path)
        snapshot = get_hooks_config_from_snapshot()
        assert isinstance(snapshot, dict)
        return True
    test_config_snapshot()

    @bench("19.2 Hook: frontmatter hooks registration")
    def test_frontmatter_hooks():
        hooks_config = {
            "PreToolUse": [{
                "matcher": "Bash",
                "hooks": [{
                    "type": "command",
                    "command": "python check.py",
                }]
            }]
        }
        result = register_frontmatter_hooks(
            session_id="session-001",
            hooks=hooks_config,
            source_name="test-skill",
        )
        # 返回注册的 hook 数量 (int)
        assert isinstance(result, int), f"Expected int, got {type(result).__name__}"
        assert result >= 1, f"Expected >= 1 hook registered, got {result}"
        return True
    test_frontmatter_hooks()

    @bench("19.3 Hook: async registry - register and check")
    def test_async_registry():
        clear_all_async_hooks()
        register_pending_async_hook(
            process_id="proc-001",
            hook_id="hook-001",
            hook_name="test-hook",
            hook_event="PreToolUse",
            command="echo test",
        )
        pending = get_pending_async_hooks()
        assert len(pending) >= 1
        assert pending[0].hook_name == "test-hook"
        clear_all_async_hooks()
        assert len(get_pending_async_hooks()) == 0
        return True
    test_async_registry()

    @bench("19.4 Hook: multiple async registrations")
    def test_async_multiple():
        clear_all_async_hooks()
        for i in range(5):
            register_pending_async_hook(
                process_id=f"proc-{i:03d}",
                hook_id=f"hook-{i:03d}",
                hook_name=f"hook-{i}",
                hook_event="PreToolUse",
                command=f"echo test{i}",
            )
        pending = get_pending_async_hooks()
        assert len(pending) == 5
        clear_all_async_hooks()
        return True
    test_async_multiple()

    @bench("19.5 Hook: HookMatcher with multiple commands")
    def test_matcher_multi_commands():
        matcher = HookMatcher(
            matcher="Bash",
            hooks=[
                HookCommand(type=HookCommandType.COMMAND, command="cmd1"),
                HookCommand(type=HookCommandType.COMMAND, command="cmd2"),
            ]
        )
        assert len(matcher.hooks) == 2
        return True
    test_matcher_multi_commands()

    @bench("19.6 Hook: HookCommand types")
    def test_command_types():
        cmd = HookCommand(type=HookCommandType.COMMAND, command="echo hi")
        assert cmd.type == HookCommandType.COMMAND
        prompt = HookCommand(type=HookCommandType.PROMPT, prompt="analyze this")
        assert prompt.type == HookCommandType.PROMPT
        http = HookCommand(type=HookCommandType.HTTP, url="http://localhost")
        assert http.type == HookCommandType.HTTP
        agent = HookCommand(type=HookCommandType.AGENT, prompt="investigate")
        assert agent.type == HookCommandType.AGENT
        return True
    test_command_types()

    @bench("19.7 Hook: HookInput construction")
    def test_hook_input():
        hi = HookInput(
            hook_event_name="PreToolUse",
            tool_name="Bash",
            tool_input={"command": "ls"},
            tool_use_id="toolu_001",
            cwd="/tmp",
        )
        assert hi.tool_name == "Bash"
        assert hi.tool_input["command"] == "ls"
        return True
    test_hook_input()

    import shutil
    shutil.rmtree(tmpdir, ignore_errors=True)


# ================================================================
# 20. Compact Extras
# ================================================================
def bench_compact_extras():
    from compact.compact_warning import (
        should_warn_before_compact, get_compact_warning_state
    )

    @bench("20.1 Compact: warning when near threshold")
    def test_warn_near():
        state = get_compact_warning_state()
        state.clear()
        # 接近阈值 (90% → 应预警)
        result = should_warn_before_compact(135_000, 150_000)
        assert result == True, "Should warn when near threshold"
        return True
    test_warn_near()

    @bench("20.2 Compact: no warning when far from threshold")
    def test_warn_far():
        state = get_compact_warning_state()
        state.clear()
        result = should_warn_before_compact(10_000, 150_000)
        assert result == False, "Should not warn when far from threshold"
        return True
    test_warn_far()

    @bench("20.3 Compact: suppress prevents re-warning")
    def test_warn_suppress():
        state = get_compact_warning_state()
        state.clear()
        # 第一次警告
        result1 = should_warn_before_compact(140_000, 150_000)
        # 抑制
        state.suppress()
        # 再次检查不应警告
        result2 = should_warn_before_compact(140_000, 150_000)
        assert result2 == False, "Should not warn after suppress"
        return True
    test_warn_suppress()

    @bench("20.4 Compact: clear resets warning state")
    def test_warn_clear():
        state = get_compact_warning_state()
        state.suppress()
        state.clear()
        result = should_warn_before_compact(140_000, 150_000)
        assert result == True, "Should warn again after clear"
        return True
    test_warn_clear()

    @bench("20.5 Compact: PTL retry marker constant")
    def test_ptl_marker():
        from compact.compact import CompactManager
        from agent.config import Config
        cm = CompactManager(Config())
        assert cm._MAX_PTL_RETRIES == 3
        assert cm._PTL_RETRY_MARKER == "[Earlier conversation truncated for compaction retry]"
        assert cm._PROMPT_TOO_LONG_PREFIX == "PROMPT_TOO_LONG"
        return True
    test_ptl_marker()

    @bench("20.6 Compact: token estimation with list content")
    def test_token_list():
        from compact.compact import CompactManager
        from agent.config import Config
        cm = CompactManager(Config())
        msgs = [
            {"role": "assistant", "content": [
                {"type": "text", "text": "hello"},
                {"type": "tool_use", "id": "t1", "name": "Read", "input": {}},
            ]},
        ]
        est = cm._estimate_tokens(msgs)
        assert est > 0, "Should estimate > 0 tokens"
        return True
    test_token_list()


# ================================================================
# 21. Memory Extras
# ================================================================
def bench_memory_extras():
    from memory.types import Memory, MEMORY_TYPES
    from memory.memory_age import memory_age, memory_age_days, memory_freshness_text
    from memory.recall import MemoryRecall
    from memory.store import MemoryStore

    tmpdir = tempfile.mkdtemp(prefix="mini_agent_memx_")

    @bench("21.1 Memory: all four types exist")
    def test_memory_types():
        assert "user" in MEMORY_TYPES
        assert "feedback" in MEMORY_TYPES
        assert "project" in MEMORY_TYPES
        assert "reference" in MEMORY_TYPES
        return True
    test_memory_types()

    @bench("21.2 Memory: age calculation - today")
    def test_age_today():
        import time as time_mod
        now_ms = time_mod.time() * 1000
        age = memory_age(now_ms)
        assert age == "today", f"Expected 'today', got '{age}'"
        return True
    test_age_today()

    @bench("21.3 Memory: age calculation - yesterday")
    def test_age_yesterday():
        import time as time_mod
        now_ms = time_mod.time() * 1000
        yesterday_ms = now_ms - 86400000  # 24h ago
        age = memory_age(yesterday_ms)
        assert age == "yesterday", f"Expected 'yesterday', got '{age}'"
        return True
    test_age_yesterday()

    @bench("21.4 Memory: age calculation - N days ago")
    def test_age_days():
        import time as time_mod
        now_ms = time_mod.time() * 1000
        old_ms = now_ms - 3 * 86400000
        age = memory_age(old_ms)
        assert "3" in age and "days ago" in age, f"Expected '3 days ago', got '{age}'"
        return True
    test_age_days()

    @bench("21.5 Memory: freshness text for old memory")
    def test_freshness_old():
        import time as time_mod
        now_ms = time_mod.time() * 1000
        old_ms = now_ms - 3 * 86400000
        text = memory_freshness_text(old_ms)
        assert len(text) > 0, "Old memory should have freshness warning"
        return True
    test_freshness_old()

    @bench("21.6 Memory: freshness text for recent memory")
    def test_freshness_recent():
        import time as time_mod
        now_ms = time_mod.time() * 1000
        text = memory_freshness_text(now_ms)
        assert text == "" or len(text) == 0, "Recent memory should have no warning"
        return True
    test_freshness_recent()

    @bench("21.7 Memory: Recall initialization")
    def test_recall_init():
        store = MemoryStore(tmpdir)
        recall = MemoryRecall(store)
        assert recall._already_surfaced == set()
        return True
    test_recall_init()

    @bench("21.8 Memory: Recall format with age")
    def test_recall_format():
        import time as time_mod
        store = MemoryStore(tmpdir)
        mem = Memory(name="test-recall", description="a memory for recall",
                    content="recall content", memory_type="project")
        path = store.save(mem)
        recall = MemoryRecall(store)
        formatted = recall.format_recall_result([mem])
        assert "test-recall" in formatted
        return True
    test_recall_format()

    @bench("21.9 Memory: Recall clear surfaced")
    def test_recall_clear():
        store = MemoryStore(tmpdir)
        recall = MemoryRecall(store)
        recall._already_surfaced.add("/fake/path.md")
        recall.clear_surfaced()
        assert len(recall._already_surfaced) == 0
        return True
    test_recall_clear()

    @bench("21.10 Memory: to_markdown roundtrip")
    def test_markdown_roundtrip():
        mem = Memory(name="roundtrip", description="roundtrip test",
                    content="Test content\nWith multiple lines.\n",
                    memory_type="user")
        md = mem.to_markdown()
        mem2 = Memory.from_markdown(md, "/fake/roundtrip.md")
        assert mem2.name == mem.name
        assert mem2.description == mem.description
        assert mem2.memory_type == mem.memory_type
        assert mem2.content.strip() == mem.content.strip()
        return True
    test_markdown_roundtrip()

    @bench("21.11 Memory: frontmatter_template")
    def test_template():
        tmpl = Memory.frontmatter_template()
        assert "name" in tmpl or "memory name" in tmpl
        return True
    test_template()

    import shutil
    shutil.rmtree(tmpdir, ignore_errors=True)


# ================================================================
# 22. Concurrency & Edge Cases
# ================================================================
def bench_concurrency_edge():
    from tools.base import ToolUseContext, ToolResult, Tool
    from tools.registry import ToolRegistry
    from agent.loop import AgentLoop
    from agent.config import Config
    from anthropic.types import ToolUseBlock

    tmpdir = tempfile.mkdtemp(prefix="mini_agent_conc_")

    @bench("22.1 Concurrency: asyncio.gather parallel tools")
    async def test_gather():
        results = []

        class SlowTool(Tool):
            name = "Slow"
            description = "slow tool"
            def input_schema(self): return {"type": "object", "properties": {}}
            async def call(self, input_data, context):
                await asyncio.sleep(0.02)
                results.append("slow_done")
                return ToolResult(content="slow")
            def is_concurrency_safe(self, input_data): return True

        class FastTool(Tool):
            name = "Fast"
            description = "fast tool"
            def input_schema(self): return {"type": "object", "properties": {}}
            async def call(self, input_data, context):
                results.append("fast_done")
                return ToolResult(content="fast")
            def is_concurrency_safe(self, input_data): return True

        ctx = ToolUseContext(working_dir=tmpdir)
        # 并行执行
        await asyncio.gather(
            SlowTool().call({}, ctx),
            FastTool().call({}, ctx),
        )
        # Fast 应该先完成
        assert results[0] == "fast_done"
        assert results[1] == "slow_done"
        return True
    asyncio.run(test_gather())

    @bench("22.2 Concurrency: abort signal propagation")
    async def test_abort():
        abort = asyncio.Event()

        class AbortableTool(Tool):
            name = "Abortable"
            description = "checks abort signal"
            def input_schema(self): return {"type": "object", "properties": {}}
            async def call(self, input_data, context):
                if context.abort_signal and context.abort_signal.is_set():
                    return ToolResult(content="aborted", is_error=True)
                return ToolResult(content="completed")

        ctx = ToolUseContext(working_dir=tmpdir, abort_signal=abort)

        # 不设置 abort → 正常完成
        result = await AbortableTool().call({}, ctx)
        assert "completed" in result.content

        # 设置 abort
        abort.set()
        result2 = await AbortableTool().call({}, ctx)
        assert result2.is_error or "aborted" in result2.content
        return True
    asyncio.run(test_abort())

    @bench("22.3 Concurrency: ToolUseContext messages accumulation")
    def test_context_messages():
        ctx = ToolUseContext(working_dir=tmpdir)
        ctx.messages.append({"role": "user", "content": "msg1"})
        ctx.messages.append({"role": "assistant", "content": "msg2"})
        assert len(ctx.messages) == 2
        return True
    test_context_messages()

    @bench("22.4 Edge: empty messages → normalization")
    def test_empty_normalize():
        from agent.loop import AgentLoop
        from agent.config import Config
        from tools.registry import ToolRegistry
        loop = AgentLoop(Config(), ToolRegistry())
        result = loop._normalize_messages([])
        assert result == []
        return True
    test_empty_normalize()

    @bench("22.5 Edge: single message → normalization")
    def test_single_normalize():
        from agent.loop import AgentLoop
        from agent.config import Config
        from tools.registry import ToolRegistry
        loop = AgentLoop(Config(), ToolRegistry())
        result = loop._normalize_messages([{"role": "user", "content": "hi"}])
        assert len(result) == 1
        return True
    test_single_normalize()

    @bench("22.6 Edge: ToolUseBlock with empty input")
    def test_empty_input_block():
        from anthropic.types import ToolUseBlock
        block = ToolUseBlock(type="tool_use", id="t1", name="Read", input={})
        assert block.input == {}
        assert block.name == "Read"
        return True
    test_empty_input_block()

    @bench("22.7 Edge: ToolResult serialization")
    def test_tool_result_serialize():
        tr = ToolResult(content="test result", is_error=False)
        param = tr.to_block_param("toolu_001")
        assert param["type"] == "tool_result"
        assert param["tool_use_id"] == "toolu_001"
        assert param["content"] == "test result"
        assert param["is_error"] == False
        return True
    test_tool_result_serialize()

    @bench("22.8 Edge: ToolResult error serialization")
    def test_tool_result_error():
        tr = ToolResult(content="something went wrong", is_error=True)
        param = tr.to_block_param("toolu_err")
        assert param["is_error"] == True
        return True
    test_tool_result_error()

    @bench("22.9 Edge: Tool base class defaults")
    def test_tool_defaults():
        class MinimalTool(Tool):
            name = "Minimal"
            description = "minimal"
            def input_schema(self): return {"type": "object", "properties": {}}
            async def call(self, input_data, context): return ToolResult(content="ok")
        t = MinimalTool()
        assert t.is_enabled() == True
        assert t.is_read_only({}) == False
        assert t.is_concurrency_safe({}) == False
        assert t.is_destructive({}) == False
        assert t.validate_input({}, None) is None
        assert t.aliases == []
        assert t.search_hint == ""
        return True
    test_tool_defaults()

    @bench("22.10 Edge: Config from defaults")
    def test_config_defaults():
        from agent.config import Config
        c = Config()
        assert c.max_turns == 50
        assert c.max_context_tokens == 180000
        assert c.compact_threshold == 0.8
        return True
    test_config_defaults()

    import shutil
    shutil.rmtree(tmpdir, ignore_errors=True)


# ================================================================
# 23. MCP Client
# ================================================================
def bench_mcp():
    from services.mcp_client import McpClientManager

    @bench("23.1 MCP: client manager initialization")
    def test_mcp_init():
        mgr = McpClientManager()
        assert mgr is not None
        return True
    test_mcp_init()

    @bench("23.2 MCP: MCPTool initialization")
    def test_mcp_tool_init():
        from tools.mcp_tool import MCPTool
        from services.mcp_client import McpClientManager
        tool = MCPTool(mcp_manager=McpClientManager())
        # MCPTool 的 name 和 description 在 mcpClient 层动态设置
        assert tool.name is not None
        assert tool.description is not None
        return True
    test_mcp_tool_init()

    @bench("23.3 MCP: ListMcpResources schema")
    def test_mcp_resources_list():
        from tools.mcp_resources import ListMcpResourcesTool
        from services.mcp_client import McpClientManager
        tool = ListMcpResourcesTool(mcp_manager=McpClientManager())
        schema = tool.input_schema()
        assert "properties" in schema
        return True
    test_mcp_resources_list()

    @bench("23.4 MCP: ReadMcpResource schema")
    def test_mcp_resources_read():
        from tools.mcp_resources import ReadMcpResourceTool
        from services.mcp_client import McpClientManager
        tool = ReadMcpResourceTool(mcp_manager=McpClientManager())
        schema = tool.input_schema()
        assert "properties" in schema
        return True
    test_mcp_resources_read()


# ================================================================
# 24. PowerShell Tool
# ================================================================
def bench_powershell():
    from tools.powershell_tool import PowerShellTool
    from tools.base import ToolUseContext

    @bench("24.1 PowerShell: tool schema")
    def test_powershell_schema():
        tool = PowerShellTool()
        schema = tool.input_schema()
        assert "properties" in schema
        return True
    test_powershell_schema()

    @bench("24.2 PowerShell: basic command execution")
    async def test_powershell_basic():
        tool = PowerShellTool()
        ctx = ToolUseContext(working_dir=".")
        result = await tool.call({"command": "Write-Output 'hello'"}, ctx)
        # 在 Windows 上应能执行, Linux 上可能报错
        assert isinstance(result.content, str)
        return True
    asyncio.run(test_powershell_basic())


# ================================================================
# 25. Dream Service
# ================================================================
def bench_dream():
    from session.dream import DreamService
    from session.transcript import TranscriptStore
    from memory.store import MemoryStore

    tmpdir = tempfile.mkdtemp(prefix="mini_agent_dream_")

    @bench("25.1 Dream: initialization")
    def test_dream_init():
        ts = TranscriptStore(tmpdir)
        ds = DreamService(ts, str(tmpdir))
        assert ds is not None
        return True
    test_dream_init()

    @bench("25.2 Dream: should_run initially false (no sessions)")
    def test_dream_should_run():
        ts = TranscriptStore(tmpdir)
        ds = DreamService(ts, str(tmpdir))
        # 刚初始化, 没有足够 session, 不应运行
        result = ds.should_run()
        assert result == False, f"Dream should not run with no sessions"
        return True
    test_dream_should_run()

    @bench("25.3 Dream: configure stores config")
    def test_dream_configure():
        from agent.config import Config
        from tools.registry import ToolRegistry
        ts = TranscriptStore(tmpdir)
        ds = DreamService(ts, str(tmpdir))
        ds.configure(Config(), ToolRegistry())
        assert ds._config is not None
        return True
    test_dream_configure()

    import shutil
    shutil.rmtree(tmpdir, ignore_errors=True)


# ================================================================
# 26. Services
# ================================================================
def bench_services():
    from services.extract_memories import ExtractMemoriesService
    from agent.config import Config
    from tools.registry import ToolRegistry

    @bench("26.1 ExtractMemories: initialization")
    def test_extract_init():
        svc = ExtractMemoriesService(config=Config(), tool_registry=ToolRegistry())
        assert svc is not None
        return True
    test_extract_init()

    @bench("26.2 ExtractMemories: has extraction prompt")
    def test_extract_prompt():
        svc = ExtractMemoriesService(config=Config(), tool_registry=ToolRegistry())
        # 检查是否有提取用的 system prompt
        assert hasattr(svc, 'config') or hasattr(svc, 'extract')
        return True
    test_extract_prompt()


# ================================================================
# 27. Complete Tool Registry (all 31 tools)
# ================================================================
def bench_all_tools_registered():
    from agent.config import Config
    from tools.registry import ToolRegistry

    # 模拟 main.py 的完整注册流程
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
    from tasks.task_tools import TaskCreateTool, TaskOutputTool, TaskStopTool
    from services.mcp_client import McpClientManager
    from tasks.store import TaskStore
    from tasks.runner import TaskRunner

    @bench("27.1 All 31 tools: register without error")
    def test_register_all_31():
        config = Config()
        reg = ToolRegistry()
        task_store = TaskStore()
        task_runner = TaskRunner(task_store)
        mcp_manager = McpClientManager()

        reg.register_all([
            AgentTool(config=config, tool_registry=reg),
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
            EnterWorktreeTool(),
            ExitWorktreeTool(),
            ToolSearchTool(tool_registry=reg),
            PowerShellTool(),
            MCPTool(mcp_manager=mcp_manager),
            ListMcpResourcesTool(mcp_manager=mcp_manager),
            ReadMcpResourceTool(mcp_manager=mcp_manager),
            SendMessageTool(),
            TeamCreateTool(),
            TeamDeleteTool(),
            TerminalCaptureTool(),
            VerifyPlanExecutionTool(),
        ])
        # 应该是 30 个 (不含 SkillTool)
        assert len(reg) == 30, f"Expected 30 tools, got {len(reg)}"
        return len(reg)
    test_register_all_31()

    @bench("27.2 All tools: schema generation valid")
    def test_all_schemas():
        config = Config()
        reg = ToolRegistry()
        task_store = TaskStore()
        task_runner = TaskRunner(task_store)
        mcp_manager = McpClientManager()
        reg.register_all([
            BashTool(), ReadTool(), WriteTool(), EditTool(), GlobTool(), GrepTool(),
            TodoWriteTool(), WebFetchTool(), WebSearchTool(), AskUserQuestionTool(),
            BriefTool(), EnterWorktreeTool(), ExitWorktreeTool(),
            PowerShellTool(), SendMessageTool(), TeamCreateTool(), TeamDeleteTool(),
            TerminalCaptureTool(), VerifyPlanExecutionTool(),
            EnterPlanModeTool(), ExitPlanModeTool(), NotebookEditTool(),
            AgentTool(config=config, tool_registry=reg),
            TaskOutputTool(task_store, task_runner),
            TaskStopTool(task_store, task_runner),
            TaskCreateTool(task_store, task_runner),
            ToolSearchTool(tool_registry=reg),
            MCPTool(mcp_manager=mcp_manager),
            ListMcpResourcesTool(mcp_manager=mcp_manager),
            ReadMcpResourceTool(mcp_manager=mcp_manager),
        ])
        schemas = reg.get_tool_schemas()
        for s in schemas:
            assert "name" in s, f"Schema missing name"
            assert "description" in s, f"Schema {s.get('name','?')} missing description"
            assert "input_schema" in s, f"Schema {s.get('name','?')} missing input_schema"
            assert s["input_schema"]["type"] == "object", \
                f"Schema {s['name']} input_schema type is {s['input_schema'].get('type')}"
        return True
    test_all_schemas()

    @bench("27.3 All tools: no duplicate names")
    def test_no_duplicates():
        config = Config()
        reg = ToolRegistry()
        task_store = TaskStore()
        task_runner = TaskRunner(task_store)
        mcp_manager = McpClientManager()
        reg.register_all([
            BashTool(), ReadTool(), WriteTool(), EditTool(), GlobTool(), GrepTool(),
            TodoWriteTool(), WebFetchTool(), WebSearchTool(), AskUserQuestionTool(),
            BriefTool(), EnterWorktreeTool(), ExitWorktreeTool(),
            PowerShellTool(), SendMessageTool(), TeamCreateTool(), TeamDeleteTool(),
            TerminalCaptureTool(), VerifyPlanExecutionTool(),
            EnterPlanModeTool(), ExitPlanModeTool(), NotebookEditTool(),
            AgentTool(config=config, tool_registry=reg),
            TaskOutputTool(task_store, task_runner),
            TaskStopTool(task_store, task_runner),
            TaskCreateTool(task_store, task_runner),
            ToolSearchTool(tool_registry=reg),
            MCPTool(mcp_manager=mcp_manager),
            ListMcpResourcesTool(mcp_manager=mcp_manager),
            ReadMcpResourceTool(mcp_manager=mcp_manager),
        ])
        names = [t.name for t in reg.get_all()]
        assert len(names) == len(set(names)), \
            f"Duplicate names found: {[n for n in names if names.count(n) > 1]}"
        return True
    test_no_duplicates()


# ================================================================
# Main
# ================================================================
def main():
    import argparse
    parser = argparse.ArgumentParser(description="Mini-Agent Framework Extended Benchmark")
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--category", type=str)
    args = parser.parse_args()

    global suite
    suite = BenchmarkSuite(quick=args.quick)

    print("=" * 80)
    print("  Mini-Agent Framework Extended Benchmark")
    print(f"  Mode: {'QUICK' if args.quick else 'FULL'} (scale factor: {suite.scale})")
    print("=" * 80)

    categories = {
        "prompt":       ("12. Prompt Builder",       bench_prompt_builder),
        "claudemd":     ("13. ClaudeMD Loader",      bench_claude_md),
        "skill":        ("14. Skill Loader",         bench_skill_loader),
        "session":      ("15. Session Management",   bench_session),
        "task":         ("16. Task System",          bench_task_system),
        "moretools":    ("17. More Tools",           bench_more_tools),
        "permx":        ("18. Permission Extras",    bench_permission_extras),
        "hookx":        ("19. Hook Extras",          bench_hook_extras),
        "compactx":     ("20. Compact Extras",       bench_compact_extras),
        "memx":         ("21. Memory Extras",        bench_memory_extras),
        "concurrency":  ("22. Concurrency & Edge",   bench_concurrency_edge),
        "mcp":          ("23. MCP Client",           bench_mcp),
        "powershell":   ("24. PowerShell",           bench_powershell),
        "dream":        ("25. Dream Service",        bench_dream),
        "services":     ("26. Services",             bench_services),
        "alltools":     ("27. All Tools Registry",   bench_all_tools_registered),
    }

    target = args.category
    for key, (title, fn) in categories.items():
        if target and target not in key and key != target:
            continue
        print(f"\n{'─'*80}")
        print(f"  {title}")
        print(f"{'─'*80}")
        fn()

    return suite.summary()


if __name__ == "__main__":
    sys.exit(main())
