"""
综合演示 —— 一次跑完覆盖 mini-agent 的主要能力，用真实 LLM。

跑之前建议先 `python clear_storage.py` 清空 Redis/Milvus，
这样跑完后数据库里只有这次演示产生的数据。

用法:
  python demo_showcase.py

演示目标项目: E:/xqtd/demo-project-a（不污染 mini-agent 自身目录）

覆盖的能力:
  1. 参数校验兜底      —— 非法参数在执行前被拦下（不调 LLM）
  2. 主循环 + 工具调用  —— 让 Agent 读文件、改代码
  3. 后台子 Agent 并行  —— 3 个子 Agent 同时跑，对比串行耗时
  4. 记忆提取 + 去重    —— 写记忆、重复内容跳过、召回打点
  5. Session 持久化     —— transcript 落盘 + Redis 双写
  6. Worktree 隔离      —— 建隔离区、改文件、看主目录不受影响
  7. 压缩失败兜底       —— 摘要失败时上下文原样保留（不调 LLM）
  8. mailbox 并发安全   —— 多线程收发不丢消息（不调 LLM）
"""

import asyncio
import os
import shutil
import sys
import time
from pathlib import Path

# 脚本在 test/ 下，项目根是上一级
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8")

DEMO_DIR = r"E:\xqtd\demo-project-a"


def banner(n, title):
    print()
    print("=" * 68)
    print(f"  {n}. {title}")
    print("=" * 68)


def sub(msg):
    print(f"  {msg}")


# ================================================================
async def phase1_validation(loop, ctx):
    banner(1, "参数校验兜底 —— 非法参数在执行前被拦下")
    from tools.bash_tool import BashTool
    from tools.read_tool import ReadTool

    cases = [
        (BashTool(), {"command": "ls", "timeout": "30s"}, "timeout 传字符串"),
        (ReadTool(), {"file_path": "README.md", "offset": -5}, "offset 传负数"),
        (ReadTool(), {}, "漏传必填字段"),
    ]
    for tool, inp, label in cases:
        err = await loop._validate_tool_input(tool, inp, ctx)
        sub(f"{label:16} → {err}")
    ok = await loop._validate_tool_input(
        ReadTool(), {"file_path": "README.md", "offset": 0, "limit": 5}, ctx)
    sub(f"{'合法参数':16} → 放行 ({ok})")


# ================================================================
async def phase2_agent_loop(loop):
    banner(2, "主循环 + 工具调用 —— 让 Agent 读文件并改代码")
    src = Path(DEMO_DIR, "src", "main.py")
    sub(f"改动前 src/main.py: {src.read_text(encoding='utf-8')!r}")

    t0 = time.monotonic()
    out = []
    async for chunk in loop.run(
        "读取 src/main.py，把 PORT 从 3000 改成 8080。只改这一处，不要动别的。"
    ):
        out.append(chunk)
    elapsed = time.monotonic() - t0

    sub(f"改动后 src/main.py: {src.read_text(encoding='utf-8')!r}")
    sub(f"耗时 {elapsed:.1f}s")
    text = "".join(out)
    tools_used = [ln for ln in text.splitlines() if ln.startswith("[Executing")]
    sub(f"工具调用轨迹: {' → '.join(t.strip('[]') for t in tools_used) or '(无)'}")
    return text


# ================================================================
async def phase3_background_agents(loop, registry, task_store):
    banner(3, "后台子 Agent 并行 —— 本次改动的核心")
    from tools.base import ToolUseContext

    agent_tool = registry.get("Agent")
    ctx = ToolUseContext(working_dir=DEMO_DIR)

    tasks = [
        ("统计 README", "数一下 README.md 有多少行，只回答数字。"),
        ("统计 main.py", "数一下 src/main.py 有多少行，只回答数字。"),
        ("列出文件", "列出项目根目录下的文件名，用逗号分隔。"),
    ]

    t0 = time.monotonic()
    ids = []
    for desc, prompt in tasks:
        r = await agent_tool.call({"description": desc, "prompt": prompt}, ctx)
        tid = [l for l in r.content.splitlines() if "Task ID:" in l]
        ids.append(tid[0].split(":")[1].strip() if tid else "?")
        sub(f"spawn「{desc}」→ {ids[-1]}")
    spawn_time = time.monotonic() - t0
    sub(f"3 次 spawn 总耗时 {spawn_time*1000:.0f}ms（立刻返回，不阻塞）")

    sub("等待 3 个子 Agent 并行完成...")
    t0 = time.monotonic()
    while not all(t.is_terminal() for t in task_store.list_all()) and time.monotonic() - t0 < 180:
        await asyncio.sleep(0.5)
    parallel_time = time.monotonic() - t0

    durations = []
    for t in task_store.list_all():
        d = (t.end_time or time.time()) - t.start_time
        durations.append(d)
        sub(f"  {t.id}  {t.status:9} {d:5.1f}s   {t.description}")
    serial = sum(durations)
    sub(f"并行墙钟 {parallel_time:.1f}s   串行需 {serial:.1f}s   省了 {serial - parallel_time:.1f}s")

    from tasks.framework import TaskPoller
    notes = TaskPoller(task_store).poll()
    sub(f"完成通知 {len(notes)} 条，形式={notes[0]['role'] if notes else '?'} "
        f"/ {type(notes[0]['content']).__name__ if notes else '?'}（普通文本，不是 tool_result）")
    if notes:
        for line in notes[0]["content"].splitlines()[:2]:
            sub(f"    {line}")
    return parallel_time, serial


# ================================================================
async def phase4_memory(memory_store):
    banner(4, "记忆：写入 → 去重 → 召回打点 → stale 判定")
    from memory.types import Memory
    from memory.usage import load_usage, mark_used, find_stale_candidates

    before = len(memory_store.load_all())
    sub(f"演示前已有记忆 {before} 条")

    m1 = Memory(name="demo-port-config", description="demo 项目端口配置",
                content="src/main.py 的 PORT 已从 3000 改为 8080。", memory_type="project")
    memory_store.save(m1)
    sub(f"写入 demo-port-config → 现有 {len(memory_store.load_all())} 条")

    # 同内容换名字重写
    m2 = Memory(name="port-config-again", description="换个名字重写一遍",
                content="src/main.py 的 PORT   已从 3000 改为 8080。 ", memory_type="project")
    path = memory_store.save(m2)
    sub(f"同内容换名再写 → 记忆数仍为 {len(memory_store.load_all())} 条，"
        f"返回已有文件 {Path(path).name}（签名去重生效）")

    # 内容不同 → 正常新增
    m3 = Memory(name="demo-stack", description="demo 项目技术栈",
                content="研究 Redis 短期记忆 + Milvus 长期记忆 + worktree 隔离。",
                memory_type="project")
    memory_store.save(m3)
    sub(f"写入不同内容 → {len(memory_store.load_all())} 条")

    # 召回打点
    mark_used(memory_store.memory_dir, ["demo-port-config", "demo-port-config", "demo-stack"])
    usage = load_usage(memory_store.memory_dir)
    for name, e in usage.items():
        sub(f"  usage: {name:22} 用过 {e['use_count']} 次")

    stale = find_stale_candidates(memory_store.memory_dir, list(usage))
    sub(f"stale 候选（60 天没召回）: {stale or '无（都是刚用过的）'}")


# ================================================================
async def phase5_session(transcript_store):
    banner(5, "Session 持久化 —— 文件 + Redis 双写")
    sid = transcript_store.session_id
    sub(f"session_id = {sid}")

    jsonl = list(Path(DEMO_DIR).glob("*.jsonl"))
    for f in jsonl:
        sub(f"转录文件 {f.name}  {f.stat().st_size} B")

    try:
        from session.redis_store import RedisStore
        rs = RedisStore()
        if rs.connected:
            msgs, meta = rs.load_transcript(sid)
            sub(f"Redis 读回 {len(msgs)} 条消息, meta.goal={str(meta.get('goal',''))[:40]!r}")
        else:
            sub("Redis 未连接（已降级到纯文件，不影响运行）")
    except Exception as e:
        sub(f"Redis 检查跳过: {e}")

    idx = Path(DEMO_DIR, "sessions", "index.json")
    sub(f"会话元数据 sessions/index.json 存在={idx.exists()}"
        + (f", {idx.stat().st_size} B" if idx.exists() else ""))


# ================================================================
async def phase6_worktree(registry):
    banner(6, "Worktree 隔离 —— 隔离区改文件，主目录不受影响")
    from tools.base import ToolUseContext
    ctx = ToolUseContext(working_dir=DEMO_DIR)

    enter = registry.get("EnterWorktree")
    exit_ = registry.get("ExitWorktree")
    if enter is None:
        sub("(未注册 Worktree 工具，跳过)")
        return

    r = await enter.call({"name": "demo-sprint"}, ctx)
    sub(r.content.splitlines()[0] if r.content else "(无输出)")

    wt = Path(DEMO_DIR, ".claude", "worktrees", "demo-sprint")
    if wt.is_dir():
        target = wt / "src" / "main.py"
        if target.exists():
            target.write_text('PORT = 9999\nAPI_KEY = "sk-fixed-in-worktree"\n', encoding="utf-8")
            sub(f"隔离区内改写 src/main.py → {target.read_text(encoding='utf-8')!r}")
        main_copy = Path(DEMO_DIR, "src", "main.py").read_text(encoding="utf-8")
        sub(f"主目录 src/main.py 仍为 → {main_copy!r}")

    r2 = await exit_.call({"action": "keep"}, ctx)
    sub(r2.content.splitlines()[0] if r2.content else "(无输出)")


# ================================================================
async def phase7_compact_resilience(config):
    banner(7, "压缩失败兜底 —— 摘要失败时上下文原样保留")
    from compact.compact import CompactManager
    from tools.base import ToolUseContext

    cm = CompactManager(config)
    msgs = []
    for i in range(6):
        msgs.append({"role": "user", "content": f"请求 {i}"})
        msgs.append({"role": "assistant", "id": f"m{i}",
                     "content": [{"type": "text", "text": f"回复 {i}"}]})
    ctx = ToolUseContext(working_dir=DEMO_DIR)
    ctx.messages = list(msgs)

    async def boom(_):
        return None      # 模拟网络失败后的返回值
    cm._generate_summary = boom

    out = await cm._do_compact(ctx, None)
    sub(f"摘要失败 → 消息数 {len(out.messages)}（压缩前 {len(msgs)}），内容一致={out.messages == msgs}")
    sub(f"连续失败计数 = {cm._consecutive_failures}/{cm._MAX_CONSECUTIVE_FAILURES}")
    await cm._do_compact(ctx, None)
    await cm._do_compact(ctx, None)
    sub(f"再失败两次 → 计数 {cm._consecutive_failures}，后续 check_and_compact 直接跳过（熔断）")

    zh = cm._estimate_tokens([{"role": "user", "content": "中" * 1000}])
    en = cm._estimate_tokens([{"role": "user", "content": "a" * 1000}])
    sub(f"token 估算：1000 中文字 ≈ {zh} token，1000 英文字符 ≈ {en} token")


# ================================================================
async def phase8_mailbox():
    banner(8, "mailbox 并发安全 —— 多线程收发不丢消息")
    import threading
    from tools.mailbox import get_mailbox

    mb = get_mailbox()
    if mb is None:
        sub("(mailbox 未初始化，跳过)")
        return

    N_SEND, PER = 8, 10
    received, lock, done = [], threading.Lock(), threading.Event()

    def sender(i):
        for j in range(PER):
            mb.send(f"s{i}", "demo-worker", "message", f"m-{i}-{j}")

    def drainer():
        while not done.is_set():
            got = mb.drain("demo-worker")
            if got:
                with lock:
                    received.extend(got)

    ds = [threading.Thread(target=drainer) for _ in range(3)]
    ts = [threading.Thread(target=sender, args=(i,)) for i in range(N_SEND)]
    for t in ds: t.start()
    for t in ts: t.start()
    for t in ts: t.join()
    done.set()
    for t in ds: t.join()
    received.extend(mb.drain("demo-worker"))

    uniq = {m.content for m in received}
    sub(f"{N_SEND} 个发送线程 × {PER} 条 + 3 个 drain 线程")
    sub(f"收到 {len(uniq)}/{N_SEND*PER} 条唯一消息 —— {'无丢失' if len(uniq)==N_SEND*PER else '丢消息了！'}")


# ================================================================
async def main():
    if not Path(DEMO_DIR).is_dir():
        print(f"演示目录不存在: {DEMO_DIR}")
        return 1

    from agent.config import Config
    import main as app

    config = Config.from_env()
    config.working_dir = DEMO_DIR
    # worktree 创建用的是 os.getcwd()，不切过去的话隔离区会建到 mini-agent 源码树里
    os.chdir(DEMO_DIR)
    # 切进 demo 项目再跑：worktree 工具用的是 os.getcwd() 而不是 context.working_dir，
    # 不 chdir 的话隔离区会建到 mini-agent 自己的目录里去。
    os.chdir(DEMO_DIR)

    print("=" * 68)
    print("  mini-agent 综合演示")
    print(f"  项目目录: {DEMO_DIR}")
    print(f"  模型:     {config.model_id}")
    print("=" * 68)

    (loop, registry, memory_store, task_store,
     dream_service, session_resume, extract_memories) = app.build_everything(config)

    from tools.base import ToolUseContext
    ctx = ToolUseContext(working_dir=DEMO_DIR)

    await phase1_validation(loop, ctx)
    await phase2_agent_loop(loop)
    await phase3_background_agents(loop, registry, task_store)
    await phase4_memory(memory_store)
    await phase5_session(loop.transcript_store)
    await phase6_worktree(registry)
    await phase7_compact_resilience(config)
    await phase8_mailbox()

    banner("✓", "演示完成 —— 产出文件都保留在 demo 项目里")
    for f in sorted(Path(DEMO_DIR).rglob("*")):
        if f.is_file() and ".git" not in f.parts and "__pycache__" not in f.parts:
            sub(f"{f.relative_to(DEMO_DIR)}  ({f.stat().st_size} B)")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
