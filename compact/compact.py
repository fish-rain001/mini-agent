"""
上下文压缩管理 —— 借鉴 Claude Code compact.ts 的核心逻辑。

当 token 用量超过阈值时自动触发压缩：
1. 将历史对话发给 LLM 生成摘要
2. 保留最后几轮完整消息
3. 用摘要替换早期历史

对比 Claude Code:
  - compact.ts:  调用 LLM 生成摘要 → 重建消息列表 → 重新注入 CLAUDE.md/skills
  - CompactManager: 简化版，核心逻辑相同
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import TYPE_CHECKING, Optional

from anthropic.types import MessageParam

from .grouping import group_messages_by_api_round
from .compact_warning import should_warn_before_compact, get_compact_warning_state

if TYPE_CHECKING:
    from agent.config import Config
    from tools.base import ToolUseContext

# ---- 对齐 compact/prompt.ts ----
# NO_TOOLS_PREAMBLE: prompt.ts line 19-26
_NO_TOOLS_PREAMBLE = """CRITICAL: Respond with TEXT ONLY. Do NOT call any tools.

- Do NOT use Read, Bash, Grep, Glob, Edit, Write, or ANY other tool.
- You already have all the context you need in the conversation above.
- Tool calls will be REJECTED and will waste your only turn — you will fail the task.
- Your entire response must be plain text: an <analysis> block followed by a <summary> block.

"""

# DETAILED_ANALYSIS_INSTRUCTION_BASE: prompt.ts line 31-44
_DETAILED_ANALYSIS_INSTRUCTION_BASE = """Before providing your final summary, wrap your analysis in <analysis> tags to organize your thoughts and ensure you've covered all necessary points. In your analysis process:

1. Chronologically analyze each message and section of the conversation. For each section thoroughly identify:
   - The user's explicit requests and intents
   - Your approach to addressing the user's requests
   - Key decisions, technical concepts and code patterns
   - Specific details like:
     - file names
     - full code snippets
     - function signatures
     - file edits
   - Errors that you ran into and how you fixed them
   - Pay special attention to specific user feedback that you received, especially if the user told you to do something differently.
2. Double-check for technical accuracy and completeness, addressing each required element thoroughly."""


class CompactManager:
    """
    上下文压缩管理器。
    """

    def __init__(self, config: Config):
        self.config = config
        self._compact_count = 0
        self._consecutive_failures = 0

    async def check_and_compact(
        self,
        context: ToolUseContext,
        tool_registry,  # ToolRegistry
    ) -> ToolUseContext:
        """
        检查是否需要 compact，如果超过阈值就执行。
        对应 Claude Code 中 autocompact() 的调用位置（query.ts 循环顶部）。
        """
        # ---- 熔断（对齐 OpenHarness MAX_CONSECUTIVE_AUTOCOMPACT_FAILURES）----
        # 上下文已经大到压不动时，每轮都重试压缩只是持续烧钱。
        if self._consecutive_failures >= self._MAX_CONSECUTIVE_FAILURES:
            return context

        estimated_tokens = self._estimate_tokens(context.messages)

        threshold = int(self.config.max_context_tokens * self.config.compact_threshold)

        # 清除上一轮的抑制——新一轮允许再次预警
        get_compact_warning_state().clear()

        # 接近阈值但未触发？预警用户
        if should_warn_before_compact(estimated_tokens, threshold):
            print(f"\n[Context usage: ~{estimated_tokens}/{self.config.max_context_tokens} tokens "
                  f"— compact may trigger soon]\n")

        if estimated_tokens < threshold:
            return context

        # 需要 compact
        result = await self._do_compact(context, tool_registry)

        # 压缩成功后抑制预警——刚压完不需要再提醒
        get_compact_warning_state().suppress()

        return result

    # 对应 compact.ts:228-229
    _MAX_PTL_RETRIES = 3
    _PTL_RETRY_MARKER = "[Earlier conversation truncated for compaction retry]"
    _PROMPT_TOO_LONG_PREFIX = "PROMPT_TOO_LONG"

    # 摘要调用的超时与熔断（对齐 OpenHarness COMPACT_TIMEOUT_SECONDS / MAX_CONSECUTIVE_AUTOCOMPACT_FAILURES）
    _SUMMARY_TIMEOUT_S = 25.0
    _SUMMARY_MAX_RETRIES = 2       # 压缩不是主路径，别花 10 次退避
    _MAX_CONSECUTIVE_FAILURES = 3

    async def _do_compact(
        self,
        context: ToolUseContext,
        tool_registry,
    ) -> ToolUseContext:
        """
        执行上下文压缩。
        按 API round 分组，保留最后几组完整轮次，之前的调 LLM 生成摘要。
        分组确保不会拆分 tool_use/tool_result 配对。
        支持 PTL (Prompt Too Long) 重试。
        """
        self._compact_count += 1
        messages = context.messages

        # 按 API round 分组
        groups = group_messages_by_api_round(messages)
        if len(groups) < 3:
            return context  # 至少需要 3 组（1 组总结、2 组保留）

        print(f"\n[Compact #{self._compact_count}: compressing context "
              f"({len(groups)} rounds, {len(messages)} messages)...]\n")

        # 保留最后 2 组完整轮次
        keep_groups = 2
        to_summarize = [msg for group in groups[:-keep_groups] for msg in group]
        keep = [msg for group in groups[-keep_groups:] for msg in group]

        # 确保 to_summarize 第一条是 user 消息
        if to_summarize and to_summarize[0].get("role") == "assistant":
            to_summarize.insert(0, {
                "role": "user",
                "content": self._PTL_RETRY_MARKER,
            })

        # ---- PTL 重试循环（对应 compact.ts:450-491） ----
        summary = None
        for ptl_attempt in range(self._MAX_PTL_RETRIES + 1):
            summary = await self._generate_summary(to_summarize)

            if not summary or not summary.startswith(self._PROMPT_TOO_LONG_PREFIX):
                break  # 成功

            # PTL: 丢弃头部 1 组
            if ptl_attempt < self._MAX_PTL_RETRIES:
                # 先摘掉上一轮插入的合成标记 —— 否则它会被当成"最旧一组"丢掉，
                # 丢完再插回来，真实内容一条没少，重试原地空转。
                if to_summarize and to_summarize[0].get("content") == self._PTL_RETRY_MARKER:
                    to_summarize = to_summarize[1:]
                groups_to_summarize = group_messages_by_api_round(to_summarize)
                if len(groups_to_summarize) <= 1:
                    break  # 只剩 1 组，没得丢了
                groups_to_summarize = groups_to_summarize[1:]  # 丢弃最前面 1 组
                to_summarize = [msg for group in groups_to_summarize for msg in group]
                if to_summarize and to_summarize[0].get("role") != "user":
                    to_summarize.insert(0, {
                        "role": "user",
                        "content": self._PTL_RETRY_MARKER,
                    })
                print(f"[Compact PTL retry {ptl_attempt + 1}: "
                      f"dropped oldest round, {len(to_summarize)} messages remaining]\n")

        if summary is None or summary.startswith(self._PROMPT_TOO_LONG_PREFIX):
            # passthrough：保持原消息不变。绝不能拿失败结果去替换历史。
            self._consecutive_failures += 1
            print(f"[Compact failed ({self._consecutive_failures}/"
                  f"{self._MAX_CONSECUTIVE_FAILURES}): context unchanged]\n")
            if self._consecutive_failures >= self._MAX_CONSECUTIVE_FAILURES:
                print("[Compact disabled after repeated failures]\n")
            return context

        self._consecutive_failures = 0

        # 重建消息列表
        summary_msg: MessageParam = {
            "role": "user",
            "content": f"[Earlier conversation summary]\n{summary}",
        }

        context.messages = [summary_msg] + keep

        print(f"[Compact done: {len(to_summarize)} messages → 1 summary, "
              f"{len(keep)} messages kept]\n")

        return context

    async def _generate_summary(
        self,
        messages: list[MessageParam],
    ) -> Optional[str]:
        """
        调用 LLM 生成对话摘要 —— 使用源码 prompt.ts 的 BASE_COMPACT_PROMPT（line 61-143）。

        返回值三态：
          str（正常）            → 摘要正文
          _PROMPT_TOO_LONG_PREFIX → 上下文超限，调用方丢弃最旧一组后重试
          None                   → 其它失败（网络/超时/空响应），调用方保持原上下文不变
        """
        import anthropic

        # 对应 BASE_COMPACT_PROMPT + NO_TOOLS_PREAMBLE（prompt.ts:19-26）
        compact_prompt = f"""{_NO_TOOLS_PREAMBLE}Your task is to create a detailed summary of the conversation so far, paying close attention to the user's explicit requests and your previous actions.
This summary should be thorough in capturing technical details, code patterns, and architectural decisions that would be essential for continuing development work without losing context.

{_DETAILED_ANALYSIS_INSTRUCTION_BASE}

Your summary should include the following sections:

1. Primary Request and Intent: Capture all of the user's explicit requests and intents in detail
2. Key Technical Concepts: List all important technical concepts, technologies, and frameworks discussed.
3. Files and Code Sections: Enumerate specific files and code sections examined, modified, or created. Pay special attention to the most recent messages and include full code snippets where applicable and include a summary of why this file read or edit is important.
4. Errors and fixes: List all errors that you ran into, and how you fixed them. Pay special attention to specific user feedback that you received, especially if the user told you to do something differently.
5. Problem Solving: Document problems solved and any ongoing troubleshooting efforts.
6. All user messages: List ALL user messages that are not tool results. These are critical for understanding the users' feedback and changing intent.
7. Pending Tasks: Outline any pending tasks that you have explicitly been asked to work on.
8. Current Work: Describe in detail precisely what was being worked on immediately before this summary request, paying special attention to the most recent messages from both user and assistant. Include file names and code snippets where applicable.
9. Optional Next Step: List the next step that you will take that is related to the most recent work you were doing. IMPORTANT: ensure that this step is DIRECTLY in line with the user's most recent explicit requests, and the task you were working on immediately before this summary request. If your last task was concluded, then only list next steps if they are explicitly in line with the users request. Do not start on tangential requests or really old requests that were already completed without confirming with the user first.
                       If there is a next step, include direct quotes from the most recent conversation showing exactly what task you were working on and where you left off. This should be verbatim to ensure there's no drift in task interpretation.

Here's an example of how your output should be structured:

<example>
<analysis>
[Your thought process, ensuring all points are covered thoroughly and accurately]
</analysis>

<summary>
1. Primary Request and Intent:
   [Detailed description]

2. Key Technical Concepts:
   - [Concept 1]
   - [...]

3. Files and Code Sections:
   - [File Name 1]
      - [Summary of why this file is important]
      - [Important Code Snippet]
   - [...]

4. Errors and fixes:
    - [Detailed description of error 1]:
      - [How you fixed the error]
      - [User feedback on the error if any]
    - [...]

5. Problem Solving:
   [Description of solved problems and ongoing troubleshooting]

6. All user messages:
    - [Detailed non tool use user message]
    - [...]

7. Pending Tasks:
   - [Task 1]
   - [...]

8. Current Work:
   [Precise description of current work]

9. Optional Next Step:
   [Optional Next step to take]

</summary>
</example>

Please provide your summary based on the conversation so far, following this structure and ensuring precision and thoroughness in your response."""

        # 延迟导入：agent/__init__ 会 import loop，loop 又 import compact，模块级导入会成环
        from agent.retry import with_retry

        client = anthropic.AsyncAnthropic(
            api_key=self.config.api_key,
            base_url=self.config.base_url if self.config.base_url else None,
        )

        async def _once():
            return await asyncio.wait_for(
                client.messages.create(
                    model=self.config.model_id,
                    max_tokens=2000,
                    system=compact_prompt,
                    messages=messages,
                ),
                timeout=self._SUMMARY_TIMEOUT_S,
            )

        try:
            response = await with_retry(_once, max_retries=self._SUMMARY_MAX_RETRIES)
        except Exception as e:
            # PTL 单独返回标记 —— 调用方据此走"丢弃最旧一组重试"分支。
            # 其余失败一律返回 None：绝不能把错误文本当摘要返回，
            # 那会让 _do_compact 用 "Summary failed: ..." 替换掉整段历史。
            if self._is_prompt_too_long(e):
                return self._PROMPT_TOO_LONG_PREFIX
            print(f"[Compact: summary call failed ({type(e).__name__}: {e})]\n")
            return None

        for block in response.content:
            if block.type == "text" and block.text.strip():
                return block.text
        return None  # 空响应也算失败，走 passthrough

    @staticmethod
    def _is_prompt_too_long(err: Exception) -> bool:
        """识别"上下文超限"类错误 —— 这类要走 PTL 重试，不是普通失败"""
        text = str(err).lower()
        return any(needle in text for needle in (
            "prompt is too long",
            "input length and max_tokens exceed context limit",
            "context_length_exceeded",
            "too many tokens",
        ))

    # CJK（中日韩）字符区间 —— 用于分类计数
    _CJK_RE = re.compile(r"[一-鿿぀-ヿ가-힯]")

    def _estimate_tokens(self, messages: list) -> int:
        """
        粗略估算 token 数。Claude Code 用真 tokenizer（tokenCountWithEstimation）。

        按字符类分开算，而不是用单一常数：
          CJK    ≈ 1.5 字符/token
          其余   ≈ 4   字符/token（英文、代码、JSON 结构）

        原来一律 `chars // 2` 在纯英文/代码对话下高估约 2 倍，会过早触发压缩；
        而 OpenHarness 一律 `chars // 4` 又会把中文低估 2~3 倍，有真溢出风险。
        中英混合的项目两个常数都不合适，所以分类计数。
        """
        cjk = 0
        other = 0
        for m in messages:
            content = m.get("content", "")
            text = content if isinstance(content, str) else json.dumps(content, default=str)
            n_cjk = len(self._CJK_RE.findall(text))
            cjk += n_cjk
            other += len(text) - n_cjk
        return int(cjk / 1.5 + other / 4)
