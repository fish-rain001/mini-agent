"""
自动记忆提取 —— 对应 cc-haha src/services/extractMemories/extractMemories.ts

对话结束后，启动子 Agent 分析对话记录，提取值得记住的信息写入 memory/ 目录。
"""

import os
from typing import Optional

from .store import MemoryStore
from .types import Memory


EXTRACTION_SYSTEM_PROMPT = """# Memory Extraction

You are performing memory extraction — analyzing a conversation to identify information worth remembering across sessions.

## Memory directory
The `memory/` directory in the current working directory. Each memory is one .md file with YAML frontmatter.

## Memory types
- **user**: Information about the user's role, preferences, knowledge level
- **feedback**: User corrections or confirmations about your approach (include **Why:** and **How to apply:**)
- **project**: Facts about ongoing work, decisions, deadlines that aren't derivable from code
- **reference**: Pointers to external resources (URLs, dashboards, ticket trackers)

## What NOT to save
- Code patterns, architecture, file paths (derivable from current project state)
- Git history (git log is authoritative)
- Debugging recipes (the fix is in the code)
- Ephemeral task details (in-progress work, temporary state)

## Instructions
1. Read the conversation below
2. Identify 1-3 pieces of information worth persisting across sessions
3. For each, write a new .md file in the `memory/` directory with frontmatter:
   ```markdown
   ---
   name: <kebab-case-slug>
   description: <one-line summary>
   type: <user|feedback|project|reference>
   ---
   <fact/rule, with **Why:** and **How to apply:** if applicable>
   ```
4. If nothing new is worth saving, say "No new memories to extract."
"""


class MemoryExtractor:
    """自动记忆提取服务 —— 对应 cc-haha initExtractMemories()"""

    def __init__(self, memory_store: MemoryStore):
        self.store = memory_store
        self._extracted_count: int = 0

    async def extract(
        self,
        tool_registry,
        config,
        conversation_text: str,
    ) -> Optional[str]:
        """
        启动子 Agent 分析对话，提取记忆。

        对应 cc-haha extractMemories 的 fork 模式。
        """
        if not conversation_text.strip():
            return None

        from agent.loop import AgentLoop

        # 构建对话内容
        user_msg = (
            f"## Conversation to analyze\n\n{conversation_text[:20000]}\n\n"
            "## Memory directory\n\n"
            "Write new memory files to the memory/ directory. "
            "Only save information that is NOT derivable from code, git history, or CLAUDE.md files."
        )

        sub_loop = AgentLoop(config, tool_registry)

        all_output = []
        try:
            async for chunk in sub_loop.run(
                user_message=user_msg,
                system_prompt=EXTRACTION_SYSTEM_PROMPT,
            ):
                all_output.append(chunk)
        except Exception:
            return None

        result = "".join(all_output).strip()
        if result and result != "No new memories to extract.":
            self._extracted_count += 1

        # 提取完成后，把 memory/ 目录同步到 Milvus（子 Agent 用 Write 直接写文件，不走 save()）
        try:
            self.store.sync_to_milvus()
        except Exception:
            pass  # Milvus 不可用，文件存储兜底

        return result

    @property
    def extracted_count(self) -> int:
        return self._extracted_count
