"""
Agent 主循环 —— 对齐 Claude Code query.ts。

源文件: src/query.ts

对应关系:
  - QueryParams  → AgentLoop.__init__ 参数
  - State        → _LoopState (dataclass)
  - query()      → run()
  - queryLoop()  → _run_loop()  (内部 while True)
  - runTools()   → _execute_tool()

核心流程（对齐 queryLoop 的 while(true)):
  tool_result_budget → microcompact → autocompact → API call → tool execution
"""

import asyncio
import inspect
from dataclasses import dataclass, field
from typing import Any, AsyncGenerator, Dict, List, Optional

import anthropic
import jsonschema
from anthropic.types import Message, MessageParam, ToolUseBlock

from compact import CompactManager, MicroCompact
from .config import Config
from .retry import DEFAULT_MAX_RETRIES, with_retry
from tools.base import Tool, ToolResult, ToolUseContext
from tools.registry import ToolRegistry


# ================================================================
# State —— 对应 query.ts:207-220 State 类型
# ================================================================
@dataclass
class _LoopState:
    """
    可变跨迭代状态 —— 对应 query.ts State 类型。

    源码字段:
      messages, toolUseContext, autoCompactTracking,
      maxOutputTokensRecoveryCount, hasAttemptedReactiveCompact,
      maxOutputTokensOverride, pendingToolUseSummary,
      stopHookActive, turnCount, transition
    """
    messages: List[MessageParam]
    tool_use_context: ToolUseContext
    turn_count: int = 1
    # 以下字段在源码中存在，mini-agent 简化但保留结构
    compact_count: int = 0
    max_output_tokens_override: Optional[int] = None
    empty_response_count: int = 0   # 连续空响应计数，对齐源码的空响应重试


# ================================================================
# AgentLoop —— 对应 query() + queryLoop()
# ================================================================
class AgentLoop:
    """
    Agent 主循环 —— 对应 query.ts 的 query() 入口 + queryLoop() 内部循环。
    """

    def __init__(
        self,
        config: Config,
        tool_registry: ToolRegistry,
        prompt_builder=None,
        claude_md_loader=None,
        skill_loader=None,
        permission_context=None,  # PermissionContext —— 权限系统
        hook_configs=None,        # Dict[HookEvent, List[HookMatcher]] —— hook 系统
        transcript_store=None,    # TranscriptStore —— 对话记录
        task_poller=None,         # TaskPoller —— 后台任务轮询
        session_metadata=None,    # SessionMetadata —— 元数据管理
    ):
        self.config = config
        self.tool_registry = tool_registry
        self.compact_manager = CompactManager(config)
        self.micro_compact = MicroCompact(keep_recent=5)
        self.prompt_builder = prompt_builder
        self.claude_md_loader = claude_md_loader
        self.skill_loader = skill_loader
        self.prompt_builder = prompt_builder
        self.permission_context = permission_context  # 权限检查上下文
        self.hook_configs = hook_configs or {}         # 所有 hook 事件配置
        self.transcript_store = transcript_store       # 对话记录存储
        self.task_poller = task_poller                 # 后台任务轮询器
        self.session_metadata = session_metadata       # Session 元数据管理

        self.client = anthropic.AsyncAnthropic(
            api_key=config.api_key,
            base_url=config.base_url if config.base_url else None,
        )

        self._default_system_prompt = self._build_default_system_prompt()
        self._last_context = None  # 暴露给对话后处理（如记忆提取）

        # 中断信号 —— 对应 cc-haha 的 abortController。
        # 建在 loop 上而不是每次 run() 里新建，外部（Ctrl+C 处理器）才拿得到句柄。
        self._abort_signal = asyncio.Event()
        # 当前活跃的可取消 task（LLM 请求 / 工具执行）。对齐 OpenHarness 的
        # _interrupt_active_request() → task.cancel()：request_abort() 时 cancel
        # 它们，让正在 await 的调用立刻抛 CancelledError 被打断，而不是等它自然返回。
        self._active_tasks: set = set()

    # ---- 对应 query() 入口 ----

    async def run(
        self,
        user_message: str,
        system_prompt: Optional[str] = None,
        agent_name: str = "main",
        autonomous: bool = False,
    ) -> AsyncGenerator[str, None]:
        """
        对应 query.ts:222-242 query()。

        创建初始 State → 进入 queryLoop → yield 事件。
        """
        self._abort_signal.clear()  # 每次 run 重置，上一轮的中断不影响这一轮
        self._current_user_message = user_message  # 供每轮重建 system prompt 用
        context = ToolUseContext(
            working_dir=self.config.working_dir,
            abort_signal=self._abort_signal,
        )
        context.extra["agent_name"] = agent_name
        context.messages = [{"role": "user", "content": user_message}]

        # 注册当前 Agent 到 mailbox
        from tools.mailbox import get_mailbox
        mailbox = get_mailbox()
        if mailbox:
            mailbox.register_agent(agent_name)

        # 对应 params 中的 systemPrompt / customSystemPrompt
        if system_prompt:
            sp = system_prompt
        elif self.prompt_builder:
            sp = self.prompt_builder.build(user_message, model_id=self.config.model_id)
        else:
            sp = self._default_system_prompt

        tools = self.tool_registry.get_tool_schemas()

        # 对应 cc-haha: 进入循环前持久化用户消息
        if self.transcript_store:
            self.transcript_store.save_transcript(context.messages, meta={"goal": user_message[:200]})
            # 记录 session 元数据
            if self.session_metadata:
                self.session_metadata.upsert(
                    self.transcript_store.session_id,
                    work_dir=self.config.working_dir,
                    title=user_message[:100],
                )

        state = _LoopState(
            messages=list(context.messages),
            tool_use_context=context,
        )

        async for chunk in self._run_loop(state, sp, tools, autonomous):
            yield chunk

        # 保存最终上下文供对话后处理
        self._last_context = context

        # 重置记忆召回的去重状态（每次对话独立）
        if self.prompt_builder:
            recall = getattr(self.prompt_builder, 'memory_recall', None)
            if recall:
                recall.clear_surfaced()

    def request_abort(self) -> None:
        """
        外部请求中断当前循环 —— 对齐 OpenHarness _interrupt_active_request()。

        由 CLI 的 Ctrl+C 处理器调用。除了 set() 信号（供轮次边界检查），
        还直接 cancel 正在 await 的 LLM / 工具 task，让它们立刻抛
        CancelledError 被打断 —— 而不是等这一轮的 API 调用 / 工具跑完。
        """
        self._abort_signal.set()
        for task in list(self._active_tasks):
            if not task.done():
                task.cancel()

    # ---- 对应 queryLoop() 内部 while(true) ----

    async def _run_loop(
        self,
        state: _LoopState,
        system_prompt: str,
        tools: List[dict],
        autonomous: bool = False,
    ) -> AsyncGenerator[str, None]:
        """
        对应 query.ts:244 开始的 queryLoop()。

        源码是 `while (true)` 无限循环，通过 return Terminal 退出。

        autonomous=True 时：无 tool_use 后不退出，进入 IDLE 轮询
          → 检查 inbox → 扫描 .tasks/ → 有任务就 claim 继续工作
          → 无任务无消息超时后 shutdown
        """
        idle_cycles = 0
        MAX_IDLE_CYCLES = 3  # 最多空闲 3 轮后自动退出
        MAX_EMPTY_RESPONSES = 3  # 连续空响应上限，超过就报错退出

        while True:
            # 对应源码 line 311-324: destructure state
            context = state.tool_use_context
            turn = state.turn_count
            state.turn_count += 1

            # ---- abort 检查 ----
            # 放在轮次最顶端：Ctrl+C 之后不应该再跑 compact（那也是一次 API 调用）
            if context.abort_signal and context.abort_signal.is_set():
                yield "\n[Aborted]\n"
                return

            # ---- 轮次上限（对应 query.ts:1712-1720 maxTurns） ----
            # 没有这道闸，模型陷入 "读文件→编辑→读文件" 的循环时只能靠 Ctrl+C。
            # autonomous 模式下计数在认领新任务时重置 —— 上限是"每个任务 N 轮"，
            # 而不是"这个常驻 agent 一辈子只能跑 N 轮"。
            if turn > self.config.max_turns:
                yield f"\n[Max turns reached ({self.config.max_turns}), stopping]\n"
                return

            # ---- 后台任务轮询（对齐 pollTasks） ----
            if self.task_poller:
                self.task_poller.poll_and_inject(context.messages)

            # ---- 消息队列轮询（对齐 teammate Mailbox） ----
            from tools.send_message import drain_messages
            from tools.mailbox import SHUTDOWN_REQUEST, SHUTDOWN_APPROVED, SHUTDOWN_REJECTED
            agent_name = context.extra.get("agent_name", "main")
            inbox_msgs = drain_messages(agent_name)
            if inbox_msgs:
                for msg in inbox_msgs:
                    msg_type = msg.get("msg_type", "message")
                    sender = msg.get("from", "unknown")

                    if msg_type == SHUTDOWN_REQUEST:
                        # 收到关闭请求 — 作为高优先级 system 消息注入
                        context.messages.append({
                            "role": "user",
                            "content": (
                                f"[SHUTDOWN REQUEST from {sender}]\n"
                                f"Request ID: {msg.get('request_id', 'N/A')}\n"
                                f"Summary: {msg.get('summary', '')}\n\n"
                                f"{msg.get('message', '')}\n\n"
                                f"Respond with SendMessage(to=\"{sender}\", "
                                f"msg_type=\"shutdown_approved\" or \"shutdown_rejected\", "
                                f"request_id=\"{msg.get('request_id', '')}\", "
                                f"message=\"...\")"
                            ),
                        })
                    elif msg_type in (SHUTDOWN_APPROVED, SHUTDOWN_REJECTED):
                        status = "APPROVED" if msg_type == SHUTDOWN_APPROVED else "REJECTED"
                        context.messages.append({
                            "role": "user",
                            "content": (
                                f"[SHUTDOWN {status} by {sender}]\n"
                                f"Request ID: {msg.get('request_id', 'N/A')}\n"
                                f"{msg.get('message', '')}"
                            ),
                        })
                    else:
                        # 普通消息 / broadcast / plan_approval 等
                        context.messages.append({
                            "role": "user",
                            "content": (
                                f"[Inbox from {sender}]\n"
                                f"Summary: {msg.get('summary', '')}\n\n"
                                f"{msg.get('message', '')}"
                            ),
                        })

            # ---- 异步 Hook 轮询（对齐 async hook responses） ----
            from hooks.async_registry import check_for_async_hook_responses
            try:
                async_responses = await check_for_async_hook_responses()
                for resp in async_responses:
                    hook_name = resp.get("hook_name", "unknown")
                    response_data = resp.get("response", {})
                    if response_data:
                        context.messages.append({
                            "role": "user",
                            "content": f"[Async hook response from '{hook_name}']\n{response_data}",
                        })
            except Exception:
                pass  # 轮询失败不阻塞主流程

            # ---- tool_result_budget（源码 line 372-397） ----
            # 超过 maxResultSizeChars 的 tool_result 持久化到磁盘，
            # 用文件路径替换原始内容
            context.messages = self._apply_tool_result_budget(context.messages)

            # ---- microcompact（源码 line 415-429） ----
            context.messages = self.micro_compact.compact(context.messages)

            # ---- autocompact（源码 line 456-470） ----
            context = await self.compact_manager.check_and_compact(
                context, self.tool_registry
            )

            # ---- 记忆检索（对应 cc-haha findRelevantMemories，每轮调用） ----
            if hasattr(self, 'prompt_builder') and self.prompt_builder:
                await self._inject_memories(context.messages, turn)

            # ---- 每轮重建 system prompt（对齐 getSystemPrompt 每轮重调） ----
            # 条件规则 / 条件技能在工具执行后（步骤 13）才被激活，system prompt
            # 若只在对话开始 build 一次，新激活的规则和技能名永远进不了 LLM 视野。
            # 只有每轮重建，上一轮激活的内容才能在本轮 API call 生效。
            # fork 子 Agent（Skill fork / Dream）没传 prompt_builder，走不到这里，
            # 它们继续用外部传入的定制 system_prompt。
            if self.prompt_builder:
                system_prompt = self.prompt_builder.build(
                    getattr(self, "_current_user_message", ""),
                    model_id=self.config.model_id,
                    active_conditional_rules=(
                        self.claude_md_loader.get_active_conditional_rules()
                        if self.claude_md_loader else None
                    ),
                )

            # ---- API call（源码 claude.ts） ----
            yield f"\n--- Turn {turn} ---\n"

            # 消息规范化（对齐 normalizeMessagesForAPI）
            context.messages = self._normalize_messages(context.messages)

            llm_task = None
            try:
                llm_task = asyncio.create_task(self._call_llm(
                    system_prompt=system_prompt,
                    messages=context.messages,
                    tools=tools,
                ))
                self._active_tasks.add(llm_task)
                response = await llm_task
            except asyncio.CancelledError:
                # Ctrl+C 时 request_abort() cancel 了这个 task，正在 await 的
                # API 调用立刻被打断（第三层），这里直接退出而不是等下一轮。
                yield "\n[Aborted]\n"
                return
            except Exception as e:
                # 重试已耗尽，或错误本身不可重试（400/401/404）。
                # 关键：不让异常穿透 _run_loop —— 否则整个会话崩掉，
                # 而此刻 transcript 里的进度是完整的，用户应该能 /resume。
                yield f"\n[API call failed: {type(e).__name__}: {e}]\n"
                return
            finally:
                if llm_task is not None:
                    self._active_tasks.discard(llm_task)

            # ---- 解析响应（源码 normalizeMessages + tool_use 提取） ----
            text_content = ""
            tool_uses: List[ToolUseBlock] = []

            for block in response.content:
                if block.type == "text":
                    text_content += block.text
                    yield block.text
                elif block.type == "tool_use":
                    tool_uses.append(block)
                # thinking block (DeepSeek v4-pro): skip — 思考过程无需传给下一轮

            # ---- 空响应检测（对应 claude.ts:2402-2429） ----
            # 模型返回空 content（或只有 thinking 块）时 tool_uses 和 text 都是空，
            # 原来会直落到下面的 "no tool_use → return"，把空响应静默当成"任务完成" ——
            # 用户看到的是 agent 一声不吭就结束了。
            if not tool_uses and not text_content.strip():
                state.empty_response_count += 1
                if state.empty_response_count >= MAX_EMPTY_RESPONSES:
                    yield f"\n[Error: model returned {MAX_EMPTY_RESPONSES} empty responses, stopping]\n"
                    return
                yield f"\n[Empty response, retrying ({state.empty_response_count}/{MAX_EMPTY_RESPONSES})]\n"
                # 注意不把空 assistant 消息写进上下文 —— 空 content 会让下一次 API 调用直接 400
                context.messages.append({
                    "role": "user",
                    "content": (
                        "[System] Your last response was empty. "
                        "Continue with the task, or state explicitly that it is complete."
                    ),
                })
                continue

            state.empty_response_count = 0

            # 把 assistant 消息加入上下文
            # 注意: 过滤掉 thinking 块，因为它的 signature 在对话修改后会失效
            context.messages.append({
                "role": "assistant",
                "content": [
                    (block.model_dump() if hasattr(block, "model_dump") else block)
                    for block in response.content
                    if block.type != "thinking"
                ],
            })

            # 对应 cc-haha: assistant 消息后持久化转录（即发即弃）
            if self.transcript_store:
                self.transcript_store.save_transcript(
                    context.messages,
                    meta={"turn": turn},
                )

            # ---- 没有 tool_use → 循环结束（非 autonomous）或进入 IDLE ----
            if not tool_uses:
                if not autonomous:
                    yield "\n"
                    return  # 对应源码 return Terminal

                # ━━━ Autonomous IDLE 模式 ━━━
                agent_name = context.extra.get("agent_name", "main")
                idle_cycles += 1

                # 1. 检查 inbox
                from tools.send_message import drain_messages
                inbox_msgs = drain_messages(agent_name)
                if inbox_msgs:
                    idle_cycles = 0  # 有消息，重置计数器
                    state.turn_count = 1  # 新工作 → 重置轮次预算
                    for msg in inbox_msgs:
                        sender = msg.get("from", "unknown")
                        context.messages.append({
                            "role": "user",
                            "content": f"[Inbox from {sender}]\n{msg.get('message', '')}"
                        })
                    yield f"\n[IDLE: received {len(inbox_msgs)} message(s)]\n"
                    continue  # 回到循环顶部，LLM 处理消息

                # 2. 扫描 .tasks/ 目录
                from tasks.task_list import TaskList
                task_list = TaskList(self.config.working_dir)
                available = task_list.list_available()
                if available:
                    idle_cycles = 0
                    state.turn_count = 1  # 新任务 → 重置轮次预算
                    task = available[0]
                    claimed = task_list.claim_task(task.id, agent_name)
                    if claimed:
                        context.messages.append({
                            "role": "user",
                            "content": (
                                f"[AUTONOMOUS TASK]\n"
                                f"Task ID: {claimed.id}\n"
                                f"Subject: {claimed.subject}\n"
                                f"Description: {claimed.description}\n\n"
                                f"You have claimed this task. Complete it now."
                            ),
                        })
                        yield f"\n[IDLE: claimed task '{claimed.id}']\n"
                        continue  # 回到循环顶部，LLM 执行任务

                # 3. 超时 → shutdown
                if idle_cycles >= MAX_IDLE_CYCLES:
                    yield f"\n[IDLE: no tasks or messages for {MAX_IDLE_CYCLES} cycles, shutting down]\n"
                    return

                yield f"\n[IDLE: waiting for tasks... ({idle_cycles}/{MAX_IDLE_CYCLES})]\n"
                await asyncio.sleep(0.5)  # 避免空转
                continue

            # ---- 执行工具（源码 runTools / toolOrchestration.ts） ----
            # 分区：并行安全的工具批量执行，破坏性工具顺序执行
            tool_results: List[MessageParam] = []
            batches = self._partition_tool_calls(tool_uses)

            for batch in batches:
                if batch["is_concurrency_safe"] and len(batch["blocks"]) > 1:
                    # 并行执行
                    yield f"\n[Executing {len(batch['blocks'])} tools in parallel: {', '.join(tu.name for tu in batch['blocks'])}]\n"
                    # return_exceptions=True：某个工具在 _execute_tool 的 try/except
                    # 覆盖范围之外抛异常时，不连累同批其他工具。漏掉任何一个
                    # tool_result 都会让下一次 API 调用 400（tool_use 没有配对结果）。
                    parallel_results = await asyncio.gather(*[
                        self._execute_tool(tu, context) for tu in batch["blocks"]
                    ], return_exceptions=True)
                    parallel_results = [
                        self._exception_to_tool_result(tu, r)
                        for tu, r in zip(batch["blocks"], parallel_results)
                    ]
                    for tu, (tool, result) in zip(batch["blocks"], parallel_results):
                        preview = result.content
                        if len(preview) > 500:
                            preview = preview[:500] + "..."
                        if preview:
                            yield preview + "\n"
                        tool_results.append({
                            "role": "user",
                            "content": [dict(tool.map_result_to_block_param(result, tu.id))],
                        })
                        if result.context_modifier:
                            result.context_modifier(context)
                else:
                    # 顺序执行
                    for tu in batch["blocks"]:
                        yield f"\n[Executing: {tu.name}]\n"
                        tool, result = await self._execute_tool(tu, context)

                        preview = result.content
                        if len(preview) > 500:
                            preview = preview[:500] + "..."
                        if preview:
                            yield preview + "\n"

                        tool_results.append({
                            "role": "user",
                            "content": [dict(tool.map_result_to_block_param(result, tu.id))],
                        })

                        if result.context_modifier:
                            result.context_modifier(context)

            context.messages.extend(tool_results)

            # 对应 cc-haha: 工具结果后持久化转录
            if self.transcript_store:
                self.transcript_store.save_transcript(
                    context.messages,
                    meta={"turn": turn, "tool_count": len(tool_uses)},
                )

            # ---- 条件规则 + 技能发现（对应 claudemd.ts + loadSkillsDir.ts 的文件触发路径） ----
            # 收集本轮触碰的文件路径
            touched_files = self._collect_touched_files(tool_uses)

            if touched_files:
                # 激活匹配的条件规则
                if self.claude_md_loader:
                    self.claude_md_loader.activate_rules_for_paths(touched_files)

                # 动态技能发现
                if self.skill_loader:
                    dirs = self.skill_loader.discover_skill_dirs(touched_files, context.working_dir)
                    if dirs:
                        self.skill_loader.add_skill_directories(dirs)
                    self.skill_loader.activate_conditional_for_paths(touched_files, context.working_dir)

            # 回到 while True 顶部继续

    # ---- 对应 applyToolResultBudget（源码 query.ts:372-397 + toolResultStorage.ts） ----

    def _apply_tool_result_budget(
        self, messages: List[MessageParam], max_chars: int = 50_000
    ) -> List[MessageParam]:
        """
        对应 applyToolResultBudget()。

        超过 max_chars 的 tool_result 持久化到临时文件，
        用文件路径替换原始内容。
        """
        # 跟随 working_dir 的项目临时目录（而非全局系统 temp，避免跨项目冲突）
        import os
        tmpdir = os.path.join(self.config.working_dir, ".claude", "tmp")
        os.makedirs(tmpdir, exist_ok=True)

        result = []
        for msg in messages:
            content = msg.get("content")
            if not isinstance(content, list):
                result.append(msg)
                continue

            new_content = []
            modified = False
            for block in content:
                if not isinstance(block, dict):
                    new_content.append(block)
                    continue
                if block.get("type") == "tool_result":
                    text = block.get("content", "")
                    if isinstance(text, str) and len(text) > max_chars:
                        # 持久化到磁盘
                        import hashlib
                        digest = hashlib.md5(text.encode()).hexdigest()[:8]
                        filepath = f"{tmpdir}/mini-agent-result-{digest}.txt"
                        with open(filepath, "w", encoding="utf-8") as f:
                            f.write(text)
                        new_block = dict(block)
                        new_block["content"] = (
                            f"[Tool result persisted to {filepath} ({len(text)} chars). "
                            f"Read the file with Read tool to access full content.]\n\n"
                            f"Preview: {text[:500]}..."
                        )
                        new_content.append(new_block)
                        modified = True
                        continue
                new_content.append(block)

            if modified:
                msg = dict(msg)
                msg["content"] = new_content
            result.append(msg)

        return result

    # ---- 收集触碰的文件（对应 claudemd.ts 的条件规则触发） ----

    @staticmethod
    def _collect_touched_files(tool_uses: List[ToolUseBlock]) -> List[str]:
        """从本轮 tool_use 中提取触碰的文件路径"""
        paths = []
        for tu in tool_uses:
            inp = tu.input if isinstance(tu.input, dict) else {}
            for key in ("file_path", "notebook_path", "path"):
                val = inp.get(key)
                if val and isinstance(val, str):
                    paths.append(val)
                    break
        return paths

    # ---- 分区工具调用（对应 toolOrchestration.ts partitionToolCalls） ----

    def _partition_tool_calls(self, tool_uses: List[ToolUseBlock]) -> List[dict]:
        """
        对应 toolOrchestration.ts:91-116 partitionToolCalls()。

        将工具调用列表分区为 batch：
          - 连续的并行安全工具 → 合并到一个 batch
          - 破坏性工具 → 单独一个 batch
        """
        batches = []
        for tu in tool_uses:
            tool = self.tool_registry.get(tu.name)
            is_safe = False
            if tool is not None:
                try:
                    input_data = tu.input if isinstance(tu.input, dict) else {}
                    is_safe = tool.is_concurrency_safe(input_data)
                except Exception:
                    is_safe = False

            if is_safe and batches and batches[-1]["is_concurrency_safe"]:
                # 追加到上一个并行安全 batch
                batches[-1]["blocks"].append(tu)
            else:
                batches.append({
                    "is_concurrency_safe": is_safe,
                    "blocks": [tu],
                })

        return batches

    # ---- 消息规范化（对应 messages.ts normalizeMessagesForAPI） ----

    @staticmethod
    def _normalize_messages(messages: List[MessageParam]) -> List[MessageParam]:
        """
        对应 normalizeMessagesForAPI() 的核心步骤（简化版）。

        在 API 调用前执行：
          1. 合并连续的同 role user 消息
          2. 过滤 orphaned thinking-only assistant 消息
          3. 确保 assistant 消息有 non-empty content
        """
        if not messages:
            return messages

        result = []
        for msg in messages:
            content = msg.get("content")

            # 跳过空消息
            if not content:
                continue

            # 处理 list 类型的 content
            if isinstance(content, list):
                # 过滤掉 whitespace-only text blocks
                cleaned = [
                    b for b in content
                    if not (isinstance(b, dict) and b.get("type") == "text" and not b.get("text", "").strip())
                ]
                if not cleaned:
                    continue
                msg = dict(msg)
                msg["content"] = cleaned

            # 合并连续的 user 消息
            if msg["role"] == "user" and result and result[-1]["role"] == "user":
                prev = result[-1]
                prev_content = prev.get("content", "")
                new_content = msg.get("content", "")

                if isinstance(prev_content, str) and isinstance(new_content, str):
                    prev["content"] = prev_content + "\n" + new_content
                elif isinstance(prev_content, list) and isinstance(new_content, list):
                    prev["content"] = prev_content + new_content
                else:
                    result.append(msg)
            else:
                result.append(msg)

        return result

    # ---- API 调用（对应 claude.ts） ----

    async def _call_llm(
        self,
        system_prompt: str,
        messages: List[MessageParam],
        tools: List[dict],
    ) -> Message:
        """
        调用 Anthropic API —— 带重试退避（对齐 withRetry.ts）。

        网络抖动 / 429 限流 / 5xx 过载都会退避重试。重试进度直接 print
        （对齐 compact_warning 的做法，退避期间用户能看到实时反馈）。
        重试耗尽后异常原样抛出，交给 _run_loop 兜底。
        """

        def _note(attempt: int, delay: float, err: Exception) -> None:
            print(
                f"\n[API {type(err).__name__}] {err} "
                f"—— 第 {attempt}/{DEFAULT_MAX_RETRIES} 次重试，{delay:.1f}s 后",
                flush=True,
            )

        return await with_retry(
            lambda: self.client.messages.create(
                model=self.config.model_id,
                max_tokens=8000,
                system=system_prompt,
                messages=messages,
                tools=tools,
            ),
            on_retry=_note,
        )

    # ---- 工具执行（对应 toolOrchestration.ts） ----

    async def _execute_tool(
        self,
        tool_use: ToolUseBlock,
        context: ToolUseContext,
    ) -> tuple:
        """执行单个工具调用 —— 对应 runTools 中的单工具路径。返回 (tool, result) 以便调用 tool.map_result_to_block_param"""
        tool_name = tool_use.name
        tool = self.tool_registry.get(tool_name)

        if tool is None:
            return (
                type('_unknown', (), {'name': tool_name, 'map_result_to_block_param': lambda s, r, tid: ToolResult(
                    content=f"Error: Unknown tool '{tool_name}'", is_error=True
                ).to_block_param(tid)})(),
                ToolResult(content=f"Error: Unknown tool '{tool_name}'", is_error=True),
            )

        # ---- abort 检查（对齐 OpenHarness toolExecution.ts:415）----
        # 用户已中断时跳过真正执行，直接返回 cancelled 结果，保证每个
        # tool_use 都有配对的 tool_result（否则下一次 API 调用 400）。
        if context.abort_signal and context.abort_signal.is_set():
            return (tool, ToolResult(content="Tool cancelled: user interrupted", is_error=True))

        try:
            input_data = (
                tool_use.input if isinstance(tool_use.input, dict)
                else dict(tool_use.input) if tool_use.input
                else {}
            )

            # ---- 参数校验（对应 toolExecution.ts:615-730） ----
            # 没有这一步，模型漏传必填参数会在工具内部炸成 KeyError，被最外层
            # except 兜成笼统的 "Tool execution error: 'command'" —— 模型看不懂
            # 错在哪，大概率原样重试同一个非法调用。
            validation_error = await self._validate_tool_input(tool, input_data, context)
            if validation_error is not None:
                result = ToolResult(
                    content=f"InputValidationError: {validation_error}", is_error=True
                )
                await self._run_post_tool_use_failure_hook(
                    tool_name, input_data, tool_use.id, result
                )
                return (tool, result)

            # ---- PreToolUse Hook（对应 cc-haha runPreToolUseHooks） ----
            pre_result = await self._run_pre_tool_use_hook(tool_name, input_data, tool_use.id)
            if pre_result is not None and pre_result.behavior == "deny":
                return (
                    tool,
                    ToolResult(content=f"Hook blocked: {pre_result.message}", is_error=True),
                )

            # ---- 权限检查（对应 checkPermissionsAndCallTool） ----
            if self.permission_context is not None:
                permission_result = await self._check_permission(tool_name, input_data)
                if permission_result is not None:
                    if isinstance(permission_result, type) and hasattr(permission_result, 'behavior'):
                        pass  # not relevant
                    behavior = getattr(permission_result, 'behavior', 'deny')
                    message = getattr(permission_result, 'message', '')
                    updated_input = getattr(permission_result, 'updated_input', None)

                    if behavior == "deny":
                        result = ToolResult(content=f"Permission denied: {message}", is_error=True)
                        await self._run_post_tool_use_failure_hook(tool_name, input_data, tool_use.id, result)
                        return (tool, result)
                    elif behavior == "allow":
                        if updated_input is not None:
                            input_data = updated_input

            # ---- 工具执行包成可取消 task（对齐 OpenHarness 的取消传播）----
            # 直接 await tool.call 的话，Ctrl+C 时 request_abort() 无法打断它。
            # 包成 task 注册进 _active_tasks，abort 时 cancel，工具内部（如
            # BashTool）会 catch CancelledError 清理子进程后 re-raise，这里再
            # 兜成 cancelled 结果回填给模型。
            tool_task = asyncio.create_task(tool.call(input_data, context))
            self._active_tasks.add(tool_task)
            try:
                result = await tool_task
            except asyncio.CancelledError:
                result = ToolResult(content="Tool cancelled: user interrupted", is_error=True)
            finally:
                self._active_tasks.discard(tool_task)

            # ---- PostToolUse Hook（对应 cc-haha runPostToolUseHooks） ----
            await self._run_post_tool_use_hook(tool_name, input_data, tool_use.id, result)

            return (tool, result)
        except Exception as e:
            error_result = ToolResult(content=f"Tool execution error: {str(e)}", is_error=True)
            await self._run_post_tool_use_failure_hook(tool_name, input_data, tool_use.id, error_result)
            return (
                tool,
                ToolResult(content=f"Tool execution error: {str(e)}", is_error=True),
            )

    def _exception_to_tool_result(self, tool_use: ToolUseBlock, outcome):
        """
        把 gather(return_exceptions=True) 的结果归一化成 (tool, ToolResult)。

        正常结果原样返回；逃逸出来的异常转成 is_error 结果，保证每个
        tool_use 都有配对的 tool_result。
        """
        if not isinstance(outcome, BaseException):
            return outcome

        tool = self.tool_registry.get(tool_use.name)
        result = ToolResult(
            content=f"Tool execution error: {type(outcome).__name__}: {outcome}",
            is_error=True,
        )
        if tool is None:
            tool = type('_unknown', (), {
                'name': tool_use.name,
                'map_result_to_block_param': lambda s, r, tid: r.to_block_param(tid),
            })()
        return (tool, result)

    async def _validate_tool_input(
        self,
        tool: Tool,
        input_data: dict,
        context: ToolUseContext,
    ) -> Optional[str]:
        """
        对应 toolExecution.ts 的三段校验，返回错误消息或 None：
          1. required 字段缺失 —— 单独处理，错误消息里带上可用参数列表
          2. jsonschema 全量校验 —— 类型、枚举、数值范围
          3. 工具自定义 validate_input() —— 可能是 async（如 SkillTool）

        源码用 zod 的 safeParse()；这里用 jsonschema 校验现有的手写 dict schema，
        效果等价且 31 个工具一个都不用改（工具的 schema 是 Claude Code 源码的
        1:1 对照，改成 pydantic 会破坏这层对应关系）。
        """
        try:
            schema = tool.input_schema() or {}
        except Exception:
            schema = {}  # schema 生成失败不该挡住工具执行

        missing = [f for f in schema.get("required", []) if f not in input_data]
        if missing:
            available = list(schema.get("properties", {}).keys())
            return (
                f"missing required parameter(s): {', '.join(missing)}. "
                f"{tool.name} accepts: {', '.join(available) if available else '(no properties declared)'}"
            )

        # ---- jsonschema 全量校验 ----
        # 没有这一步，timeout="30s" 会一路传到工具内部炸成
        # "unsupported operand type(s) for /: 'str' and 'float'"，模型看不懂；
        # offset=-5 甚至完全不报错，直接返回行号为负的内容。
        if schema:
            try:
                jsonschema.validate(input_data, schema)
            except jsonschema.ValidationError as e:
                field = ".".join(str(p) for p in e.absolute_path) or "(root)"
                return f"'{field}': {e.message}"
            except jsonschema.SchemaError:
                pass  # schema 自身写错了不该挡住工具执行

        error = tool.validate_input(input_data, context)
        if inspect.isawaitable(error):
            error = await error
        return error

    # ---- 权限检查（对应 checkPermissionsAndCallTool 的权限部分） ----

    async def _check_permission(
        self,
        tool_name: str,
        input_data: dict,
    ):
        """
        对应 checkPermissionsAndCallTool() 中的权限检查部分。

        流程：
          1. 调用 has_permissions_to_use_tool() → 规则+模式判断
          2. allow → 直接返回 allow
          3. deny  → 直接返回 deny
          4. ask   → 运行 hooks → 如果 hooks 没决策 → CLI 交互
        """
        from permissions.types import (
            PermissionAllowDecision,
            PermissionAskDecision,
            PermissionDenyDecision,
        )

        # ---- 步骤 1: 规则 + 模式判断 ----
        decision = await self.permission_context.check_permission(
            tool_name=tool_name,
            tool_input=input_data,
        )

        # 直接 allow 或 deny → 返回
        if isinstance(decision, PermissionAllowDecision) or isinstance(decision, PermissionDenyDecision):
            return decision

        # 是 ask → 继续处理
        if isinstance(decision, PermissionAskDecision):
            # ---- 步骤 2: 运行 hooks（对应 runHooks） ----
            hook_result = await self.permission_context.run_hooks(
                tool_name=tool_name,
                tool_input=input_data,
            )

            if hook_result is not None:
                behavior = getattr(hook_result, 'behavior', '')
                if behavior in ("allow", "deny"):
                    return hook_result

            # ---- 步骤 3: CLI 交互（对应 handleInteractivePermission） ----
            from permissions.cli_handler import handle_interactive_permission

            user_decision = await handle_interactive_permission(
                ask_decision=decision,
                tool_name=tool_name,
                tool_input=input_data,
                permission_context=self.permission_context,
            )
            return user_decision

        # 其他情况（passthrough 等）→ 默认 allow
        return PermissionAllowDecision(updated_input=input_data)

    # ---- 默认 system prompt（对齐 DEFAULT_AGENT_PROMPT, prompts.ts:758） ----

    # ---- 记忆检索（对应 cc-haha findRelevantMemories 每轮调用） ----

    async def _inject_memories(self, messages: list, turn: int) -> None:
        """每轮 LLM 调用前检索相关记忆，注入为 system-reminder"""
        if not self.prompt_builder:
            return
        recall = getattr(self.prompt_builder, 'memory_recall', None)
        if not recall:
            return

        # 从最新一条 user 消息提取 query
        query = ""
        for msg in reversed(messages):
            if isinstance(msg, dict) and msg.get("role") == "user":
                content = msg.get("content", "")
                if isinstance(content, str):
                    query = content
                break
        if not query:
            return

        try:
            relevant = await recall.find_relevant(
                query=query,
                model_id=self.config.model_id,
                api_key=self.config.api_key,
                base_url=self.config.base_url or "",
                top_k=3,
            )
            if relevant:
                reminder = recall.format_recall_result(relevant)
                messages.insert(0, {
                    "role": "user",
                    "content": f"<system-reminder>\n{reminder}\n</system-reminder>",
                })
        except Exception:
            pass  # 检索失败不阻塞主流程

    # ---- Hook 触发（对应 cc-haha runPreToolUseHooks / runPostToolUseHooks） ----

    async def _run_pre_tool_use_hook(self, tool_name: str, input_data: dict, tool_use_id: str):
        """PreToolUse hook —— 工具执行前触发，可以阻止"""
        from hooks import HookEvent, HookInput, execute_hooks

        matchers = self.hook_configs.get(HookEvent.PRE_TOOL_USE, [])
        if not matchers:
            return None

        hook_input = HookInput(
            hook_event_name=HookEvent.PRE_TOOL_USE.value,
            cwd=self.config.working_dir,
            tool_name=tool_name,
            tool_input=input_data,
            tool_use_id=tool_use_id,
        )

        async for result in execute_hooks(
            HookEvent.PRE_TOOL_USE, hook_input, matchers,
            match_query=tool_name, working_dir=self.config.working_dir,
            api_config={"api_key": self.config.api_key, "base_url": self.config.base_url or "", "model_id": self.config.model_id},
            tool_registry=self.tool_registry, config=self.config,
        ):
            if result.output and result.output.decision:
                d = result.output.decision
                if d.behavior in ("deny", "block"):
                    return d
        return None

    async def _run_post_tool_use_hook(self, tool_name: str, input_data: dict, tool_use_id: str, result):
        """PostToolUse hook —— 工具执行成功后触发"""
        from hooks import HookEvent, HookInput, execute_hooks

        matchers = self.hook_configs.get(HookEvent.POST_TOOL_USE, [])
        if not matchers:
            return

        hook_input = HookInput(
            hook_event_name=HookEvent.POST_TOOL_USE.value,
            cwd=self.config.working_dir,
            tool_name=tool_name,
            tool_input=input_data,
            tool_use_id=tool_use_id,
        )

        async for _ in execute_hooks(
            HookEvent.POST_TOOL_USE, hook_input, matchers,
            match_query=tool_name, working_dir=self.config.working_dir,
            api_config={"api_key": self.config.api_key, "base_url": self.config.base_url or "", "model_id": self.config.model_id},
        ):
            pass  # PostToolUse 不阻塞，只收集输出

    async def _run_post_tool_use_failure_hook(self, tool_name: str, input_data: dict, tool_use_id: str, result):
        """PostToolUseFailure hook —— 工具执行失败后触发"""
        from hooks import HookEvent, HookInput, execute_hooks

        matchers = self.hook_configs.get(HookEvent.POST_TOOL_USE_FAILURE, [])
        if not matchers:
            return

        hook_input = HookInput(
            hook_event_name=HookEvent.POST_TOOL_USE_FAILURE.value,
            cwd=self.config.working_dir,
            tool_name=tool_name,
            tool_input=input_data,
            tool_use_id=tool_use_id,
        )

        async for _ in execute_hooks(
            HookEvent.POST_TOOL_USE_FAILURE, hook_input, matchers,
            match_query=tool_name, working_dir=self.config.working_dir,
            api_config={"api_key": self.config.api_key, "base_url": self.config.base_url or "", "model_id": self.config.model_id},
        ):
            pass

    def _build_default_system_prompt(self) -> str:
        """对应 DEFAULT_AGENT_PROMPT: prompts.ts:758"""
        return (
            "You are an agent for Claude Code, Anthropic's official CLI for Claude. "
            "Given the user's message, you should use the tools available to complete "
            "the task. Complete the task fully—don't gold-plate, but don't leave it "
            "half-done. When you complete the task, respond with a concise report "
            "covering what was done and any key findings — the caller will relay this "
            "to the user, so it only needs the essentials."
        )
