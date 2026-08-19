"""
Session 恢复 —— 对齐 Claude Code /resume 命令 + sessionRestore.ts。

功能:
  - 加载完整 JSONL 转录，重建对话上下文
  - 从 transcript 中提取 TodoWrite 状态
  - 从 transcript 中提取 agent 设置（agent type + model override）
  - resume 前自动 repair 崩溃损伤
"""

import json
from typing import Dict, List, Optional, Tuple

from .transcript import TranscriptStore
from .recovery import repair_transcript, check_resume_consistency


def _extract_last_todo_write(messages: List[dict]) -> List[dict]:
    """
    从 transcript 倒着找最后一次 TodoWrite 调用 —— 对齐 extractTodosFromTranscript()。

    返回 todo 列表，未找到则返回空列表。
    """
    for i in range(len(messages) - 1, -1, -1):
        msg = messages[i]
        if msg.get("type") != "assistant":
            continue
        content = msg.get("message", {}).get("content", [])
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use" and block.get("name") == "TodoWrite":
                todos = block.get("input", {}).get("todos", [])
                if isinstance(todos, list):
                    return todos
    return []


def _extract_agent_setting(messages: List[dict]) -> Optional[dict]:
    """
    从 transcript 中提取 agent 设置。

    扫描 system 消息查找 agent type + model 信息。
    Returns: {"agent_type": "...", "model": "..."} 或 None
    """
    agent_type = None
    model = None
    for msg in messages:
        if msg.get("role") == "system" or msg.get("type") == "system":
            content = msg.get("content", msg.get("message", {}).get("content", ""))
            if isinstance(content, str):
                # 从系统提示中提取 agent 设置标记
                if "agent_type:" in content.lower():
                    for line in content.split("\n"):
                        if "agent_type:" in line.lower():
                            agent_type = line.split(":", 1)[1].strip()
                        if "model_id:" in line.lower() or "model:" in line.lower():
                            model = line.split(":", 1)[1].strip()
    if agent_type or model:
        return {"agent_type": agent_type, "model": model}
    return None


class SessionResume:
    """Session 恢复管理器 —— 对齐 /resume 命令 + sessionRestore.ts"""

    def __init__(self, transcript_store: TranscriptStore):
        self.store = transcript_store

    def list_sessions(self) -> List[dict]:
        """列出可恢复的 session"""
        return self.store.list_sessions()

    def resume(
        self,
        session_id: str,
        repair: bool = True,
    ) -> dict:
        """
        恢复一个 session。

        Args:
            session_id: 要恢复的 session ID
            repair: 是否在恢复前自动修复崩溃损伤

        Returns:
            {"messages": [...], "meta": {...}, "todos": [...], "agent_setting": {...}}
            或 {"error": "..."}
        """
        messages, meta = self.store.load_transcript(session_id)

        if meta.get("_error"):
            return {"error": meta["_error"], "messages": [], "meta": {}}

        if not messages:
            return {
                "error": f"Session {session_id} not found or empty",
                "messages": [],
                "meta": {},
            }

        # 崩溃修复
        if repair:
            messages = repair_transcript(messages)

        # 一致性检查（检测残留的结构问题）
        consistency_issues = check_resume_consistency(messages)
        if consistency_issues:
            import sys
            print(f"[Session consistency: {len(consistency_issues)} issue(s) detected]", file=sys.stderr)

        # 提取 TodoWrite 状态
        todos = _extract_last_todo_write(messages)

        # 提取 agent 设置
        agent_setting = _extract_agent_setting(messages)

        return {
            "messages": messages,
            "meta": meta,
            "session_id": session_id,
            "todos": todos,
            "agent_setting": agent_setting,
        }

    def get_latest(self, repair: bool = True) -> Optional[dict]:
        """获取最近的 session"""
        sessions = self.store.list_sessions()
        if not sessions:
            return None
        sid = sessions[0]["id"]
        return self.resume(sid, repair=repair)

    def build_summary(self, session_id: str) -> str:
        """从转录构建摘要，注入 system prompt"""
        result = self.resume(session_id)
        if result.get("error"):
            return ""

        messages = result["messages"]
        meta = result["meta"]

        # 提取关键信息
        user_msgs = []
        last_assistant = ""
        for m in messages:
            if m.get("role") == "user" and isinstance(m.get("content"), str):
                user_msgs.append(m["content"][:200])
            if m.get("role") == "assistant":
                last_assistant = str(m.get("content", ""))[:500]

        lines = ["## Previous Session"]
        lines.append(f"Session: {session_id}")
        if meta.get("goal"):
            lines.append(f"Goal: {meta.get('goal')}")

        # 显示 TodoWrite 进度
        result_data = self.resume(session_id, repair=False)
        todos = result_data.get("todos", [])
        if todos:
            lines.append("")
            lines.append("### Task progress (from last TodoWrite)")
            for t in todos[-10:]:  # 最近 10 个
                if isinstance(t, dict):
                    status = t.get("status", "?")
                    content = t.get("content", "")[:100]
                    lines.append(f"- [{status}] {content}")

        lines.append("")
        lines.append("### What was done")
        for um in user_msgs[-5:]:
            lines.append(f"- {um}")
        if last_assistant:
            lines.append(f"\nLast response: {last_assistant}...")

        return "\n".join(lines)

    # ---- 便捷查询 ----

    def get_todos(self, session_id: str) -> List[dict]:
        """只提取 TodoWrite 状态"""
        messages, _ = self.store.load_transcript(session_id)
        return _extract_last_todo_write(messages)

    def get_agent_setting(self, session_id: str) -> Optional[dict]:
        """只提取 agent 设置"""
        messages, _ = self.store.load_transcript(session_id)
        return _extract_agent_setting(messages)
