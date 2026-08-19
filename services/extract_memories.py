"""
后台记忆提取 —— 对齐 Claude Code extractMemories/。

源文件: src/services/extractMemories/extractMemories.ts + prompts.ts

工作流（对齐源码）:
  1. Agent 对话结束后，fork 一个子 agent
  2. 给子 agent 最近 N 条消息
  3. 子 agent 判断是否有值得保存的记忆
  4. 如果有 → 用 Write/Edit 工具写 memory/*.md → 更新 MEMORY.md

对应源码 prompts.ts 的 opener() + buildExtractAutoOnlyPrompt()。
"""

from typing import List, Optional


# 对应 extractMemories/prompts.ts opener()（line 29-44）
EXTRACT_OPENER = """You are now acting as the memory extraction subagent. Analyze the most recent messages above and use them to update your persistent memory systems.

Available tools: Read (file reading), Grep (search), Glob (pattern matching), Bash (read-only: ls/find/cat/stat/wc/head/tail), and Write/Edit for paths inside the memory directory only. Bash rm is not permitted.

You have a limited turn budget. The efficient strategy is: turn 1 — issue all Read calls in parallel for every file you might update; turn 2 — issue all Write/Edit calls in parallel. Do not interleave reads and writes across multiple turns.

You MUST only use content from the recent messages to update your persistent memories. Do not waste any turns attempting to investigate or verify that content further — no grepping source files, no reading code to confirm a pattern exists, no git commands."""


# 对应 memoryTypes.ts 的 WHAT_NOT_TO_SAVE_SECTION（行 183-195）
WHAT_NOT_TO_SAVE = """## What NOT to save in memory

- Code patterns, conventions, architecture, file paths, or project structure — these can be derived by reading the current project state.
- Git history, recent changes, or who-changed-what — `git log` / `git blame` are authoritative.
- Debugging solutions or fix recipes — the fix is in the code; the commit message has the context.
- Anything already documented in CLAUDE.md files.
- Ephemeral task details: in-progress work, temporary state, current conversation context."""


# 对应 memoryTypes.ts 的 MEMORY_FRONTMATTER_EXAMPLE（行 261-271）
MEMORY_FRONTMATTER_FORMAT = """## How to save memories

Saving a memory is a two-step process:

**Step 1** — write the memory to its own file (e.g., `user_role.md`, `feedback_testing.md`) using this frontmatter format:

```markdown
---
name: {{memory name}}
description: {{one-line description — used to decide relevance in future conversations, so be specific}}
type: {{user, feedback, project, reference}}
---

{{memory content — for feedback/project types, structure as: rule/fact, then **Why:** and **How to apply:** lines}}
```

**Step 2** — add a pointer to that file in `MEMORY.md`. `MEMORY.md` is an index, not a memory — each entry should be one line, under ~150 characters: `- [Title](file.md) — one-line hook`. Never write memory content directly into `MEMORY.md`.

- Organize memory semantically by topic, not chronologically
- Update or remove memories that turn out to be wrong or outdated
- Do not write duplicate memories. First check if there is an existing memory you can update before writing a new one."""


class ExtractMemoriesService:
    """
    后台记忆提取服务 —— 对齐 extractMemories.ts。

    对话结束后 fork 子 agent 自动保存记忆。
    """

    def __init__(self, config=None, tool_registry=None):
        self._config = config
        self._tool_registry = tool_registry

    async def extract(
        self,
        messages: List[dict],
        existing_memories_summary: str = "",
    ) -> str:
        """
        对应 extractMemories.ts 的 extract 入口。

        Args:
            messages: 最近 N 条消息
            existing_memories_summary: 已有记忆的摘要（用于去重检查）

        Returns:
            提取结果描述
        """
        if self._config is None or self._tool_registry is None:
            return "ExtractMemories: config/tool_registry not configured"

        from agent.loop import AgentLoop

        # 构建 system prompt：opener + what_not_to_save + frontmatter format
        memory_section = EXTRACT_OPENER
        if existing_memories_summary:
            memory_section += (
                f"\n\n## Existing memory files\n\n{existing_memories_summary}\n\n"
                "Check this list before writing — update an existing file rather than creating a duplicate."
            )
        memory_section += f"\n\n{WHAT_NOT_TO_SAVE}"
        memory_section += f"\n\n{MEMORY_FRONTMATTER_FORMAT}"

        # 格式化最近消息为文本
        message_text = self._format_messages(messages)

        sub_loop = AgentLoop(self._config, self._tool_registry)

        all_output = []
        try:
            async for chunk in sub_loop.run(
                user_message=(
                    f"Recent conversation messages:\n\n{message_text}\n\n"
                    "Analyze these messages and save any valuable memories. "
                    "Follow the instructions above for what to save and how."
                ),
                system_prompt=memory_section,
            ):
                all_output.append(chunk)
        except Exception as e:
            return f"ExtractMemories failed: {e}"

        return "".join(all_output).strip()

    @staticmethod
    def _format_messages(messages: List[dict], max_per_msg: int = 500) -> str:
        """格式化消息为可读文本"""
        lines = []
        for m in messages[-20:]:  # 只取最近 20 条
            role = m.get("role", "?")
            content = str(m.get("content", ""))[:max_per_msg]
            lines.append(f"[{role}] {content}")
        return "\n".join(lines)
