"""
Session 转录存储 —— 对齐 sessionStorage.ts。

层级目录结构（对齐源码 line 202-258）:
  <projectDir>/
    <sessionId>.jsonl                 # 主 session 转录
    <sessionId>/
      subagents/
        agent-<agentId>.jsonl         # 子 agent 转录
        workflows/
          <runId>/
            agent-<agentId>.jsonl     # Workflow 子 agent 转录

50MB 硬上限（对齐源码 MAX_TRANSCRIPT_READ_BYTES）。
"""

import json
import os
import re
import uuid
from datetime import datetime
from typing import Dict, List, Optional, Tuple


# 对齐源码 line 229: MAX_TRANSCRIPT_READ_BYTES = 50 * 1024 * 1024
MAX_TRANSCRIPT_READ_BYTES = 50 * 1024 * 1024

# Redis 后端开关（benchmark/测试时设 REDIS_ENABLED=false 禁用，避免网络延迟 + 污染真实数据）
_REDIS_ENABLED = os.getenv("REDIS_ENABLED", "true").lower() != "false"


class TranscriptStore:
    """Session 转录存储 —— 对齐 sessionStorage.ts"""

    def __init__(self, project_dir: str):
        self.project_dir = project_dir  # 公开属性，供 DreamService 使用
        self._session_id: Optional[str] = None
        self._last_saved_count: int = 0  # 已经追加保存的消息条数
        self._redis = None  # 懒加载 Redis 后端

    def _get_redis(self):
        """懒加载 Redis 后端。连不上返回 None（降级回文件）"""
        if not _REDIS_ENABLED:
            return None
        if self._redis is None:
            try:
                from .redis_store import get_redis_store
                store = get_redis_store()
                self._redis = store if store.connected else None
            except Exception:
                self._redis = None
        return self._redis

    @property
    def session_id(self) -> str:
        if not self._session_id:
            self._session_id = uuid.uuid4().hex[:12]
        return self._session_id

    def new_session(self) -> str:
        self._session_id = uuid.uuid4().hex[:12]
        return self._session_id

    # ---- 主 session 转录 ----

    def _transcript_path(self, session_id: str = None) -> str:
        sid = session_id or self.session_id
        return os.path.join(self.project_dir, f"{sid}.jsonl")

    def save_transcript(self, messages: List[Dict], meta: dict = None, session_id: str = None):
        """
        保存主 session 转录 —— 双写：文件（JSONL 追加）+ Redis。

        对应 cc-haha fsAppendFile：每条新消息追加一行，已保存的不重复写。
        压缩前的原始消息不会被覆盖——save 只追加新增的消息，不重写旧内容。
        """
        sid = session_id or self.session_id
        path = self._transcript_path(sid)
        os.makedirs(os.path.dirname(path), exist_ok=True)

        # 只追加新增的消息（cc-haha 模式：每条消息到达时立刻追加）
        new_messages = messages[self._last_saved_count:]
        if not new_messages:
            return

        with open(path, "a", encoding="utf-8") as f:
            for msg in new_messages:
                f.write(json.dumps(msg, ensure_ascii=False, default=str) + "\n")

        self._last_saved_count = len(messages)

        # 同时写 Redis（连不上静默降级，文件兜底）
        redis = self._get_redis()
        if redis:
            redis.save_transcript(sid, messages, meta,
                                  self._last_saved_count - len(new_messages),
                                  project_dir=self.project_dir)

    def load_transcript(self, session_id: str) -> Tuple[List[Dict], dict]:
        """加载转录，返回 (messages, meta)。优先 Redis，降级文件。50MB 硬上限"""
        # 优先 Redis
        redis = self._get_redis()
        if redis:
            messages, meta = redis.load_transcript(session_id)
            if messages or meta:
                return (messages, meta)

        # 降级文件
        path = self._transcript_path(session_id)
        if not os.path.isfile(path):
            return ([], {})

        size = os.path.getsize(path)
        if size > MAX_TRANSCRIPT_READ_BYTES:
            return ([], {"_error": f"Transcript too large ({size} bytes > {MAX_TRANSCRIPT_READ_BYTES})"})

        messages = []
        meta = {}
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                msg = json.loads(line)
                if msg.pop("__meta__", False):
                    meta = msg
                else:
                    messages.append(msg)
        return (messages, meta)

    # ---- 子 agent 转录 ----

    def _agent_transcript_dir(self, session_id: str = None) -> str:
        sid = session_id or self.session_id
        return os.path.join(self.project_dir, sid, "subagents")

    def save_agent_transcript(self, agent_id: str, messages: List[Dict], session_id: str = None):
        """保存子 agent 转录（双写：文件 + Redis）"""
        sid = session_id or self.session_id
        d = self._agent_transcript_dir(sid)
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, f"agent-{agent_id}.jsonl")
        with open(path, "w", encoding="utf-8") as f:
            for msg in messages:
                f.write(json.dumps(msg, ensure_ascii=False, default=str) + "\n")

        # 同时写 Redis
        redis = self._get_redis()
        if redis:
            redis.save_agent_transcript(sid, agent_id, messages)

    def load_agent_transcript(self, agent_id: str, session_id: str = None) -> List[Dict]:
        """加载子 agent 转录（优先 Redis，降级文件）"""
        sid = session_id or self.session_id

        # 优先 Redis
        redis = self._get_redis()
        if redis:
            messages = redis.load_agent_transcript(sid, agent_id)
            if messages:
                return messages

        # 降级文件
        path = os.path.join(self._agent_transcript_dir(sid), f"agent-{agent_id}.jsonl")
        if not os.path.isfile(path):
            return []
        messages = []
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    messages.append(json.loads(line))
        return messages

    # ---- 列表 ----

    def list_sessions(self) -> List[dict]:
        """列出当前项目（working_dir）的 session（优先 Redis，降级文件）"""
        # 优先 Redis（按 project_dir 过滤，对齐 cc-haha-main：项目 = 工作目录）
        redis = self._get_redis()
        if redis:
            redis_sessions = redis.list_sessions(project_dir=self.project_dir)
            if redis_sessions:
                return redis_sessions

        # 降级文件
        sessions = []
        if not os.path.isdir(self.project_dir):
            return sessions

        for fname in os.listdir(self.project_dir):
            if not fname.endswith(".jsonl") or "/" in fname or "#" in fname:
                continue
            sid = fname.replace(".jsonl", "")
            if not re.match(r'^[a-f0-9]{12,}$', sid):
                continue
            path = os.path.join(self.project_dir, fname)
            mtime = os.path.getmtime(path)
            size = os.path.getsize(path)
            # 读 meta
            _, meta = self.load_transcript(sid)
            sessions.append({
                "id": sid,
                "mtime": mtime,
                "size": size,
                "saved_at": meta.get("saved_at", ""),
                "goal": meta.get("goal", ""),
                "message_count": meta.get("message_count", 0),
            })

        sessions.sort(key=lambda s: s["mtime"], reverse=True)
        return sessions

    def list_sessions_touched_since(self, since_ms: float) -> List[str]:
        """对应 listSessionsTouchedSince()：返回 mtime > sinceMs 的 session ID"""
        result = []
        for s in self.list_sessions():
            if s["mtime"] * 1000 > since_ms:
                result.append(s["id"])
        return result

    def list_subagent_sessions(self, session_id: str = None) -> List[str]:
        """列出某个主 session 的子 agent 转录"""
        d = self._agent_transcript_dir(session_id)
        if not os.path.isdir(d):
            return []
        return [f.replace("agent-", "").replace(".jsonl", "")
                for f in os.listdir(d) if f.startswith("agent-") and f.endswith(".jsonl")]
