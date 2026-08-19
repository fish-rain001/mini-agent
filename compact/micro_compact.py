"""
Micro-compact —— 客户端侧工具结果截断。

对应 Claude Code microCompact.ts。
在 auto-compact（调 LLM 生成摘要）之前运行，因为 micro-compact
不需要消耗 LLM output token，更轻量。

核心逻辑（借鉴 maybeTimeBasedMicrocompact）:
1. 找出所有"可压缩工具"（Read, Bash, Grep, Glob 等）的 tool_result block
2. 保留最近 N 个（默认 5 个）的结果完整
3. 将其余旧结果替换为占位符 "[Old tool result content cleared]"
4. 保留消息结构（tool_use ↔ tool_result 配对仍在），只清内容

这样可以节省大量 token 而不丢失对话骨架。
"""

from typing import List, Optional, Set

from anthropic.types import MessageParam

# 可压缩的工具 —— 这些工具的输出往往很长，但后续推理不需要原文
COMPACTABLE_TOOLS: Set[str] = {
    "Read",       # 读文件 —— 旧文件内容可丢弃
    "Bash",       # Shell —— 旧输出可丢弃
    "Grep",       # 搜索 —— 旧搜索结果可丢弃
    "Glob",       # 文件匹配 —— 旧匹配结果可丢弃
    "Write",      # 写入 —— 旧写入结果可丢弃
    "Edit",       # 编辑 —— 旧编辑结果可丢弃
}

CLEARED_MESSAGE = "[Old tool result content cleared]"


class MicroCompact:
    """
    Micro-compact 管理器。

    与 auto-compact 的关系：
      micro-compact 先运行（轻量，不调 LLM）
      → 如果还是超阈值，auto-compact 再接手（调 LLM 生成摘要）
    """

    def __init__(self, keep_recent: int = 5):
        """
        Args:
            keep_recent: 保留最近 N 个可压缩工具的结果完整
        """
        self.keep_recent = keep_recent
        self._total_cleared = 0

    def compact(self, messages: List[MessageParam]) -> List[MessageParam]:
        """
        对消息列表执行 micro-compact。
        不修改原始列表，返回新的列表。

        Returns:
            压缩后的消息列表
        """
        # Step 1: 收集所有可压缩的 tool_use ID（按顺序）
        compactable_ids = self._collect_compactable_ids(messages)

        if len(compactable_ids) <= self.keep_recent:
            return messages  # 不够多，无需压缩

        # Step 2: 确定哪些 ID 要保留，哪些要清除
        keep_ids = set(compactable_ids[-self.keep_recent:])
        clear_ids = set(compactable_ids[:-self.keep_recent])

        # Step 3: 替换旧 tool_result 的内容
        cleared_count = 0
        result_messages = []

        for msg in messages:
            msg = dict(msg)  # 浅拷贝
            content = msg.get("content")

            if not isinstance(content, list):
                result_messages.append(msg)
                continue

            new_content = []
            touched = False

            for block in content:
                if not isinstance(block, dict):
                    new_content.append(block)
                    continue

                if block.get("type") == "tool_result":
                    tool_use_id = block.get("tool_use_id", "")
                    if tool_use_id in clear_ids:
                        # 检查内容是否已经被清除过
                        current_content = block.get("content", "")
                        if current_content != CLEARED_MESSAGE:
                            cleared_count += 1
                            touched = True
                            new_block = dict(block)
                            new_block["content"] = CLEARED_MESSAGE
                            # 如果不是错误结果，保持 is_error = false
                            if "is_error" not in new_block:
                                new_block["is_error"] = False
                            new_content.append(new_block)
                            continue

                new_content.append(block)

            if touched:
                msg["content"] = new_content
            result_messages.append(msg)

        self._total_cleared += cleared_count

        if cleared_count > 0:
            print(
                f"[MicroCompact: cleared {cleared_count} old tool results, "
                f"kept {self.keep_recent} recent]"
            )

        return result_messages

    def _collect_compactable_ids(self, messages: List[MessageParam]) -> List[str]:
        """收集所有可压缩工具的 tool_use ID（按时间顺序）"""
        ids = []
        for msg in messages:
            content = msg.get("content")
            if not isinstance(content, list):
                continue
            for block in content:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "tool_use":
                    if block.get("name") in COMPACTABLE_TOOLS:
                        tool_id = block.get("id")
                        if tool_id:
                            ids.append(tool_id)
        return ids

    @property
    def total_cleared(self) -> int:
        return self._total_cleared
