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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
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
async def main():
    tests = [
        test_retry,
        test_api_failure_contained,
        test_max_turns,
        test_empty_response,
        test_input_validation,
        test_abort,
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
