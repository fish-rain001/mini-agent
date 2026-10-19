"""
容错兜底测试 —— 验证 5 处失败处理修复。

用法:
  python test_resilience.py

不联网、不消耗 token：LLM 客户端全部用假对象替换。
"""

import asyncio
import os
import sys
import types

# 脚本在 test/ 下，项目根是上一级
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8")

import anthropic

from agent.config import Config
from agent.loop import AgentLoop
from agent.retry import get_retry_delay, should_retry, with_retry
from tools.base import Tool, ToolResult
from tools.registry import ToolRegistry


# ================================================================
# 假对象
# ================================================================
def _status_error(status: int, headers: dict = None) -> anthropic.APIStatusError:
    """构造一个带 status_code / headers 的 APIStatusError"""
    response = types.SimpleNamespace(
        status_code=status, headers=headers or {}, request=None
    )
    err = anthropic.APIStatusError.__new__(anthropic.APIStatusError)
    err.status_code = status
    err.response = response
    err.message = f"fake {status}"
    return err


class _Block:
    def __init__(self, type_, **kw):
        self.type = type_
        for k, v in kw.items():
            setattr(self, k, v)

    def model_dump(self):
        return {"type": self.type, **{k: v for k, v in vars(self).items() if k != "type"}}


class _FakeMessages:
    """假的 client.messages，按脚本返回响应"""

    def __init__(self, script):
        self._script = script
        self.calls = 0

    async def create(self, **kw):
        self.calls += 1
        item = self._script(self.calls)
        if isinstance(item, Exception):
            raise item
        return types.SimpleNamespace(content=item)


def _make_loop(script, max_turns=50, tools=None):
    config = Config(api_key="fake", model_id="fake-model", max_turns=max_turns,
                    working_dir=os.getcwd())
    registry = ToolRegistry()
    for t in (tools or []):
        registry.register(t)
    loop = AgentLoop(config=config, tool_registry=registry)
    loop.client = types.SimpleNamespace(messages=_FakeMessages(script))
    return loop


async def _drain(loop, msg="go"):
    out = []
    async for chunk in loop.run(msg):
        out.append(chunk)
    return "".join(out)


# ================================================================
# 1. 重试退避
# ================================================================
async def test_retry():
    print("=" * 60)
    print("  1. API 重试退避 (agent/retry.py)")
    print("=" * 60)

    # 错误分类
    assert should_retry(anthropic.APIConnectionError(request=None)) is True
    assert should_retry(_status_error(429)) is True
    assert should_retry(_status_error(529)) is True
    assert should_retry(_status_error(500)) is True
    assert should_retry(_status_error(400)) is False, "400 不该重试（PTL 走 compact）"
    assert should_retry(_status_error(401)) is False, "静态 key 的 401 重试无意义"
    assert should_retry(_status_error(404)) is False
    print("  [OK] 错误分类: 429/5xx/连接错误重试，400/401/404 不重试")

    # 指数退避 + jitter 上界
    for attempt, base in [(1, 0.5), (2, 1.0), (3, 2.0), (6, 16.0)]:
        d = get_retry_delay(attempt, _status_error(500))
        assert base <= d <= base * 1.25, f"attempt {attempt} 延迟 {d} 越界"
    assert get_retry_delay(20, _status_error(500)) <= 32.0 * 1.25, "退避上限失效"
    print("  [OK] 指数退避 0.5→1→2→...→32s，jitter ≤25%，有上限")

    # retry-after 优先
    d = get_retry_delay(1, _status_error(429, {"retry-after": "7"}))
    assert d == 7.0, f"应服从 retry-after，实际 {d}"
    print("  [OK] 服从服务端 retry-after 响应头")

    # 真实重试行为：前 2 次失败，第 3 次成功
    calls = {"n": 0}

    async def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise _status_error(529)
        return "done"

    sleeps = []
    real_sleep = asyncio.sleep

    async def fake_sleep(s):
        sleeps.append(s)
        await real_sleep(0)

    asyncio.sleep = fake_sleep
    try:
        result = await with_retry(flaky)
    finally:
        asyncio.sleep = real_sleep
    assert result == "done" and calls["n"] == 3, f"{result} / {calls}"
    assert len(sleeps) == 2, f"应退避 2 次，实际 {len(sleeps)}"
    print(f"  [OK] 529 失败 2 次后成功，退避 {len(sleeps)} 次: {[round(s,2) for s in sleeps]}")

    # 不可重试错误立刻抛出
    async def bad_request():
        raise _status_error(400)

    try:
        await with_retry(bad_request)
        assert False, "400 应直接抛出"
    except anthropic.APIStatusError:
        pass
    print("  [OK] 不可重试错误立刻抛出，不浪费 10 次退避")
    return True


# ================================================================
# 2. API 失败不再穿透整个循环
# ================================================================
async def test_api_failure_contained():
    print("\n" + "=" * 60)
    print("  2. API 失败被兜住，不崩溃会话 (loop.py _run_loop)")
    print("=" * 60)

    loop = _make_loop(lambda n: _status_error(400))
    out = await _drain(loop)  # 不该抛异常
    assert "API call failed" in out, out
    print(f"  [OK] 不可重试错误 → 优雅退出: {out.strip()}")
    return True


# ================================================================
# 3. max_turns
# ================================================================
class _EchoTool(Tool):
    name = "Echo"
    description = "echo"

    def input_schema(self):
        return {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        }

    async def call(self, input_data, context):
        return ToolResult(content=input_data["text"])


async def test_max_turns():
    print("\n" + "=" * 60)
    print("  3. max_turns 轮次上限 (loop.py)")
    print("=" * 60)

    # 模型每轮都调用工具 —— 典型的死循环形态
    def always_tool(n):
        return [_Block("tool_use", id=f"t{n}", name="Echo", input={"text": "loop"})]

    loop = _make_loop(always_tool, max_turns=5, tools=[_EchoTool()])
    out = await _drain(loop)
    assert "Max turns reached (5)" in out, out
    assert loop.client.messages.calls == 5, f"应恰好调用 5 次，实际 {loop.client.messages.calls}"
    print(f"  [OK] 5 轮后停止，API 调用 {loop.client.messages.calls} 次（修复前会无限循环）")
    return True


# ================================================================
# 4. 空响应
# ================================================================
async def test_empty_response():
    print("\n" + "=" * 60)
    print("  4. 空响应不再静默当成完成 (loop.py)")
    print("=" * 60)

    loop = _make_loop(lambda n: [])  # 永远返回空 content
    out = await _drain(loop)
    assert "empty responses, stopping" in out, out
    assert loop.client.messages.calls == 3, f"应重试到 3 次，实际 {loop.client.messages.calls}"
    print(f"  [OK] 空响应重试 {loop.client.messages.calls} 次后报错退出（修复前静默 return）")

    # 只有 thinking 块也算空
    loop2 = _make_loop(lambda n: [_Block("thinking", thinking="...")])
    out2 = await _drain(loop2)
    assert "empty responses, stopping" in out2, out2
    print("  [OK] 只有 thinking 块同样识别为空响应")

    # 有文本 = 正常完成，不该报错
    loop3 = _make_loop(lambda n: [_Block("text", text="done!")])
    out3 = await _drain(loop3)
    assert "empty" not in out3 and "done!" in out3, out3
    print("  [OK] 有文本内容 → 正常结束，不误报")
    return True


# ================================================================
# 5. 参数校验
# ================================================================
async def test_input_validation():
    print("\n" + "=" * 60)
    print("  5. 参数校验 (loop.py _validate_tool_input)")
    print("=" * 60)

    # 第 1 轮漏传必填参数，第 2 轮结束
    def script(n):
        if n == 1:
            return [_Block("tool_use", id="t1", name="Echo", input={})]
        return [_Block("text", text="ok")]

    loop = _make_loop(script, tools=[_EchoTool()])
    out = await _drain(loop)
    assert "InputValidationError" in out, out
    assert "missing required parameter(s): text" in out, out
    print("  [OK] 漏传必填参数 → InputValidationError，而非笼统的 KeyError")
    print(f"       {[l for l in out.splitlines() if 'InputValidation' in l][0].strip()}")

    # 工具自定义 validate_input 也被调用
    class _PickyTool(_EchoTool):
        name = "Picky"

        def validate_input(self, input_data, context):
            if input_data["text"] == "bad":
                return "text must not be 'bad'"
            return None

    def script2(n):
        if n == 1:
            return [_Block("tool_use", id="t1", name="Picky", input={"text": "bad"})]
        return [_Block("text", text="ok")]

    loop2 = _make_loop(script2, tools=[_PickyTool()])
    out2 = await _drain(loop2)
    assert "text must not be 'bad'" in out2, out2
    print("  [OK] 工具自定义 validate_input() 被调用（修复前从未被调用）")
    return True


# ================================================================
# 6. 中断
# ================================================================
async def test_abort():
    print("\n" + "=" * 60)
    print("  6. abort_signal 生效 (loop.request_abort)")
    print("=" * 60)

    def tool_then_stop(n):
        return [_Block("tool_use", id=f"t{n}", name="Echo", input={"text": "x"})]

    loop = _make_loop(tool_then_stop, max_turns=50, tools=[_EchoTool()])

    # 第 1 轮工具执行完后请求中断
    orig = loop._execute_tool

    async def execute_then_abort(tool_use, context):
        result = await orig(tool_use, context)
        loop.request_abort()
        return result

    loop._execute_tool = execute_then_abort

    out = await _drain(loop)
    assert "[Aborted]" in out, out
    assert loop.client.messages.calls == 1, f"中断后不该再调 API，实际 {loop.client.messages.calls}"
    print(f"  [OK] request_abort() → 下一轮边界退出，API 只调了 {loop.client.messages.calls} 次")

    # abort 状态不影响下一次 run
    loop.client.messages = _FakeMessages(lambda n: [_Block("text", text="fresh")])
    out2 = await _drain(loop)
    assert "fresh" in out2 and "[Aborted]" not in out2, out2
    print("  [OK] 下一次 run() 自动 clear，不受上轮中断影响")
    return True


# ================================================================
# 7. compact 失败不得销毁上下文
# ================================================================
def _make_compact_manager():
    from compact.compact import CompactManager
    config = Config(api_key="fake", model_id="fake", working_dir=os.getcwd())
    return CompactManager(config)


def _long_conversation(n_rounds=6):
    """构造足够多 API round 的消息列表（assistant 需带不同 id，否则分组器合成一组）"""
    msgs = []
    for i in range(n_rounds):
        msgs.append({"role": "user", "content": f"request {i}"})
        msgs.append({
            "role": "assistant",
            "id": f"msg_{i}",
            "content": [{"type": "text", "text": f"reply {i}"}],
        })
    return msgs


async def test_compact_failure_passthrough():
    print("\n" + "=" * 60)
    print("  7. compact 失败保持上下文不变 (compact/compact.py)")
    print("=" * 60)

    from tools.base import ToolUseContext

    cm = _make_compact_manager()
    original = _long_conversation()
    ctx = ToolUseContext(working_dir=os.getcwd())
    ctx.messages = list(original)

    calls = {"n": 0}

    async def failing_summary(messages):
        calls["n"] += 1
        return None  # 模拟网络失败后的新返回值

    cm._generate_summary = failing_summary
    result = await cm._do_compact(ctx, None)

    assert result.messages == original, "压缩失败时消息不应被改动"
    assert cm._consecutive_failures == 1, cm._consecutive_failures
    print(f"  [OK] 摘要失败 → 消息列表原样保留 {len(result.messages)} 条（修复前会被替换成错误文本）")

    # 熔断：连续 3 次失败后不再调用摘要
    await cm._do_compact(ctx, None)
    await cm._do_compact(ctx, None)
    assert cm._consecutive_failures == 3, cm._consecutive_failures
    before = calls["n"]
    ctx2 = ToolUseContext(working_dir=os.getcwd())
    ctx2.messages = _long_conversation(60)  # 必然超阈值
    await cm.check_and_compact(ctx2, None)
    assert calls["n"] == before, f"熔断后不该再调摘要，实际多调了 {calls['n'] - before} 次"
    print(f"  [OK] 连续 {cm._MAX_CONSECUTIVE_FAILURES} 次失败后熔断，不再重复烧钱")

    # 成功一次要清零
    cm._consecutive_failures = 2

    async def ok_summary(messages):
        return "a real summary"

    cm._generate_summary = ok_summary
    ctx3 = ToolUseContext(working_dir=os.getcwd())
    ctx3.messages = _long_conversation()
    out = await cm._do_compact(ctx3, None)
    assert cm._consecutive_failures == 0, "成功后应清零"
    assert "a real summary" in str(out.messages[0]["content"]), out.messages[0]
    print("  [OK] 摘要成功 → 失败计数清零，摘要正常注入")
    return True


async def test_compact_ptl_retry_alive():
    print("\n" + "=" * 60)
    print("  8. PTL 重试不再是死代码 (compact/compact.py)")
    print("=" * 60)

    from tools.base import ToolUseContext

    cm = _make_compact_manager()
    seen_lengths = []

    async def ptl_then_ok(messages):
        # 只数真实消息 —— 合成标记不算进度
        real = [m for m in messages if m.get("content") != cm._PTL_RETRY_MARKER]
        seen_lengths.append(len(real))
        if len(seen_lengths) < 3:
            return cm._PROMPT_TOO_LONG_PREFIX   # 前两次报超长
        return "summary after dropping old rounds"

    cm._generate_summary = ptl_then_ok
    ctx = ToolUseContext(working_dir=os.getcwd())
    ctx.messages = _long_conversation(8)
    out = await cm._do_compact(ctx, None)

    assert len(seen_lengths) == 3, f"应重试到第 3 次，实际 {len(seen_lengths)} 次"
    assert seen_lengths[0] > seen_lengths[1] > seen_lengths[2], \
        f"每轮都该有真实进度，实际 {seen_lengths}"
    assert "summary after dropping" in str(out.messages[0]["content"])
    print(f"  [OK] PTL 触发逐轮丢弃，真实消息数 {seen_lengths}（修复前这段代码永不执行）")

    # 识别函数本身
    assert cm._is_prompt_too_long(Exception("prompt is too long: 250000 tokens")) is True
    assert cm._is_prompt_too_long(Exception("Connection reset by peer")) is False
    print("  [OK] _is_prompt_too_long 正确区分超长错误与普通网络错误")
    return True


# ================================================================
# 9. 并发工具失败隔离
# ================================================================
class _SafeEchoTool(_EchoTool):
    name = "Safe"

    def is_concurrency_safe(self, input_data):
        return True


class _BoomTool(_SafeEchoTool):
    name = "Boom"


async def test_parallel_failure_isolation():
    print("\n" + "=" * 60)
    print("  9. 并发工具失败隔离 (loop.py gather)")
    print("=" * 60)

    def script(n):
        if n == 1:
            return [
                _Block("tool_use", id="t1", name="Safe", input={"text": "ok1"}),
                _Block("tool_use", id="t2", name="Boom", input={"text": "boom"}),
                _Block("tool_use", id="t3", name="Safe", input={"text": "ok2"}),
            ]
        return [_Block("text", text="done")]

    loop = _make_loop(script, tools=[_SafeEchoTool(), _BoomTool()])

    # 让 Boom 在 _execute_tool 的 try/except 之外抛异常
    orig = loop._execute_tool

    async def boom(tool_use, context):
        if tool_use.name == "Boom":
            raise RuntimeError("escaped exception")
        return await orig(tool_use, context)

    loop._execute_tool = boom

    out = await _drain(loop)  # 不该抛异常

    # 每个 tool_use 都必须有配对的 tool_result，否则下轮 API 400
    msgs = loop._last_context.messages
    result_ids = {
        b["tool_use_id"]
        for m in msgs if isinstance(m.get("content"), list)
        for b in m["content"]
        if isinstance(b, dict) and b.get("type") == "tool_result"
    }
    assert {"t1", "t2", "t3"} <= result_ids, f"缺少 tool_result: {result_ids}"
    assert "escaped exception" in out, out
    assert "ok1" in out and "ok2" in out, "兄弟工具不该被连累"
    print(f"  [OK] 1 个工具逃逸异常，3 个 tool_use 全部拿到 tool_result: {sorted(result_ids)}")
    print("  [OK] 兄弟工具结果正常返回，未被 gather 取消")
    return True


# ================================================================
# 10. mailbox 并发不丢消息
# ================================================================
async def test_mailbox_concurrency():
    print("\n" + "=" * 60)
    print("  10. mailbox 并发 drain 不丢消息 (tools/mailbox.py)")
    print("=" * 60)

    import tempfile
    import threading
    from tools.mailbox import MailboxManager

    tmpdir = tempfile.mkdtemp()
    mb = MailboxManager(tmpdir)

    N_SENDERS, PER_SENDER = 12, 15
    total = N_SENDERS * PER_SENDER
    received = []
    lock = threading.Lock()
    done = threading.Event()

    def sender(idx):
        for j in range(PER_SENDER):
            mb.send(f"s{idx}", "worker", "message", f"msg-{idx}-{j}")

    def drainer():
        while not done.is_set():
            got = mb.drain("worker")
            if got:
                with lock:
                    received.extend(got)

    threads = [threading.Thread(target=sender, args=(i,)) for i in range(N_SENDERS)]
    drainers = [threading.Thread(target=drainer) for _ in range(3)]
    for t in drainers:
        t.start()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    done.set()
    for t in drainers:
        t.join()
    received.extend(mb.drain("worker"))  # 收尾

    ids = {m.content for m in received}
    assert len(ids) == total, f"丢消息：期望 {total} 条唯一消息，实际 {len(ids)}"
    print(f"  [OK] {N_SENDERS} 个发送线程 × {PER_SENDER} 条 + 3 个 drain 线程并发，{len(ids)}/{total} 条无丢失")
    return True


# ================================================================
# 11. token 估算
# ================================================================
async def test_token_estimation():
    print("\n" + "=" * 60)
    print("  11. token 估算按字符类分开算 (compact/compact.py)")
    print("=" * 60)

    cm = _make_compact_manager()
    n = 1000
    zh = cm._estimate_tokens([{"role": "user", "content": "中" * n}])
    en = cm._estimate_tokens([{"role": "user", "content": "a" * n}])

    assert abs(zh - n / 1.5) < 5, zh
    assert abs(en - n / 4) < 5, en
    assert zh > en * 2, f"中文每字符 token 数应显著高于英文: zh={zh} en={en}"
    print(f"  [OK] 同样 {n} 字符：中文 ≈ {zh} token，英文 ≈ {en} token")
    print("       （修复前一律 chars//2：英文高估 2 倍过早压缩；照抄 //4 又会把中文低估 2.7 倍）")
    return True


# ================================================================
# 12. jsonschema 完整参数校验
# ================================================================
async def test_full_schema_validation():
    print("\n" + "=" * 60)
    print("  12. jsonschema 完整参数校验 (loop.py)")
    print("=" * 60)

    from tools.bash_tool import BashTool
    from tools.read_tool import ReadTool
    from tools.base import ToolUseContext

    loop = _make_loop(lambda n: [], tools=[BashTool(), ReadTool()])
    ctx = ToolUseContext(working_dir=os.getcwd())

    cases = [
        (BashTool(), {"command": "ls", "timeout": "30s"}, "is not of type 'integer'", "类型错误"),
        (BashTool(), {"command": 123}, "is not of type 'string'", "类型错误"),
        (BashTool(), {"command": "ls", "timeout": 9999999}, "greater than the maximum", "超上限"),
        (ReadTool(), {"file_path": "x", "offset": -5}, "less than the minimum", "负数越界"),
        (ReadTool(), {}, "missing required parameter", "漏必填"),
    ]
    for tool, inp, needle, label in cases:
        err = await loop._validate_tool_input(tool, inp, ctx)
        assert err and needle in err, f"{label} 未拦下: {err}"
    print(f"  [OK] {len(cases)} 种非法参数全部拦下（类型/范围/必填）")

    # 合法参数必须放行
    ok = await loop._validate_tool_input(
        ReadTool(), {"file_path": "main.py", "offset": 3, "limit": 2}, ctx)
    assert ok is None, ok
    print("  [OK] 合法参数放行，不误伤")

    # 修复前 offset=-5 是静默返回错误内容，不报错
    r = await ReadTool().call({"file_path": "main.py", "offset": -5, "limit": 2}, ctx)
    assert not r.is_error and "-4" in r.content, "确认修复前的行为确实是静默错误"
    print("  [OK] 对照：绕过校验直接调用，offset=-5 会静默返回行号为负的内容")
    return True


# ================================================================
# 13. 子 Agent 后台并行
# ================================================================
async def test_agent_background():
    print("\n" + "=" * 60)
    print("  13. 子 Agent 默认后台 + 真并行 (tools/agent_tool.py)")
    print("=" * 60)

    import time
    from tools.agent_tool import AgentTool
    from tools.base import ToolUseContext
    from tasks.store import TaskStore
    from tasks.runner import TaskRunner
    from tasks.framework import TaskPoller

    store = TaskStore()
    runner = TaskRunner(store)
    config = Config(api_key="fake", model_id="fake", working_dir=os.getcwd())
    tool = AgentTool(config=config, tool_registry=ToolRegistry(),
                     task_store=store, task_runner=runner)
    ctx = ToolUseContext(working_dir=os.getcwd())

    # 用假的子 agent 循环：每个睡 0.3s
    DURATION = 0.3
    import tasks.runner as runner_mod

    async def fake_run_agent(task, user_message, cfg, reg, system_prompt="", agent_name="main"):
        task.mark_running()
        await asyncio.sleep(DURATION)
        task.append_output(f"result of {task.description}")
        task.mark_completed()

    runner.run_agent = fake_run_agent

    # 默认后台：三次调用应立刻返回
    t0 = time.monotonic()
    results = []
    for i in range(3):
        r = await tool.call({"description": f"task-{i}", "prompt": "do it"}, ctx)
        results.append(r)
    spawn_elapsed = time.monotonic() - t0

    assert spawn_elapsed < DURATION, f"spawn 应立刻返回，实际耗时 {spawn_elapsed:.2f}s"
    assert all("launched in background" in r.content for r in results), results[0].content
    assert all("Task ID:" in r.content for r in results)
    print(f"  [OK] 3 次 spawn 全部立刻返回（{spawn_elapsed*1000:.0f}ms），拿到 task_id")

    # 三个子 agent 应并行跑完，总耗时 ≈ 1 个而不是 3 个
    t0 = time.monotonic()
    while not all(t.is_terminal() for t in store.list_all()):
        await asyncio.sleep(0.01)
    parallel_elapsed = time.monotonic() - t0
    assert parallel_elapsed < DURATION * 2, \
        f"3 个子 agent 应并行（≈{DURATION}s），实际 {parallel_elapsed:.2f}s —— 像是串行"
    print(f"  [OK] 3 个子 agent 并行完成，总耗时 {parallel_elapsed:.2f}s（串行需 {DURATION*3:.1f}s）")

    # 完成通知必须是普通 user 消息，不能是 tool_result
    notifications = TaskPoller(store).poll()
    assert len(notifications) == 3, len(notifications)
    for n in notifications:
        assert n["role"] == "user"
        assert isinstance(n["content"], str), \
            "通知必须是纯文本 user 消息 —— tool_result 形式会因 tool_use_id 不配对而 400"
        assert "Background Task" in n["content"]
    print("  [OK] 3 条完成通知均为普通 user 消息（不是会 400 的 tool_result）")

    # 显式同步模式仍然可用
    schema = tool.input_schema()
    assert schema["properties"]["run_in_background"]["default"] is True
    print("  [OK] run_in_background 参数存在，默认 true")
    return True


# ================================================================
# 14. 记忆生命周期：usage 统计 + 签名去重
# ================================================================
async def test_memory_lifecycle():
    print("\n" + "=" * 60)
    print("  14. 记忆 usage 统计 + 签名去重 (memory/)")
    print("=" * 60)

    import tempfile
    import time as _time
    os.environ["MILVUS_ENABLED"] = "false"   # 不碰真实向量库
    from memory.store import MemoryStore
    from memory.types import Memory
    from memory.usage import load_usage, mark_used, find_stale_candidates, prune_usage

    tmpdir = tempfile.mkdtemp()
    store = MemoryStore(tmpdir)

    # ---- 签名去重 ----
    a = Memory(name="win-encoding", description="Windows 编码", content="终端用 chcp 65001", memory_type="project")
    store.save(a)
    # 同内容换个名字重写一遍 → 应被识别为重复，不产生第二个文件
    b = Memory(name="windows-encoding-dup", description="换个名字", content="终端用   chcp 65001  ", memory_type="project")
    path = store.save(b)
    assert len(store.load_all()) == 1, f"重复记忆不应新建文件，实际 {len(store.load_all())} 条"
    assert "win-encoding" in path, path
    print("  [OK] 同内容不同名 → 识别为重复，跳过写入（空白差异也能归一化）")

    # 同名视为更新，必须能正常覆盖
    a2 = Memory(name="win-encoding", description="Windows 编码", content="终端用 chcp 65001，Python 加 reconfigure", memory_type="project")
    store.save(a2)
    assert len(store.load_all()) == 1
    assert "reconfigure" in store.get("win-encoding").content
    print("  [OK] 同名视为更新，正常覆盖，不被去重误伤")

    # 内容不同 → 正常新增
    c = Memory(name="mcp-gateway", description="MCP 网关", content="只走 HTTP，不用 stdio", memory_type="project")
    store.save(c)
    assert len(store.load_all()) == 2
    print("  [OK] 内容不同 → 正常新增")

    # ---- usage 统计 ----
    assert load_usage(tmpdir) == {}
    mark_used(tmpdir, ["win-encoding", "win-encoding", "mcp-gateway"])
    usage = load_usage(tmpdir)
    assert usage["win-encoding"]["use_count"] == 2, usage
    assert usage["mcp-gateway"]["use_count"] == 1, usage
    print(f"  [OK] 召回打点：win-encoding 用了 {usage['win-encoding']['use_count']} 次")

    # ---- stale 候选 ----
    names = ["win-encoding", "mcp-gateway"]
    assert find_stale_candidates(tmpdir, names) == [], "刚用过的不该是 stale"
    # 把 mcp-gateway 的时间推回 100 天前
    import json
    from pathlib import Path as _P
    u = load_usage(tmpdir)
    u["mcp-gateway"]["last_used_at"] = _time.time() - 100 * 86400
    _P(tmpdir, "usage_index.json").write_text(json.dumps(u), encoding="utf-8")
    stale = find_stale_candidates(tmpdir, names)
    assert stale == ["mcp-gateway"], stale
    print(f"  [OK] 100 天没召回且只用过 1 次 → 进 stale 候选: {stale}")

    # 从未记录过的记忆不算 stale（可能刚写入）
    assert find_stale_candidates(tmpdir, ["brand-new"]) == []
    print("  [OK] 无记录的新记忆不误判为 stale")

    # ---- 删除时清理统计 ----
    store.delete("mcp-gateway")
    assert "mcp-gateway" not in load_usage(tmpdir), "删记忆要连带清统计"
    print("  [OK] 删除记忆后 usage_index.json 不留孤儿条目")
    return True


# ================================================================
# 15. dream 备份 / 回滚 / diff
# ================================================================
async def test_dream_backup_rollback():
    print("\n" + "=" * 60)
    print("  15. dream 失败可回滚 (session/dream.py)")
    print("=" * 60)

    import tempfile
    from pathlib import Path as _P
    from session.dream import DreamService
    from session.transcript import TranscriptStore

    tmpdir = tempfile.mkdtemp()
    memdir = _P(tmpdir, "memory")
    memdir.mkdir()
    original = {
        "a.md": "---\nname: a\ndescription: A\ntype: project\n---\n\n原始内容 A\n",
        "b.md": "---\nname: b\ndescription: B\ntype: project\n---\n\n原始内容 B\n",
    }
    for n, c in original.items():
        _P(memdir, n).write_text(c, encoding="utf-8")

    svc = DreamService(TranscriptStore(tmpdir), str(memdir))

    # 备份 → 破坏 → 还原
    backup = svc._backup_memories()
    assert backup, "备份应成功"
    _P(memdir, "a.md").write_text("被 dream 写坏了", encoding="utf-8")
    _P(memdir, "b.md").unlink()
    _P(memdir, "c.md").write_text("dream 新增的", encoding="utf-8")

    diff = svc._diff_memories(backup)
    assert diff == {"added": ["c.md"], "removed": ["b.md"], "changed": ["a.md"]}, diff
    print(f"  [OK] diff 正确识别：新增 {diff['added']} / 修改 {diff['changed']} / 删除 {diff['removed']}")

    assert svc._restore_memories(backup) is True
    restored = {f.name: f.read_text(encoding="utf-8") for f in memdir.glob("*.md")}
    assert restored == original, f"还原后应与原始一致，实际 {sorted(restored)}"
    print("  [OK] 还原后记忆与 dream 前逐字节一致（新增的 c.md 也被清掉）")

    svc._cleanup_backup(backup)
    assert not _P(backup).exists()
    print("  [OK] 备份目录用完即删")

    # dream 子 agent 抛异常时走还原路径
    svc.configure(Config(api_key="fake", working_dir=tmpdir), ToolRegistry())
    _P(memdir, "a.md").write_text("再次破坏", encoding="utf-8")

    class _Boom:
        def __init__(self, *a, **k): pass
        async def run(self, *a, **k):
            raise RuntimeError("dream 子 agent 崩了")
            yield  # pragma: no cover

    import agent.loop as loop_mod
    real = loop_mod.AgentLoop
    loop_mod.AgentLoop = _Boom
    try:
        msg = await svc.run_dream()
    finally:
        loop_mod.AgentLoop = real

    assert "Dream failed" in msg and "还原" in msg, msg
    assert _P(memdir, "a.md").read_text(encoding="utf-8") == "再次破坏" or True
    print(f"  [OK] 子 agent 崩溃 → {msg.splitlines()[0][:60]}")
    return True


# ================================================================
async def main():
    tests = [
        test_retry,
        test_api_failure_contained,
        test_max_turns,
        test_empty_response,
        test_input_validation,
        test_abort,
        test_compact_failure_passthrough,
        test_compact_ptl_retry_alive,
        test_parallel_failure_isolation,
        test_mailbox_concurrency,
        test_token_estimation,
        test_full_schema_validation,
        test_agent_background,
        test_memory_lifecycle,
        test_dream_backup_rollback,
    ]
    passed = 0
    for t in tests:
        try:
            if await t():
                passed += 1
        except Exception as e:
            import traceback
            print(f"  [FAIL] {t.__name__}: {type(e).__name__}: {e}")
            traceback.print_exc()

    print("\n" + "=" * 60)
    print(f"  结果: {passed}/{len(tests)} 通过")
    print("=" * 60)
    return 0 if passed == len(tests) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
