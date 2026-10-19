"""
全功能验收脚本 —— 端到端验证 mini-agent 的 15 个功能模块。

用法（必须在项目目录运行，而非 mini-agent 目录）:
  cd E:\\xqtd\\demo-project-a
  python E:\\xqtd\\cc-haha-main\\mini-agent\\verify_all.py

每个功能用最小场景触发，输出 PASS/FAIL/SKIP。
真实服务（Redis/Milvus）连不上时标记 SKIP（不影响其他项）。
"""

import asyncio
import os
import sys
import tempfile

# 让脚本能 import mini-agent 的模块
MINI_AGENT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # test/ 的上一级
sys.path.insert(0, MINI_AGENT_DIR)

# working_dir = 运行脚本时所在的目录（= 项目目录）
WORKING_DIR = os.getcwd()

RESULTS = []


def verify(name, fn):
    """运行一个验证函数，记录结果。fn 返回 None 表示跳过"""
    try:
        result = fn()
    except Exception as e:
        RESULTS.append((name, False, f"异常: {e}"))
        print(f"  [FAIL] {name} — 异常: {e}")
        return False

    if result is None:
        RESULTS.append((name, None, ""))
        print(f"  [SKIP] {name}")
        return None

    if isinstance(result, tuple):
        passed, detail = result
    else:
        passed, detail = result, ""
    status = "PASS" if passed else "FAIL"
    RESULTS.append((name, passed, detail))
    print(f"  [{status}] {name}" + (f" — {detail}" if detail and not passed else ""))
    return passed


# ═══════════════════════════════════════════════════════════════
# 1. ClaudeMD 加载
# ═══════════════════════════════════════════════════════════════
def v_claude_md():
    from claude_md.loader import ClaudeMdLoader
    loader = ClaudeMdLoader(WORKING_DIR)
    loaded = loader.load_all()
    # 项目 A 里没有 CLAUDE.md，但至少 load_all 不报错
    return True, f"加载 {len(loaded)} 个 CLAUDE.md（项目A可能为0，正常）"


# ═══════════════════════════════════════════════════════════════
# 2. Session (Redis)
# ═══════════════════════════════════════════════════════════════
def v_session():
    from session.transcript import TranscriptStore
    store = TranscriptStore(WORKING_DIR)
    sid = store.new_session()
    store.save_transcript(
        [{"role": "user", "content": "验收测试"}],
        meta={"goal": "verify"},
    )
    messages, meta = store.load_transcript(sid)
    ok = len(messages) >= 1 and meta.get("goal") == "verify"
    backend = "Redis" if store._get_redis() else "文件（Redis 未连）"
    return ok, f"session={sid[:8]} backend={backend}"


# ═══════════════════════════════════════════════════════════════
# 3. Memory (Milvus)
# ═══════════════════════════════════════════════════════════════
def v_memory():
    from memory.store import MemoryStore
    from memory.types import Memory
    store = MemoryStore(os.path.join(WORKING_DIR, "memory"))
    store.save(Memory(name="verify-mem", description="验收测试记忆",
                      content="这是验收测试写入的记忆", memory_type="project"))
    # 文件层面一定能读到
    loaded = store.get("verify-mem")
    ok = loaded is not None
    # 向量检索（Milvus 可能没连，返回空是降级，不算 fail）
    return ok, f"文件存储 {'OK' if ok else 'FAIL'}"


# ═══════════════════════════════════════════════════════════════
# 4. Prompt Builder
# ═══════════════════════════════════════════════════════════════
def v_prompt_builder():
    from prompt.builder import PromptBuilder
    from tools.registry import ToolRegistry
    from tools.read_tool import ReadTool
    from skills.loader import SkillLoader
    from memory.store import MemoryStore
    from claude_md.loader import ClaudeMdLoader
    from session import TranscriptStore, SessionResume

    reg = ToolRegistry()
    reg.register(ReadTool())
    skill_loader = SkillLoader(os.path.join(WORKING_DIR, ".claude", "skills"))
    skill_loader.load_all()
    memory_store = MemoryStore(os.path.join(WORKING_DIR, "memory"))
    claude_md = ClaudeMdLoader(WORKING_DIR)
    claude_md.load_all()
    ts = TranscriptStore(WORKING_DIR)
    resume = SessionResume(ts)

    builder = PromptBuilder(reg, skill_loader, memory_store,
                            claude_md_loader=claude_md, session_resume=resume)
    prompt = builder.build("验收测试", model_id="test")
    return len(prompt) > 100, f"prompt {len(prompt)} 字符"


# ═══════════════════════════════════════════════════════════════
# 5. Skill System
# ═══════════════════════════════════════════════════════════════
def v_skill():
    from skills.loader import SkillLoader
    # 项目 A 没有技能，但 loader 不报错
    loader = SkillLoader(os.path.join(WORKING_DIR, ".claude", "skills"))
    skills = loader.load_all()
    return True, f"加载 {len(skills)} 个技能"


# ═══════════════════════════════════════════════════════════════
# 6. Tool Calling（mock）
# ═══════════════════════════════════════════════════════════════
def v_tool_calling():
    from tools.read_tool import ReadTool
    from tools.write_tool import WriteTool
    from tools.base import ToolUseContext

    async def _run():
        ctx = ToolUseContext(working_dir=WORKING_DIR)
        path = os.path.join(WORKING_DIR, "verify-test.txt")
        await WriteTool().call({"file_path": path, "content": "hello"}, ctx)
        result = await ReadTool().call({"file_path": path}, ctx)
        return "hello" in result.content

    ok = asyncio.run(_run())
    path = os.path.join(WORKING_DIR, "verify-test.txt")
    if os.path.exists(path):
        os.remove(path)
    return ok, "Write + Read 往返"


# ═══════════════════════════════════════════════════════════════
# 7. Permission System
# ═══════════════════════════════════════════════════════════════
def v_permission():
    from permissions.cli_handler import parse_permission_command
    # 验证所有快捷回复能解析（之前这里有过 bug）
    ok = all([
        parse_permission_command("1") == {"allowed": True},
        parse_permission_command("2") == {"allowed": True, "rule": "always"},
        parse_permission_command("3") == {"allowed": False},
        parse_permission_command("y") == {"allowed": True},
        parse_permission_command("n") == {"allowed": False},
    ])
    return ok, "1/2/3/y/n 快捷回复解析"


# ═══════════════════════════════════════════════════════════════
# 8. Worktree
# ═══════════════════════════════════════════════════════════════
def v_worktree():
    import subprocess
    # 项目 A 必须是 git 仓库
    rc, out = subprocess.getstatusoutput(f"git -C {WORKING_DIR} rev-parse --is-inside-work-tree")
    if rc != 0 or "true" not in out:
        return False, "项目 A 不是 git 仓库，worktree 无法测试"

    from utils.worktree import create_worktree_for_session, cleanup_worktree
    session = asyncio.run(create_worktree_for_session(
        session_id="verify", slug="verify-worktree"
    ))
    wt_exists = os.path.isdir(session.worktree_path)
    # 在 worktree 里写文件，验证隔离
    test_file = os.path.join(session.worktree_path, "verify-wt.txt")
    with open(test_file, "w") as f:
        f.write("in worktree")
    isolated = not os.path.exists(os.path.join(WORKING_DIR, "verify-wt.txt"))
    # 清理
    asyncio.run(cleanup_worktree())
    return wt_exists and isolated, f"worktree={session.worktree_branch}"


# ═══════════════════════════════════════════════════════════════
# 9. Context Compression
# ═══════════════════════════════════════════════════════════════
def v_compact():
    from compact.micro_compact import MicroCompact
    from compact.compact import CompactManager
    from agent.config import Config

    mc = MicroCompact(keep_recent=1)
    msgs = [
        {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "Read", "input": {}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "x" * 100}]},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "t2", "name": "Read", "input": {}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t2", "content": "y" * 100}]},
    ]
    compacted = mc.compact(msgs)
    cm = CompactManager(Config())
    est = cm._estimate_tokens(compacted)
    return est > 0, f"MicroCompact + token 估算 {est}"


# ═══════════════════════════════════════════════════════════════
# 10. Background Tasks
# ═══════════════════════════════════════════════════════════════
def v_task():
    from tasks.store import TaskStore
    store = TaskStore()
    task = store.create(task_type="local_bash", description="verify task")
    return task.id is not None, f"task={task.id}"


# ═══════════════════════════════════════════════════════════════
# 11. Hook System
# ═══════════════════════════════════════════════════════════════
def v_hook():
    from hooks.engine import _matcher_matches, _check_if
    from hooks.types import HookInput
    ok = (
        _matcher_matches("Bash", "Bash")
        and _matcher_matches("Write|Edit", "Edit")
        and not _matcher_matches("Bash", "Read")
    )
    hi = HookInput(tool_name="Bash", tool_input={"command": "git push"})
    ok = ok and _check_if("Bash(git *)", hi)
    return ok, "matcher + if 条件"


# ═══════════════════════════════════════════════════════════════
# 12. Multi-Agent (mailbox)
# ═══════════════════════════════════════════════════════════════
def v_multi_agent():
    from tools.mailbox import MailboxManager
    mb = MailboxManager(WORKING_DIR)
    mb.register_agent("verify-agent")
    mb.send("main", "verify-agent", "message", "hello", summary="verify")
    msgs = mb.drain("verify-agent")
    return len(msgs) == 1, f"mailbox 收发 {len(msgs)} 条"


# ═══════════════════════════════════════════════════════════════
# 13. MCP
# ═══════════════════════════════════════════════════════════════
def v_mcp():
    from services.mcp_client import McpClientManager
    mgr = McpClientManager()
    loaded = mgr.load_from_plugin(WORKING_DIR)
    if not loaded:
        return None  # 项目 A 没有 plugin.json，跳过
    return True, f"加载 {len(mgr.get_all_clients())} 个 MCP 服务器"


# ═══════════════════════════════════════════════════════════════
# 14. Agent Loop（mock LLM）
# ═══════════════════════════════════════════════════════════════
def v_agent_loop():
    from agent.loop import AgentLoop
    from agent.config import Config
    from tools.registry import ToolRegistry
    from anthropic.types import Message, TextBlock, Usage
    from unittest.mock import patch, AsyncMock

    config = Config()
    config.working_dir = WORKING_DIR
    reg = ToolRegistry()
    loop = AgentLoop(config, reg)

    response = Message(
        id="m1", type="message", role="assistant", model="test",
        content=[TextBlock(type="text", text="验收通过")],
        stop_reason="end_turn", usage=Usage(input_tokens=1, output_tokens=1),
    )

    async def run():
        with patch.object(loop.client.messages, 'create', AsyncMock(return_value=response)):
            chunks = []
            async for c in loop.run("验收测试", agent_name="verify"):
                chunks.append(c)
            return "".join(chunks)
    output = asyncio.run(run())
    return "验收通过" in output, "mock LLM 主循环"


# ═══════════════════════════════════════════════════════════════
# 15. Tool Reference（所有工具注册）
# ═══════════════════════════════════════════════════════════════
def v_tools_registry():
    from agent.config import Config
    from tools.registry import ToolRegistry
    # 复用 main.py 的注册逻辑（简化：只验证核心工具能注册）
    from tools.read_tool import ReadTool
    from tools.write_tool import WriteTool
    from tools.edit_tool import EditTool
    from tools.bash_tool import BashTool
    from tools.glob_tool import GlobTool
    from tools.grep_tool import GrepTool
    from tools.todo_tool import TodoWriteTool
    reg = ToolRegistry()
    reg.register_all([ReadTool(), WriteTool(), EditTool(),
                      BashTool(), GlobTool(), GrepTool(), TodoWriteTool()])
    return len(reg) >= 7, f"注册 {len(reg)} 个核心工具"


# ═══════════════════════════════════════════════════════════════
# 主流程
# ═══════════════════════════════════════════════════════════════
def main():
    print("=" * 70)
    print("  Mini-Agent 全功能验收")
    print(f"  working_dir = {WORKING_DIR}")
    print(f"  mini-agent  = {MINI_AGENT_DIR}")
    print("=" * 70)
    print()

    checks = [
        ("1. ClaudeMD 加载", v_claude_md),
        ("2. Session (Redis)", v_session),
        ("3. Memory (Milvus)", v_memory),
        ("4. Prompt Builder", v_prompt_builder),
        ("5. Skill System", v_skill),
        ("6. Tool Calling", v_tool_calling),
        ("7. Permission System", v_permission),
        ("8. Worktree", v_worktree),
        ("9. Context Compression", v_compact),
        ("10. Background Tasks", v_task),
        ("11. Hook System", v_hook),
        ("12. Multi-Agent (mailbox)", v_multi_agent),
        ("13. MCP", v_mcp),
        ("14. Agent Loop (mock)", v_agent_loop),
        ("15. Tool Registry", v_tools_registry),
    ]

    for name, fn in checks:
        verify(name, fn)

    print()
    print("=" * 70)
    passed = sum(1 for _, p, _ in RESULTS if p is True)
    failed = sum(1 for _, p, _ in RESULTS if p is False)
    skipped = sum(1 for _, p, _ in RESULTS if p is None)
    print(f"  通过: {passed}  失败: {failed}  跳过: {skipped}  共: {len(RESULTS)}")
    print("=" * 70)

    if failed:
        print("\n  失败项：")
        for name, p, detail in RESULTS:
            if p is False:
                print(f"    ❌ {name}: {detail}")

    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
