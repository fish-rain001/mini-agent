"""
集成 Benchmark —— 只测「模块之间接没接上」，不测模块内部逻辑。

单元 benchmark 全绿但集成起来不工作，通常是两类问题：
  1. 组件建了、传了，但循环里从没调用（装配断裂）
  2. 某一轮更新了状态，下一轮的消费方读不到（跨轮传播断裂）

第 2 类最阴险 —— 真实踩过的例子：工具执行后激活了条件 CLAUDE.md 规则，
但 system prompt 只在对话开始 build 一次，激活的规则永远进不了 LLM 视野。
模块单测全过，端到端就是不生效。

做法：拦截 _call_llm，录下它**真正收到**的 system_prompt / messages / tools，
然后断言「第 N 轮产生的东西，在第 N+1 轮的请求里出现」。

用法:
  python test/benchmark_integration.py

不联网、不烧 token（LLM 客户端换成录制器）。
"""

import asyncio
import json
import os
import shutil
import sys
import tempfile
import types

# 脚本在 test/ 下，项目根是上一级
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8")

os.environ["MILVUS_ENABLED"] = "false"     # 不触发 embedding 模型加载

# 集成 benchmark 不依赖远程存储：
#   1. 每个检查都会 build_everything 一次，每次新建一个 Redis 连接且从不关闭。
#      跑二十来个检查就把远程实例的连接数打满，后续连接阻塞到超时（实测会挂）。
#   2. 网络往返让整轮跑从 10 秒变成几分钟，还引入 flaky。
# 指向本地不可达端口 → RedisStore 连接失败 → 静默降级到纯文件，
# 这恰好也是 F11 要覆盖的降级分支。要测真实 Redis 用 test_storage_connect.py。
os.environ["REDIS_HOST"] = "127.0.0.1"
os.environ["REDIS_PORT"] = "1"
os.environ["REDIS_SSL"] = "false"
os.environ["REDIS_USERNAME"] = ""
os.environ["REDIS_PASSWORD"] = ""

RESULTS = []
COVERED = set()          # 被检查覆盖到的流程节点 id
TOOLS_COVERED = set()    # 被检查真正调用过的工具名


# ================================================================
# 工具集成豁免表 —— A 组守卫用
#
# 每个注册的工具，要么有集成检查真正调用过它，要么在这里写明豁免理由。
# 加了新工具却两样都没做 → G2 红灯。
#
# 「节点清单」是手工维护的，只能抓住你记得声明的东西；这张表是从
# ToolRegistry 反查的，加工具这个动作本身就会触发检查，闭环更硬。
# ================================================================
TOOL_COVERAGE_WAIVED = {
    "WebFetch":          "依赖外网",
    "WebSearch":         "依赖外网",
    "AskUserQuestion":   "需要交互式 stdin",
    "NotebookEdit":      "需要 .ipynb 夹具，副作用与 Edit 同构",
    "PowerShell":        "与 Bash 同构，仅 Windows",
    "TerminalCapture":   "依赖终端历史，无法在无头环境构造",
    "Brief":             "需要外部上传端点",
    "VerifyPlanExecution": "依赖 plan 模式的完整会话状态",
    "mcp":                    "需要活的 MCP 网关",
    "mcp__ListMcpResources":  "需要活的 MCP 网关",
    "mcp__ReadMcpResource":   "需要活的 MCP 网关",
    "ToolSearch":        "纯查询，无副作用",
    "EnterPlanMode":     "只改会话模式，无文件副作用",
    "ExitPlanMode":      "只改会话模式，无文件副作用",
    "Skill":             "fork 子 Agent，由 test_resilience 覆盖",
    "TaskStop":          "由 test_resilience 的 abort 用例覆盖",
    "TaskOutput":        "由 B4 的后台任务通知间接覆盖",
    "TeamDelete":        "与 TeamCreate 同构",
}


# ================================================================
# 流程节点清单 —— 对应教学文档第 1 章那张「整条链回顾」
#
# 每加一个功能，就在这里加一个节点；最后的覆盖守卫会强制你补上对应检查。
# 「单元测试全绿但没接入」这类问题，就是靠这张表 + 守卫兜住的。
# ================================================================
FLOW_NODES = {
    # ---- Loop 前：装配 ----
    "pre.config":        "加载 .env → Config",
    "pre.registry":      "ToolRegistry 注册全部工具",
    "pre.tasks":         "TaskStore + TaskRunner + TaskPoller",
    "pre.claude_md":     "ClaudeMdLoader 分层加载",
    "pre.skills":        "SkillLoader 扫描 SKILL.md",
    "pre.memory":        "MemoryStore（文件 + 向量）",
    "pre.transcript":    "TranscriptStore（JSONL + Redis 双写）",
    "pre.metadata":      "SessionMetadata → sessions/index.json",
    "pre.resume":        "SessionResume",
    "pre.dream":         "DreamService 三道门",
    "pre.prompt":        "PromptBuilder 五个数据源",
    "pre.permission":    "PermissionContext 加载规则",
    "pre.hooks":         "Hook 配置加载",
    "pre.assemble":      "AgentLoop 组装（组件传入且被使用）",

    # ---- Loop 中：每轮 ----
    "loop.gate_abort":   "⓪ abort 闸门",
    "loop.gate_turns":   "⓪ max_turns 闸门",
    "loop.poll_task":    "① TaskPoller 完成通知注入",
    "loop.poll_mailbox": "① mailbox 队友消息注入",
    "loop.budget":       "② tool_result_budget 大结果落盘",
    "loop.microcompact": "③ MicroCompact 清旧结果",
    "loop.autocompact":  "④ AutoCompact 阈值检查",
    "loop.memory":       "⑤ 记忆检索注入",
    "loop.normalize":    "⑥ 消息规范化",
    "loop.rebuild_sp":   "⑥.5 每轮重建 system prompt",
    "loop.llm_call":     "⑦ 调用 LLM（system+messages+tools）",
    "loop.parse":        "⑧ 解析响应",
    "loop.partition":    "⑩ 工具分区并行/串行",
    "loop.validate":     "⑪-1 参数校验关卡",
    "loop.hook":         "⑪-2 PreToolUse hook 关卡",
    "loop.permission":   "⑪-3 权限关卡",
    "loop.tool_call":    "⑪-4 工具执行",
    "loop.append":       "⑫ 工具结果回填 messages",
    "loop.cond_rule":    "⑬ 条件 CLAUDE.md 规则激活",
    "loop.cond_skill":   "⑬ 条件技能激活",

    # ---- Loop 后 ----
    "post.transcript":   "转录完整落盘",
    "post.extract":      "MemoryExtractor 提取 + 去重",
    "post.usage":        "记忆 usage 打点",
}


# ================================================================
# 录制器 —— 集成测试的核心
# ================================================================
class _Block:
    def __init__(self, type_, **kw):
        self.type = type_
        for k, v in kw.items():
            setattr(self, k, v)

    def model_dump(self):
        return {"type": self.type, **{k: v for k, v in vars(self).items() if k != "type"}}


class RecordingClient:
    """替换 loop.client —— 录下每一次 API 请求的完整内容"""

    def __init__(self, script):
        self.calls = []          # [{system, messages, tools}]
        self._script = script
        self.messages = self

    async def create(self, **kw):
        # 深拷贝 messages —— 后续轮次会就地修改同一个 list
        self.calls.append({
            "system": kw.get("system", ""),
            "messages": json.loads(json.dumps(kw.get("messages", []), default=str)),
            "tools": kw.get("tools", []),
        })
        return types.SimpleNamespace(content=self._script(len(self.calls)))

    # ---- 断言辅助 ----
    def system_at(self, turn):
        return self.calls[turn - 1]["system"]

    def messages_at(self, turn):
        return self.calls[turn - 1]["messages"]

    def text_at(self, turn):
        """把某轮 messages 拍平成一个字符串，方便查子串"""
        return json.dumps(self.messages_at(turn), ensure_ascii=False, default=str)


def make_project(name="proj"):
    """
    建一个干净的临时项目目录 —— 故意**不**放 settings.json。

    权限配置由 mini-agent 自己的 settings.json 提供（全局默认），项目侧的
    settings.json 只是可选的覆盖层（permissions/loader.py:39-43 合并两者）。
    往每个测试项目塞一份配置会掩盖真实的权限链路，也和真实用法不符。
    """
    d = tempfile.mkdtemp(prefix=f"integ-{name}-")
    os.makedirs(os.path.join(d, "src"), exist_ok=True)
    with open(os.path.join(d, "src", "main.py"), "w", encoding="utf-8") as f:
        f.write("PORT = 3000\n")
    return d


def build_loop(work_dir, script, bypass_prompts=True):
    """
    用真实的 build_everything 装配，只把 LLM 客户端换成录制器。

    bypass_prompts：benchmark 是非交互跑的，而 mini-agent 全局 settings.json
    把 Write/Edit/Bash 放在 ask 列表里 —— 交互确认在无 stdin 环境下读到空串、
    fail-closed 一律拒绝，所有副作用检查都会以「工具返回成功但文件没落盘」
    的形式假失败。这里切到 bypassPermissions（ask→allow）。

    注意 **deny 规则在这个模式下依然不可绕过**（permissions/context.py:121-131），
    所以 F4 那条测 deny 的检查照样有效 —— 不是把权限系统整个关掉。
    """
    from agent.config import Config
    import main as app

    config = Config.from_env()
    config.working_dir = work_dir
    config.api_key = config.api_key or "fake"

    parts = app.build_everything(config)
    loop = parts[0]

    if bypass_prompts and loop.permission_context is not None:
        from permissions.types import PermissionMode
        loop.permission_context.tpc.mode = PermissionMode.BYPASS_PERMISSIONS
    rec = RecordingClient(script)
    loop.client = rec

    # 自动记录「真正被执行过」的工具 —— A 组守卫据此反查覆盖，
    # 不依赖手工声明，避免「写了检查但其实没调到」的假覆盖。
    orig_execute = loop._execute_tool

    async def tracking_execute(tool_use, ctx):
        TOOLS_COVERED.add(tool_use.name)
        return await orig_execute(tool_use, ctx)
    loop._execute_tool = tracking_execute

    return loop, rec, parts


async def drain(loop, msg="go"):
    out = []
    async for chunk in loop.run(msg):
        out.append(chunk)
    return "".join(out)


# ================================================================
def check(name, fn, nodes=()):
    """nodes: 这个检查覆盖了 FLOW_NODES 里的哪些节点"""
    for n in nodes:
        assert n in FLOW_NODES, f"未知节点 id: {n}"
        COVERED.add(n)
    try:
        detail = fn()
    except AssertionError as e:
        RESULTS.append((name, False))
        print(f"  [FAIL]  {name}\n          {e}")
        return
    except Exception as e:
        import traceback
        RESULTS.append((name, False))
        print(f"  [ERROR] {name}\n          {type(e).__name__}: {e}")
        traceback.print_exc()
        return
    RESULTS.append((name, True))
    print(f"  [PASS]  {name}" + (f"  —— {detail}" if detail else ""))


def section(title):
    print()
    print("─" * 74)
    print(f"  {title}")
    print("─" * 74)


# ================================================================
# A. 装配完整性
# ================================================================
def bench_wiring():
    section("A. 装配完整性 —— 组件建了、传了、且循环里真的会用")

    work = make_project("wiring")
    loop, rec, parts = build_loop(work, lambda n: [_Block("text", text="done")])
    registry = parts[1]
    asyncio.run(drain(loop))   # 先真跑一轮，A4 才有录制内容可查

    def a1():
        missing = [n for n in ("prompt_builder", "claude_md_loader", "skill_loader",
                               "permission_context", "hook_configs", "transcript_store",
                               "task_poller", "session_metadata", "compact_manager",
                               "micro_compact")
                   if getattr(loop, n, None) is None]
        assert not missing, f"AgentLoop 上这些组件是 None: {missing}"
        return "10 个组件全部注入"
    check("A1 AgentLoop 十个组件全部非 None", a1, ["pre.assemble","pre.config"])

    def a2():
        import re
        src = open(os.path.join(ROOT, "agent", "loop.py"), encoding="utf-8").read()
        dead = []
        for attr in ("prompt_builder", "claude_md_loader", "skill_loader",
                     "permission_context", "hook_configs", "transcript_store",
                     "task_poller", "session_metadata", "compact_manager", "micro_compact"):
            uses = [l for l in src.splitlines()
                    if f"self.{attr}" in l and not re.match(rf"\s*self\.{attr}\s*=", l)]
            if not uses:
                dead.append(attr)
        assert not dead, f"注入了但循环里从未使用: {dead}"
        return "无「只赋值不使用」的组件"
    check("A2 注入的组件在循环里都有调用点", a2, ["pre.assemble"])

    def a3():
        import jsonschema
        schemas = registry.get_tool_schemas()
        assert len(schemas) >= 30, f"只有 {len(schemas)} 个工具"
        bad = []
        for s in schemas:
            try:
                jsonschema.Draft7Validator.check_schema(s["input_schema"])
            except Exception as e:
                bad.append(f"{s['name']}: {e}")
        assert not bad, f"schema 非法: {bad}"
        return f"{len(schemas)} 个工具 schema 全部合法"
    check("A3 所有工具 schema 能通过 jsonschema 自检", a3, ["pre.registry"])

    def a4():
        tools = rec.calls[0]["tools"] if rec.calls else []
        assert len(tools) >= 30, f"发给 LLM 的工具只有 {len(tools)} 个"
        names = {t["name"] for t in tools}
        for must in ("Read", "Edit", "Write", "Bash", "Agent", "TaskOutput"):
            assert must in names, f"{must} 没进 API 请求"
        return f"{len(tools)} 个工具进了 API 请求"
    check("A4 工具列表真的发给了 LLM", a4, ["loop.llm_call"])

    shutil.rmtree(work, ignore_errors=True)


# ================================================================
# B. 跨轮状态传播 —— 用户实际踩过的那类问题
# ================================================================
def bench_cross_turn():
    section("B. 跨轮传播 —— 第 N 轮产生的状态，第 N+1 轮能否读到")

    # ---- B1: 条件 CLAUDE.md 规则 ----
    def b1():
        work = make_project("cond-rule")
        os.makedirs(os.path.join(work, ".claude"), exist_ok=True)
        MARK = "PYTHON_RULE_MARKER_9F3A"
        with open(os.path.join(work, ".claude", "CLAUDE.md"), "w", encoding="utf-8") as f:
            f.write(f"---\npaths:\n  - '**/*.py'\n---\n\n{MARK} 改 Python 前先跑测试。\n")

        def script(n):
            if n == 1:
                return [_Block("tool_use", id="t1", name="Read",
                               input={"file_path": os.path.join(work, "src", "main.py")})]
            return [_Block("text", text="done")]

        loop, rec, _ = build_loop(work, script)
        asyncio.run(drain(loop, "看一下 src/main.py"))

        assert len(rec.calls) >= 2, f"只发生了 {len(rec.calls)} 轮 API 调用"
        assert MARK not in rec.system_at(1), "第 1 轮就出现了规则 —— 说明没走条件激活"
        assert MARK in rec.system_at(2), (
            "触碰 .py 后，条件规则没有出现在第 2 轮的 system prompt 里。"
            "典型原因：system prompt 只在对话开始 build 一次，没有每轮重建。")
        shutil.rmtree(work, ignore_errors=True)
        return "读 .py → 第 2 轮 system prompt 出现该规则"
    check("B1 条件 CLAUDE.md 规则跨轮注入", b1, ["pre.claude_md","loop.cond_rule","loop.rebuild_sp"])

    # ---- B2: 条件技能 ----
    def b2():
        work = make_project("cond-skill")
        sk = os.path.join(work, ".claude", "skills", "py-review")
        os.makedirs(sk, exist_ok=True)
        with open(os.path.join(sk, "SKILL.md"), "w", encoding="utf-8") as f:
            f.write("---\nname: py-review\ndescription: Python 代码审查\n"
                    "paths:\n  - '**/*.py'\n---\n\n审查要点...\n")

        def script(n):
            if n == 1:
                return [_Block("tool_use", id="t1", name="Read",
                               input={"file_path": os.path.join(work, "src", "main.py")})]
            return [_Block("text", text="done")]

        loop, rec, _ = build_loop(work, script)
        asyncio.run(drain(loop, "看一下 src/main.py"))

        assert len(rec.calls) >= 2
        assert "py-review" in rec.system_at(2), (
            "触碰 .py 后条件技能没进第 2 轮 system prompt")
        shutil.rmtree(work, ignore_errors=True)
        return "读 .py → 第 2 轮 system prompt 出现该技能"
    check("B2 条件技能跨轮注入", b2, ["pre.skills","loop.cond_skill"])

    # ---- B3: 记忆索引进 system prompt ----
    def b3():
        work = make_project("memory")
        mem = os.path.join(work, "memory")
        os.makedirs(mem, exist_ok=True)
        MARK = "MEMORY_INDEX_MARKER_7C1B"
        with open(os.path.join(mem, "MEMORY.md"), "w", encoding="utf-8") as f:
            f.write(f"- [demo](demo.md) — {MARK}\n")
        with open(os.path.join(mem, "demo.md"), "w", encoding="utf-8") as f:
            f.write("---\nname: demo\ndescription: 演示\ntype: project\n---\n\n正文\n")

        loop, rec, _ = build_loop(work, lambda n: [_Block("text", text="ok")])
        asyncio.run(drain(loop))
        assert MARK in rec.system_at(1), "MEMORY.md 索引没进 system prompt"
        shutil.rmtree(work, ignore_errors=True)
        return "MEMORY.md 索引出现在 system prompt"
    check("B3 记忆索引接入 system prompt", b3, ["pre.memory","pre.prompt"])

    # ---- B4: 后台子 Agent 完成通知 ----
    def b4():
        work = make_project("bgtask")
        loop, rec, parts = build_loop(work, lambda n: [_Block("text", text="ok")]
                                      if n > 1 else [_Block("text", text="waiting")])
        task_store = parts[3]

        # 造一个已完成的后台任务
        task = task_store.create("local_agent", "子 Agent 干的活")
        task.mark_completed(0)

        asyncio.run(drain(loop))
        body = rec.text_at(1)
        assert "Background Task" in body, "后台任务完成通知没注入到 messages"
        assert task.id in body, "通知里没有 task_id"
        # 必须是普通文本，不能是 tool_result（否则 tool_use_id 不配对 → API 400）
        for m in rec.messages_at(1):
            if isinstance(m.get("content"), list):
                for blk in m["content"]:
                    if isinstance(blk, dict) and blk.get("type") == "tool_result":
                        assert blk.get("tool_use_id"), "出现了空 tool_use_id 的 tool_result"
        shutil.rmtree(work, ignore_errors=True)
        return "完成通知以普通 user 文本进入 messages"
    check("B4 后台任务完成通知接入主循环", b4, ["pre.tasks","loop.poll_task"])

    # ---- B5: mailbox 队友消息 ----
    def b5():
        work = make_project("mailbox")
        loop, rec, _ = build_loop(work, lambda n: [_Block("text", text="ok")])
        from tools.mailbox import get_mailbox
        mb = get_mailbox()
        assert mb is not None, "mailbox 没初始化"
        mb.send("teammate-x", "main", "message", "MAILBOX_MARKER_5D2E")

        asyncio.run(drain(loop))
        assert "MAILBOX_MARKER_5D2E" in rec.text_at(1), "队友消息没被 drain 进 messages"
        shutil.rmtree(work, ignore_errors=True)
        return "inbox 消息进入第 1 轮 messages"
    check("B5 mailbox 消息接入主循环", b5, ["loop.poll_mailbox"])


# ================================================================
# C. 消息序列合法性 —— 防 API 400
# ================================================================
def bench_message_validity():
    section("C. 消息序列合法性 —— 发出去的请求不会被 API 拒绝")

    work = make_project("msgvalid")

    def script(n):
        if n == 1:
            return [
                _Block("tool_use", id="u1", name="Read",
                       input={"file_path": os.path.join(work, "src", "main.py")}),
                _Block("tool_use", id="u2", name="Read",
                       input={"file_path": os.path.join(work, "README-missing.md")}),
            ]
        return [_Block("text", text="done")]

    loop, rec, _ = build_loop(work, script)
    asyncio.run(drain(loop, "读两个文件"))

    def c1():
        msgs = rec.messages_at(2)
        uses, results = set(), set()
        for m in msgs:
            c = m.get("content")
            if isinstance(c, list):
                for b in c:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "tool_use":
                        uses.add(b["id"])
                    elif b.get("type") == "tool_result":
                        results.add(b["tool_use_id"])
        orphan = uses - results
        assert not orphan, f"有 tool_use 没有配对的 tool_result: {orphan} —— 下次 API 调用会 400"
        return f"{len(uses)} 个 tool_use 全部配对"
    check("C1 每个 tool_use 都有配对 tool_result", c1, ["loop.append","loop.tool_call"])

    def c2():
        empty = []
        for turn in range(1, len(rec.calls) + 1):
            for i, m in enumerate(rec.messages_at(turn)):
                c = m.get("content")
                if c is None or c == "" or c == []:
                    empty.append((turn, i, m.get("role")))
        assert not empty, f"存在空 content 消息（API 会 400）: {empty}"
        return "无空 content 消息"
    check("C2 没有空 content 的消息", c2, ["loop.normalize"])

    def c3():
        for turn in range(1, len(rec.calls) + 1):
            msgs = rec.messages_at(turn)
            assert msgs and msgs[0]["role"] == "user", f"第 {turn} 轮首条不是 user"
            for a, b in zip(msgs, msgs[1:]):
                assert not (a["role"] == "user" and b["role"] == "user"), \
                    f"第 {turn} 轮出现连续 user 消息（规范化没合并）"
        return "首条为 user，无连续同角色"
    check("C3 消息角色序列合法", c3, ["loop.normalize"])

    def c4():
        for turn in range(1, len(rec.calls) + 1):
            body = rec.text_at(turn)
            assert '"type": "thinking"' not in body, f"第 {turn} 轮把 thinking 块发出去了"
        return "thinking 块已过滤"
    check("C4 thinking 块不发给 API", c4, ["loop.parse"])

    shutil.rmtree(work, ignore_errors=True)


# ================================================================
# D. 持久化真的落盘
# ================================================================
def bench_persistence():
    section("D. 持久化 —— 跑完之后磁盘上真有东西")

    work = make_project("persist")

    def script(n):
        if n == 1:
            return [_Block("tool_use", id="t1", name="Read",
                           input={"file_path": os.path.join(work, "src", "main.py")})]
        return [_Block("text", text="done")]

    loop, rec, parts = build_loop(work, script)
    asyncio.run(drain(loop, "读 src/main.py"))
    memory_store = parts[2]

    def d1():
        jsonl = [f for f in os.listdir(work) if f.endswith(".jsonl")]
        assert jsonl, "没有生成 transcript JSONL"
        path = os.path.join(work, jsonl[0])
        lines = [l for l in open(path, encoding="utf-8").read().splitlines() if l.strip()]
        assert len(lines) >= 2, f"transcript 只有 {len(lines)} 行"
        return f"{jsonl[0]} 共 {len(lines)} 行"
    check("D1 transcript 落盘", d1, ["pre.transcript","post.transcript"])

    def d2():
        idx = os.path.join(work, "sessions", "index.json")
        assert os.path.isfile(idx), "sessions/index.json 没生成"
        data = json.load(open(idx, encoding="utf-8"))
        assert data.get("sessions"), "index.json 里没有会话条目"
        entry = next(iter(data["sessions"].values()))
        for k in ("created_at", "last_active_at", "work_dir", "title"):
            assert k in entry, f"index.json 缺字段 {k}"
        return f"{len(data['sessions'])} 个会话条目"
    check("D2 session 元数据落盘", d2, ["pre.metadata"])

    def d3():
        from memory.types import Memory
        from memory.usage import load_usage
        memory_store.save(Memory(name="integ-mem", description="集成测试",
                                 content="内容 A", memory_type="project"))
        # 同内容换名 → 应被去重
        memory_store.save(Memory(name="integ-mem-dup", description="换名",
                                 content="内容 A", memory_type="project"))
        names = [m.name for m in memory_store.load_all()]
        assert names.count("integ-mem") == 1 and "integ-mem-dup" not in names, \
            f"签名去重没生效: {names}"

        recall = getattr(loop.prompt_builder, "memory_recall", None)
        assert recall is not None, "PromptBuilder 上没有 memory_recall"
        recall._mark_used(memory_store.load_all())
        usage = load_usage(memory_store.memory_dir)
        assert usage, "usage_index.json 没有打点"
        return f"去重生效，usage 记录 {len(usage)} 条"
    check("D3 记忆去重 + usage 打点接入", d3, ["post.extract","post.usage"])

    shutil.rmtree(work, ignore_errors=True)


# ================================================================
# E. 上下文管理在链路上生效
# ================================================================
def bench_context_mgmt():
    section("E. 上下文管理 —— 预算/压缩真的作用在发出去的 messages 上")

    def e1():
        work = make_project("budget")
        big = os.path.join(work, "big.txt")
        with open(big, "w", encoding="utf-8") as f:
            f.write("X" * 120000)

        def script(n):
            if n == 1:
                return [_Block("tool_use", id="t1", name="Read", input={"file_path": big})]
            return [_Block("text", text="done")]

        loop, rec, _ = build_loop(work, script)
        asyncio.run(drain(loop, "读 big.txt"))

        body = rec.text_at(2)
        assert len(body) < 120000, f"第 2 轮请求体 {len(body)} 字符 —— 大结果没被落盘替换"
        assert "mini-agent-result-" in body or "Read tool" in body, \
            "没看到落盘后的引用提示"
        shutil.rmtree(work, ignore_errors=True)
        return f"12 万字符结果 → 第 2 轮请求体压到 {len(body)} 字符"
    check("E1 大工具结果被落盘替换", e1, ["loop.budget"])

    def e2():
        work = make_project("micro")
        files = []
        for i in range(8):
            p = os.path.join(work, f"f{i}.txt")
            open(p, "w", encoding="utf-8").write(f"CONTENT_MARKER_{i} " + "y" * 200)
            files.append(p)

        def script(n):
            if n <= 8:
                return [_Block("tool_use", id=f"t{n}", name="Read",
                               input={"file_path": files[n - 1]})]
            return [_Block("text", text="done")]

        loop, rec, _ = build_loop(work, script)
        asyncio.run(drain(loop, "逐个读"))

        last = rec.text_at(len(rec.calls))
        assert "[Old tool result content cleared]" in last, \
            "读了 8 个文件后 MicroCompact 没清理旧结果"
        assert "CONTENT_MARKER_0" not in last, "最早的工具结果内容仍在上下文里"
        assert "CONTENT_MARKER_7" in last, "最近的工具结果被误清"
        shutil.rmtree(work, ignore_errors=True)
        return "旧结果被清、最近 5 个保留"
    check("E2 MicroCompact 作用于真实请求", e2, ["loop.microcompact"])


# ================================================================
# ================================================================
# F. 剩余节点 —— 闸门 / 关卡 / 装配项
# ================================================================
def bench_remaining_nodes():
    section("F. 其余流程节点 —— 闸门、四道关卡、装配项")

    # ---- 闸门：max_turns 与 abort ----
    def f1():
        work = make_project("gates")
        loop, rec, _ = build_loop(work, lambda n: [
            _Block("tool_use", id=f"t{n}", name="Read",
                   input={"file_path": os.path.join(work, "src", "main.py")})])
        loop.config.max_turns = 4
        out = asyncio.run(drain(loop))
        assert "Max turns reached (4)" in out, "max_turns 闸门没生效"
        assert len(rec.calls) == 4, f"应恰好 4 轮 API 调用，实际 {len(rec.calls)}"
        shutil.rmtree(work, ignore_errors=True)
        return "max_turns=4 → 恰好 4 次 API 调用后停止"
    check("F1 max_turns 闸门在真实循环里生效", f1, ["loop.gate_turns"])

    def f2():
        work = make_project("abort")
        loop, rec, _ = build_loop(work, lambda n: [
            _Block("tool_use", id=f"t{n}", name="Read",
                   input={"file_path": os.path.join(work, "src", "main.py")})])
        orig = loop._execute_tool

        async def abort_after(tu, ctx):
            r = await orig(tu, ctx)
            loop.request_abort()
            return r
        loop._execute_tool = abort_after
        out = asyncio.run(drain(loop))
        assert "[Aborted]" in out, "abort 闸门没生效"
        assert len(rec.calls) == 1, f"中断后不该再调 API，实际 {len(rec.calls)} 次"
        shutil.rmtree(work, ignore_errors=True)
        return "工具执行后中断 → 只调了 1 次 API"
    check("F2 abort 闸门在真实循环里生效", f2, ["loop.gate_abort"])

    # ---- 四道关卡：校验 / hook / 权限 ----
    def f3():
        work = make_project("gatekeep")

        def script(n):
            if n == 1:
                # 故意传非法参数：offset 负数
                return [_Block("tool_use", id="t1", name="Read",
                               input={"file_path": os.path.join(work, "src", "main.py"),
                                      "offset": -5})]
            return [_Block("text", text="done")]

        loop, rec, _ = build_loop(work, script)
        asyncio.run(drain(loop))
        body = rec.text_at(2)
        assert "InputValidationError" in body, "非法参数没被校验关卡拦下"
        assert "minimum" in body, "错误消息里没有说明约束"
        shutil.rmtree(work, ignore_errors=True)
        return "offset=-5 被拦下并把原因回填给模型"
    check("F3 参数校验关卡在真实循环里拦截", f3, ["loop.validate"])

    def f4():
        work = make_project("perm")
        # deny 掉 Read
        with open(os.path.join(work, "settings.json"), "w", encoding="utf-8") as f:
            json.dump({"permissions": {"mode": "default",
                                       "rules": {"allow": [], "deny": ["Read"], "ask": []}}},
                      f)

        def script(n):
            if n == 1:
                return [_Block("tool_use", id="t1", name="Read",
                               input={"file_path": os.path.join(work, "src", "main.py")})]
            return [_Block("text", text="done")]

        loop, rec, _ = build_loop(work, script)
        asyncio.run(drain(loop))
        body = rec.text_at(2)
        assert "Permission denied" in body, "deny 规则没在真实循环里拦住工具"
        assert "PORT = 3000" not in body, "工具被 deny 了却仍然执行了"
        shutil.rmtree(work, ignore_errors=True)
        return "deny:Read → 工具未执行，拒绝原因回填模型"
    check("F4 权限关卡在真实循环里拦截", f4, ["pre.permission", "loop.permission"])

    def f5():
        work = make_project("hookgate")
        loop, rec, _ = build_loop(work, lambda n: [_Block("text", text="ok")])
        from hooks.types import HookEvent
        # hook 配置被加载成 dict，且循环里三个触发点都会去查
        assert isinstance(loop.hook_configs, dict), "hook_configs 不是 dict"
        src = open(os.path.join(ROOT, "agent", "loop.py"), encoding="utf-8").read()
        for ev in ("PRE_TOOL_USE", "POST_TOOL_USE", "POST_TOOL_USE_FAILURE"):
            assert f"HookEvent.{ev}" in src, f"循环里没有 {ev} 的触发点"
        shutil.rmtree(work, ignore_errors=True)
        return "三个工具级 hook 事件在循环里都有触发点"
    check("F5 PreToolUse hook 关卡接入", f5, ["pre.hooks", "loop.hook"])

    # ---- 分区 ----
    def f6():
        work = make_project("partition")
        f1p = os.path.join(work, "src", "main.py")

        def script(n):
            if n == 1:
                return [_Block("tool_use", id="r1", name="Read", input={"file_path": f1p}),
                        _Block("tool_use", id="r2", name="Read", input={"file_path": f1p}),
                        _Block("tool_use", id="w1", name="Write",
                               input={"file_path": os.path.join(work, "new.txt"),
                                      "content": "x"})]
            return [_Block("text", text="done")]

        loop, rec, _ = build_loop(work, script)
        out = asyncio.run(drain(loop))
        assert "in parallel" in out, "两个只读 Read 没有被分到并行批次"
        # 三个 tool_use 都要有结果
        body = rec.text_at(2)
        for tid in ("r1", "r2", "w1"):
            assert tid in body, f"{tid} 没有结果回填"
        shutil.rmtree(work, ignore_errors=True)
        return "2 个 Read 并行、Write 单独执行，3 个结果齐全"
    check("F6 工具分区（并发安全/破坏性）生效", f6, ["loop.partition"])

    # ---- AutoCompact 阈值检查每轮都跑 ----
    def f7():
        work = make_project("autocompact")
        loop, rec, _ = build_loop(work, lambda n: [_Block("text", text="ok")])
        called = {"n": 0}
        orig = loop.compact_manager.check_and_compact

        async def spy(ctx, reg):
            called["n"] += 1
            return await orig(ctx, reg)
        loop.compact_manager.check_and_compact = spy
        asyncio.run(drain(loop))
        assert called["n"] >= 1, "AutoCompact 检查在循环里没被调用"
        shutil.rmtree(work, ignore_errors=True)
        return f"每轮都调用，本次 {called['n']} 次"
    check("F7 AutoCompact 检查每轮执行", f7, ["loop.autocompact"])

    # ---- 记忆检索每轮调用 ----
    def f8():
        work = make_project("recall")
        mem = os.path.join(work, "memory")
        os.makedirs(mem, exist_ok=True)
        with open(os.path.join(mem, "m1.md"), "w", encoding="utf-8") as f:
            f.write("---\nname: m1\ndescription: 演示记忆\ntype: project\n---\n\n"
                    "RECALL_MARKER_3B7E\n")

        loop, rec, _ = build_loop(work, lambda n: [_Block("text", text="ok")])
        recall = getattr(loop.prompt_builder, "memory_recall", None)
        assert recall is not None, "PromptBuilder 上没有 memory_recall"

        from memory.types import Memory
        hit = Memory(name="m1", description="演示记忆",
                     content="RECALL_MARKER_3B7E", memory_type="project")

        async def fake_find(*a, **k):
            return [hit]
        recall.find_relevant = fake_find

        asyncio.run(drain(loop))
        body = rec.text_at(1)
        assert "RECALL_MARKER_3B7E" in body, "召回的记忆没有注入 messages"
        assert "system-reminder" in body, "记忆没有以 system-reminder 形式注入"
        shutil.rmtree(work, ignore_errors=True)
        return "召回结果以 system-reminder 注入第 1 轮"
    check("F8 记忆检索结果注入 messages", f8, ["loop.memory"])

    # ---- 装配项：resume / dream ----
    def f9():
        work = make_project("resume")
        loop, rec, parts = build_loop(work, lambda n: [_Block("text", text="ok")])
        session_resume = parts[5]
        asyncio.run(drain(loop, "第一次对话"))
        sessions = session_resume.list_sessions()
        assert sessions, "跑完一次对话后 list_sessions 为空"
        sid = loop.transcript_store.session_id
        result = session_resume.resume(sid)
        assert result and result.get("messages"), f"resume 拿不到消息: {result}"
        shutil.rmtree(work, ignore_errors=True)
        return f"列出 {len(sessions)} 个会话，resume 拿回 {len(result['messages'])} 条消息"
    check("F9 SessionResume 能恢复刚跑完的会话", f9, ["pre.resume"])

    def f10():
        work = make_project("dream")
        loop, rec, parts = build_loop(work, lambda n: [_Block("text", text="ok")])
        dream = parts[4]
        assert dream._config is not None and dream._tool_registry is not None, \
            "DreamService 没有被 configure（跑起来会直接返回 not configured）"
        # 全新项目：时间门/会话门都不该过
        assert dream.should_run() is False, "全新项目不该触发 dream"
        shutil.rmtree(work, ignore_errors=True)
        return "已 configure；全新项目三道门正确拦下"
    check("F10 DreamService 已配置且门控生效", f10, ["pre.dream"])

    def f11():
        work = make_project("transcript2")
        loop, rec, _ = build_loop(work, lambda n: [_Block("text", text="ok")])
        asyncio.run(drain(loop))
        from session.redis_store import RedisStore
        rs = RedisStore()
        sid = loop.transcript_store.session_id
        jsonl = [f for f in os.listdir(work) if f.endswith(".jsonl")]
        assert jsonl, "文件侧没落盘"
        if rs.connected:
            msgs, _ = rs.load_transcript(sid)
            assert msgs, "Redis 侧没有内容（双写断了）"
            detail = f"文件 + Redis 双写各 {len(msgs)} 条"
        else:
            detail = "Redis 未连接，已降级到纯文件（符合预期）"
        shutil.rmtree(work, ignore_errors=True)
        return detail
    check("F11 transcript 双写（Redis 不可用则降级）", f11, ["pre.transcript"])


# ================================================================
# H. 副作用落点 —— 工具"执行成功"不等于"改对了地方"
# ================================================================
def _same_path(a, b):
    """Windows 上 worktree_path 会混用 / 和 \\，必须规范化后比"""
    return os.path.normcase(os.path.normpath(str(a))) == os.path.normcase(os.path.normpath(str(b)))


def _git_init(d):
    import subprocess
    for c in (["git", "init", "-q"], ["git", "add", "-A"],
              ["git", "-c", "user.name=t", "-c", "user.email=t@x",
               "commit", "-q", "-m", "init"]):
        subprocess.run(c, cwd=d, capture_output=True)


def bench_side_effects():
    section("H. 副作用落点 —— 改动落在了正确的目录吗")

    def h1():
        """worktree 隔离：进隔离区后用相对路径写文件，主目录必须不变"""
        from tools.worktree_tools import EnterWorktreeTool, ExitWorktreeTool
        from tools.write_tool import WriteTool
        from tools.base import ToolUseContext
        from tools.mailbox import init_mailbox, get_mailbox

        work = make_project("iso")
        with open(os.path.join(work, "src", "main.py"), "w", encoding="utf-8") as f:
            f.write("MAIN_VERSION\n")
        _git_init(work)

        prev_cwd = os.getcwd()
        ctx = ToolUseContext(working_dir=work)
        os.chdir(work)
        init_mailbox(work)
        try:
            asyncio.run(EnterWorktreeTool().call({"name": "iso"}, ctx))
            TOOLS_COVERED.add("EnterWorktree")
            wt = os.path.join(work, ".claude", "worktrees", "iso")

            # 四样都得跟过去
            assert _same_path(os.getcwd(), wt), f"进程 cwd 没跟随: {os.getcwd()}"
            assert _same_path(ctx.working_dir, wt), (
                f"context.working_dir 没跟随: {ctx.working_dir} —— "
                "文件工具会继续在主目录上操作，隔离形同虚设")
            assert _same_path(get_mailbox().mailbox_dir,
                              os.path.join(wt, ".claude", "mailbox")), "mailbox 没跟随"

            # 副作用断言：相对路径写入必须落在隔离区
            asyncio.run(WriteTool().call(
                {"file_path": "src/main.py", "content": "WT_VERSION\n"}, ctx))
            TOOLS_COVERED.add("Write")
            wt_content = open(os.path.join(wt, "src", "main.py"), encoding="utf-8").read().strip()
            main_content = open(os.path.join(work, "src", "main.py"), encoding="utf-8").read().strip()
            assert wt_content == "WT_VERSION", f"隔离区没被改到: {wt_content}"
            assert main_content == "MAIN_VERSION", (
                f"主目录被改了（{main_content}）—— 隔离没生效")

            asyncio.run(ExitWorktreeTool().call({"action": "keep"}, ctx))
            TOOLS_COVERED.add("ExitWorktree")
            assert _same_path(ctx.working_dir, work), "Exit 后 context 没切回主目录"
            assert _same_path(os.getcwd(), work), "Exit 后 cwd 没切回主目录"
        finally:
            os.chdir(prev_cwd)
        shutil.rmtree(work, ignore_errors=True)
        return "进隔离区写文件 → 隔离区变、主目录不变；Exit 后切回"
    check("H1 worktree 隔离的副作用落点正确", h1,
          ["loop.tool_call"])

    def h2():
        """Edit/Write 的副作用真的落到了磁盘上，不只是返回成功"""
        work = make_project("sidefx")

        def script(n):
            if n == 1:
                return [_Block("tool_use", id="w1", name="Write",
                               input={"file_path": "note.txt", "content": "HELLO"}),
                        _Block("tool_use", id="e1", name="Edit",
                               input={"file_path": os.path.join(work, "src", "main.py"),
                                      "old_string": "PORT = 3000",
                                      "new_string": "PORT = 8080"})]
            return [_Block("text", text="done")]

        loop, rec, _ = build_loop(work, script)
        asyncio.run(drain(loop, "写文件并改端口"))

        note = os.path.join(work, "note.txt")
        assert os.path.isfile(note), "Write 返回了结果但文件没落盘"
        assert open(note, encoding="utf-8").read() == "HELLO"
        main_py = open(os.path.join(work, "src", "main.py"), encoding="utf-8").read()
        assert "PORT = 8080" in main_py, f"Edit 没改到文件: {main_py!r}"
        shutil.rmtree(work, ignore_errors=True)
        return "Write 落盘、Edit 改到了目标行"
    check("H2 Write/Edit 副作用落盘", h2, ["loop.tool_call"])

    def h3():
        """TeamCreate / SendMessage 的产物落在项目目录里"""
        from tools.team_tools import TeamCreateTool
        from tools.base import ToolUseContext
        from tools.mailbox import init_mailbox

        work = make_project("team")
        prev = os.getcwd()
        os.chdir(work)
        init_mailbox(work)
        ctx = ToolUseContext(working_dir=work)
        try:
            r = asyncio.run(TeamCreateTool().call(
                {"team_name": "squad", "agents": ["worker-1"]}, ctx))
            TOOLS_COVERED.add("TeamCreate")
            assert not r.is_error, r.content
            teams = os.path.join(work, ".claude", "teams")
            assert os.path.isdir(teams), f"teams 目录没建在项目里: {r.content[:80]}"
        finally:
            os.chdir(prev)
        shutil.rmtree(work, ignore_errors=True)
        return "TeamCreate 产物落在 <项目>/.claude/teams"
    check("H3 Team 配置落在项目目录", h3, ["loop.tool_call"])


# ================================================================
# I. 上下文不变量 —— cwd 与 context.working_dir 不许分叉
# ================================================================
def bench_context_invariant():
    section("I. 上下文不变量 —— 进程 cwd 与 context.working_dir 保持一致")

    def i1():
        work = make_project("invariant")
        _git_init(work)
        prev = os.getcwd()
        os.chdir(work)

        seen = []

        def script(n):
            if n == 1:
                return [_Block("tool_use", id="r1", name="Read",
                               input={"file_path": "src/main.py"})]
            return [_Block("text", text="done")]

        loop, rec, _ = build_loop(work, script)
        orig = loop._execute_tool

        async def spy(tu, ctx):
            r = await orig(tu, ctx)
            seen.append((tu.name, os.getcwd(), ctx.working_dir))
            return r
        loop._execute_tool = spy
        try:
            asyncio.run(drain(loop, "读文件"))
        finally:
            os.chdir(prev)

        assert seen, "没有工具被执行"
        bad = [(n, c, w) for n, c, w in seen if not _same_path(c, w)]
        assert not bad, (
            f"工具执行后 cwd 与 context.working_dir 分叉: {bad}\n"
            "            —— 这会让 Bash 和文件工具操作不同的目录")
        shutil.rmtree(work, ignore_errors=True)
        return f"{len(seen)} 次工具执行，两者始终一致"
    check("I1 工具执行期间 cwd 与 context 不分叉", i1, ["loop.tool_call"])


# ================================================================
# G. 覆盖守卫 —— 防止「加了功能忘了接」
# ================================================================
def bench_coverage_guard():
    section("G. 覆盖守卫 —— 流程图上每个节点都得有检查")

    def g1():
        missing = sorted(set(FLOW_NODES) - COVERED)
        if missing:
            lines = "\n".join(f"            {m:<20} {FLOW_NODES[m]}" for m in missing)
            raise AssertionError(
                f"{len(missing)} 个流程节点没有任何集成检查覆盖：\n{lines}\n"
                "            —— 新加的功能必须补一条 check(..., nodes=[...])")
        return f"{len(FLOW_NODES)} 个节点全部有检查覆盖"
    check("G1 流程节点全覆盖", g1)

    def g2():
        """从 ToolRegistry 反查：每个工具要么被真正调用过，要么显式豁免"""
        work = make_project("toolcov")
        _, _, parts = build_loop(work, lambda n: [_Block("text", text="ok")])
        registry = parts[1]
        shutil.rmtree(work, ignore_errors=True)

        all_tools = set(registry.get_names())
        waived = set(TOOL_COVERAGE_WAIVED)

        stale = sorted(waived - all_tools)
        assert not stale, f"豁免表里有已不存在的工具（该清理了）: {stale}"

        uncovered = sorted(all_tools - TOOLS_COVERED - waived)
        if uncovered:
            lines = "\n".join(f"            {t}" for t in uncovered)
            raise AssertionError(
                f"{len(uncovered)} 个工具既没有集成检查真正调用过，也没写豁免：\n{lines}\n"
                "            —— 要么补一条会实际调用它的检查，"
                "要么在 TOOL_COVERAGE_WAIVED 里写明理由")
        return (f"{len(all_tools)} 个工具：{len(all_tools & TOOLS_COVERED)} 个被真实调用，"
                f"{len(waived)} 个显式豁免")
    check("G2 工具集成覆盖（注册表反查）", g2)


# ================================================================
def main():
    print("=" * 74)
    print("  Mini-Agent 集成 Benchmark —— 测模块之间接没接上")
    print(f"  流程节点: {len(FLOW_NODES)} 个")
    print("=" * 74)

    bench_wiring()
    bench_cross_turn()
    bench_message_validity()
    bench_persistence()
    bench_context_mgmt()
    bench_remaining_nodes()
    bench_side_effects()
    bench_context_invariant()
    bench_coverage_guard()   # 守卫必须最后跑 —— 它统计前面所有检查的覆盖

    passed = sum(1 for _, ok in RESULTS if ok)
    total = len(RESULTS)
    print()
    print("=" * 74)
    print(f"  Integration Summary   Total: {total}  |  Passed: {passed}  |  Failed: {total - passed}")
    print("=" * 74)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
