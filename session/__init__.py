"""
Session 管理 —— 对齐 Claude Code sessionStorage.ts + autoDream/ + DreamTask/。

完整复刻:
  - transcript.py:  JSONL 转录存储 + 层级目录（主 session / subagents / workflows）
  - resume.py:      Session 列表 + 恢复 + TodoWrite 提取 + agent 设置提取
  - dream.py:       autoDream 后台记忆整理（时间门 + session门 + 锁）
  - recovery.py:    崩溃恢复（缺 tool_result 修复）
  - metadata.py:    Session 元数据 index.json 管理
"""
from .transcript import TranscriptStore
from .resume import SessionResume
from .dream import DreamService
from .recovery import repair_transcript, check_resume_consistency
from .metadata import SessionMetadata

__all__ = [
    "TranscriptStore", "SessionResume", "DreamService",
    "repair_transcript", "check_resume_consistency",
    "SessionMetadata",
]
