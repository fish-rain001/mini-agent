"""
上下文压缩 —— 对应 Claude Code src/services/compact/

  compact.py           — auto-compact: 调 LLM 生成对话摘要（对应 compact.ts + autoCompact.ts）
  micro_compact.py     — micro-compact: 清除旧 tool_result 内容，不调 LLM（对应 microCompact.ts）
  grouping.py          — 消息分组: 按 API round 边界分组（对应 grouping.ts）
  compact_warning.py   — 压缩预警状态: 接近阈值时的警告管理（对应 compactWarningState.ts）

执行顺序: micro-compact → auto-compact
"""
from .compact import CompactManager
from .micro_compact import MicroCompact
from .grouping import group_messages_by_api_round, find_api_round_boundaries
from .compact_warning import (
    CompactWarningState,
    get_compact_warning_state,
    should_warn_before_compact,
)

__all__ = [
    "CompactManager",
    "MicroCompact",
    # grouping
    "group_messages_by_api_round",
    "find_api_round_boundaries",
    # compact_warning
    "CompactWarningState",
    "get_compact_warning_state",
    "should_warn_before_compact",
]
