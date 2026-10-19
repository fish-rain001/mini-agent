"""
Memory 召回 —— 对应 Claude Code findRelevantMemories.ts。

源文件: src/memdir/findRelevantMemories.ts

核心流程（对齐源码）:
  1. scanMemoryFiles() → 扫描 memory/ 目录获取 MemoryHeader 列表
  2. selectRelevantMemories() → 调用 Sonnet 选择最相关的 memory
     - 使用固定的 SELECT_MEMORIES_SYSTEM_PROMPT（源码第 18-24 行）
     - 通过 sideQuery() 调用模型，返回 {selected_memories: [...]}
  3. 返回最相关的 memory file paths（最多 5 个）

与源码的差异:
  - 源码使用 sideQuery() 调用 Sonnet，这里用同步 API 调用
  - 源码有 memoryShapeTelemetry，这里跳过
  - 源码支持 alreadySurfaced 过滤，这里简化
"""

from typing import List, Optional

from .store import MemoryStore
from .types import Memory

# 对应 findRelevantMemories.ts:18-24 SELECT_MEMORIES_SYSTEM_PROMPT
SELECT_MEMORIES_SYSTEM_PROMPT = """You are selecting memories that will be useful to Claude Code as it processes a user's query. You will be given the user's query and a list of available memory files with their filenames and descriptions.

Return a list of filenames for the memories that will clearly be useful to Claude Code as it processes the user's query (up to 5). Only include memories that you are certain will be helpful based on their name and description.
- If you are unsure if a memory will be useful in processing the user's query, then do not include it in your list. Be selective and discerning.
- If there are no memories in the list that would clearly be useful, feel free to return an empty list.
- If a list of recently-used tools is provided, do not select memories that are usage reference or API documentation for those tools (Claude Code is already exercising them). DO still select memories containing warnings, gotchas, or known issues about those tools — active use is exactly when those matter.
"""


class MemoryRecall:
    """
    Memory 召回管理器。

    对应 findRelevantMemories() + selectRelevantMemories()。
    """

    def __init__(self, memory_store: MemoryStore):
        self.store = memory_store
        self._already_surfaced: set[str] = set()  # 对应 cc-haha alreadySurfaced

    def clear_surfaced(self) -> None:
        """每个对话开始时清空已展示记忆记录"""
        self._already_surfaced.clear()

    # ---- 对应 findRelevantMemories() ----

    async def find_relevant(
        self,
        query: str,
        model_id: str = "claude-sonnet-4-6",
        api_key: str = "",
        base_url: str = "",
        top_k: int = 5,
    ) -> List[Memory]:
        """
        对应 findRelevantMemories()。

        1. 优先向量检索（Milvus 混合检索）
        2. 向量检索失败（Milvus 未连接）→ 降级回 LLM 直选
        3. 过滤 self._already_surfaced（已展示过的记忆本轮不再选择）
        4. 将选中的标记为已展示
        5. 返回 memory 对象列表
        """
        # ---- 路径 1：向量检索（Milvus） ----
        vector_results = self.store.search_vector(query, top_k=top_k)
        if vector_results:
            # 过滤 already_surfaced（用 name，因为 Milvus 结果没有 file_path）
            fresh = [m for m in vector_results if m.name not in self._already_surfaced]
            if fresh:
                for m in fresh:
                    self._already_surfaced.add(m.name)
                selected = fresh[:top_k]
                self._mark_used(selected)
                return selected

        # ---- 路径 2：降级回 LLM 直选（Milvus 未连接） ----
        memories = self.store.load_all()
        if not memories:
            return []

        if self._already_surfaced:
            memories = [m for m in memories if m.name not in self._already_surfaced]
            if not memories:
                return []

        selected_names = await self._select_relevant_names(
            query, memories, model_id, api_key, base_url
        )

        result = [m for m in memories if m.name in set(selected_names)][:top_k]

        for m in result:
            self._already_surfaced.add(m.name)

        self._mark_used(result)
        return result

    def _mark_used(self, memories: List[Memory]) -> None:
        """给命中的记忆打使用点 —— dream 靠它识别"很久没人用"的记忆"""
        try:
            from .usage import mark_used
            mark_used(self.store.memory_dir, [m.name for m in memories])
        except Exception:
            pass  # 统计失败不影响召回

    # ---- 对应 selectRelevantMemories() ----

    async def _select_relevant_names(
        self,
        query: str,
        memories: List[Memory],
        model_id: str,
        api_key: str,
        base_url: str,
    ) -> List[str]:
        """
        对应 selectRelevantMemories()（findRelevantMemories.ts:77-141）。

        调用 LLM，传入 query + memory manifest，
        让模型选出最相关的 memory 文件名。
        """
        valid_names = set(m.name for m in memories)

        # 对应 formatMemoryManifest() → memoryScan.ts
        manifest = "\n".join(
            f"- {m.name}: {m.description}" for m in memories
        )

        import json

        try:
            import anthropic
            client = anthropic.AsyncAnthropic(
                api_key=api_key,
                base_url=base_url if base_url else None,
            )

            response = await client.messages.create(
                model=model_id,
                max_tokens=256,
                system=SELECT_MEMORIES_SYSTEM_PROMPT,
                messages=[{
                    "role": "user",
                    "content": f"Query: {query}\n\nAvailable memories:\n{manifest}\n\nRespond with ONLY a JSON object: {{\"selected_memories\": [\"name1\"]}}",
                }],
            )

            # 解析响应 — 兼容 DeepSeek thinking blocks + Anthropic text blocks
            text_content = ""
            for block in response.content:
                if block.type == "text":
                    text_content += block.text
                elif block.type == "thinking":
                    # DeepSeek v4-pro: thinking block contains the actual response
                    text_content += getattr(block, "thinking", "")

            if text_content:
                text = text_content
                # 尝试从 markdown 代码块中提取 JSON
                if "```" in text:
                    lines = text.split("\n")
                    json_lines = []
                    in_json = False
                    for line in lines:
                        if line.startswith("```") and not in_json:
                            in_json = True
                            continue
                        elif line.startswith("```") and in_json:
                            break
                        if in_json:
                            json_lines.append(line)
                    text = "\n".join(json_lines).strip()

                # 尝试提取 JSON 对象
                if "{" in text:
                    text = text[text.index("{"):text.rindex("}") + 1]

                try:
                    parsed = json.loads(text)
                    selected = parsed.get("selected_memories", [])
                    if isinstance(selected, list):
                        return [n for n in selected if n in valid_names]
                except json.JSONDecodeError:
                    pass

            # JSON 解析失败 — fallback: 从响应文本中提取已知 memory name
            if text_content:
                found = [name for name in valid_names if name in text_content]
                if found:
                    return found[:5]

            return []

        except Exception:
            # 对应源码中的 catch：出错时返回空列表，不阻塞主流程
            return []

    # ---- 对应 loadMemoryPrompt() / memdir.ts ----

    def get_memory_section(self) -> str:
        """
        构建注入 system prompt 的记忆使用说明段落。

        对应 memdir.ts 的 loadMemoryPrompt() 和 memoryTypes.ts 中的
        MEMORY_FRONTMATTER_EXAMPLE / WHAT_NOT_TO_SAVE_SECTION /
        WHEN_TO_ACCESS_SECTION / TRUSTING_RECALL_SECTION。
        """
        index = self.store.get_index_content()
        if not index:
            return ""

        return f"""## Persistent Memory

You have a persistent file-based memory system. Each memory is one file
with frontmatter. Below is the memory index — each entry links to a file.

### Memory Index
{index}

### Memory frontmatter format
```markdown
---
name: {{memory name}}
description: {{one-line description — used to decide relevance in future conversations, so be specific}}
type: {{user, feedback, project, reference}}
---

{{memory content — for feedback/project types, structure as: rule/fact, then **Why:** and **How to apply:** lines}}
```

### When to access memories
- When memories seem relevant, or the user references prior-conversation work.
- You MUST access memory when the user explicitly asks you to check, recall, or remember.
- If the user says to *ignore* or *not use* memory: proceed as if the index were empty. Do not apply remembered facts, cite, compare against, or mention memory content.
- Memory records can become stale over time. Use memory as context for what was true at a given point in time. Before answering the user or building assumptions based solely on information in memory records, verify that the memory is still correct and up-to-date by reading the current state of the files or resources. If a recalled memory conflicts with current information, trust what you observe now — and update or remove the stale memory rather than acting on it.

### Before recommending from memory
A memory that names a specific function, file, or flag is a claim that it existed *when the memory was written*. It may have been renamed, removed, or never merged. Before recommending it:
- If the memory names a file path: check the file exists.
- If the memory names a function or flag: grep for it.
- If the user is about to act on your recommendation, verify first.
'The memory says X exists' is not the same as 'X exists now.'

### What NOT to save in memory
- Code patterns, conventions, architecture, file paths, or project structure — these can be derived by reading the current project state.
- Git history, recent changes, or who-changed-what — `git log` / `git blame` are authoritative.
- Debugging solutions or fix recipes — the fix is in the code; the commit message has the context.
- Anything already documented in CLAUDE.md files.
- Ephemeral task details: in-progress work, temporary state, current conversation context.
"""

    # ---- 对应 formatRecallResult —— 格式化记忆为 system prompt 段落，附带时效标记 ----
    def format_recall_result(self, memories: List[Memory], now_ts: float = None) -> str:
        """格式化召回的 memory 为 system prompt 段落，附带时效标记"""
        if not memories:
            return ""
        import os
        from .memory_age import memory_age

        lines = ["## Relevant Memories"]
        for m in memories:
            if os.path.exists(m.file_path):
                age_text = memory_age(os.path.getmtime(m.file_path) * 1000)
            else:
                age_text = ""
            lines.append(f"\n### {m.name}")
            lines.append(f"*{m.description}*")
            if age_text:
                lines.append(f"*Saved {age_text}*")
            lines.append("")
            lines.append(m.content[:500])
            if len(m.content) > 500:
                lines.append("...")
        return "\n".join(lines)

