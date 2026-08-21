"""
Session Redis 后端 —— 短期记忆（对话记录）存 Redis（Upstash 云服务）。

自己设计（cc-haha-main 没有 Redis，它也用 JSONL 文件）。

数据结构：
  session:{sid}:messages        → List，每个元素是一行 JSON 消息
  session:{sid}:meta            → String，存 meta JSON
  session:{sid}:agent:{agent}   → List，子 agent 转录
  sessions                      → Sorted Set，score=mtime，member=session_id

接口对齐 TranscriptStore，便于无缝切换。连不上 Redis 时 connected=False，调用方降级回文件。
"""

import json
import os
from typing import Dict, List, Optional, Tuple
from pathlib import Path

from dotenv import load_dotenv

# 加载 .env
load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def _env(key: str, default: str = "") -> str:
    return os.getenv(key, default)


class RedisStore:
    """短期记忆 Redis 后端"""

    def __init__(self):
        self._client = None
        self._connect()

    def _connect(self) -> None:
        """连接 Redis（Upstash 云服务，SSL）"""
        try:
            import redis
            ssl = _env("REDIS_SSL", "false").lower() == "true"
            self._client = redis.Redis(
                host=_env("REDIS_HOST", "localhost"),
                port=int(_env("REDIS_PORT", "6379")),
                username=_env("REDIS_USERNAME", "") or None,
                password=_env("REDIS_PASSWORD", "") or None,
                ssl=ssl,
                decode_responses=True,
                socket_timeout=10,
                socket_connect_timeout=10,
            )
            self._client.ping()  # 验证连接
        except Exception:
            self._client = None

    @property
    def connected(self) -> bool:
        return self._client is not None

    # ---- 主 session 转录 ----

    def save_transcript(self, sid: str, messages: List[Dict],
                        meta: dict = None, last_saved_count: int = 0,
                        project_dir: str = "") -> bool:
        """
        保存主 session 转录到 Redis List（追加模式）。
        只追加 last_saved_count 之后的新消息。

        project_dir：项目目录（cwd），用于按项目分组检索 session。
        """
        if not self._client:
            return False
        try:
            key = f"session:{sid}:messages"
            new_messages = messages[last_saved_count:]
            if new_messages:
                self._client.rpush(key, *[json.dumps(m, ensure_ascii=False, default=str)
                                          for m in new_messages])
            if meta is not None:
                # 记录项目目录，供 list_sessions 按项目过滤
                meta["project_dir"] = project_dir
                self._client.set(f"session:{sid}:meta",
                                 json.dumps(meta, ensure_ascii=False, default=str))
            # 记录 session 到 sorted set（score=mtime 用整数秒）
            import time
            self._client.zadd("sessions", {sid: int(time.time())})
            return True
        except Exception:
            return False

    def load_transcript(self, sid: str) -> Tuple[List[Dict], dict]:
        """加载转录，返回 (messages, meta)"""
        if not self._client:
            return ([], {})
        try:
            raw_messages = self._client.lrange(f"session:{sid}:messages", 0, -1)
            messages = [json.loads(m) for m in raw_messages]
            raw_meta = self._client.get(f"session:{sid}:meta")
            meta = json.loads(raw_meta) if raw_meta else {}
            return (messages, meta)
        except Exception:
            return ([], {})

    # ---- 子 agent 转录 ----

    def save_agent_transcript(self, sid: str, agent_id: str,
                              messages: List[Dict]) -> bool:
        """保存子 agent 转录"""
        if not self._client:
            return False
        try:
            key = f"session:{sid}:agent:{agent_id}"
            self._client.delete(key)
            if messages:
                self._client.rpush(key, *[json.dumps(m, ensure_ascii=False, default=str)
                                          for m in messages])
            return True
        except Exception:
            return False

    def load_agent_transcript(self, sid: str, agent_id: str) -> List[Dict]:
        """加载子 agent 转录"""
        if not self._client:
            return []
        try:
            raw = self._client.lrange(f"session:{sid}:agent:{agent_id}", 0, -1)
            return [json.loads(m) for m in raw]
        except Exception:
            return []

    # ---- 列表 ----

    def list_sessions(self, project_dir: str = None) -> List[dict]:
        """
        列出 session（按 mtime 倒序）。

        project_dir 不为空时，只列出该项目的 session（对齐 cc-haha-main：
        项目 = 工作目录，session 按 cwd 分组）。
        """
        if not self._client:
            return []
        try:
            # zrevrange 返回按 score 降序的 session id
            session_ids = self._client.zrevrange("sessions", 0, -1)
            sessions = []
            for sid in session_ids:
                raw_meta = self._client.get(f"session:{sid}:meta")
                meta = json.loads(raw_meta) if raw_meta else {}
                # 按项目目录过滤
                if project_dir and meta.get("project_dir", "") != project_dir:
                    continue
                score = self._client.zscore("sessions", sid) or 0
                sessions.append({
                    "id": sid,
                    "mtime": score,
                    "size": 0,
                    "saved_at": meta.get("saved_at", ""),
                    "goal": meta.get("goal", ""),
                    "project_dir": meta.get("project_dir", ""),
                    "message_count": self._client.llen(f"session:{sid}:messages"),
                })
            return sessions
        except Exception:
            return []

    def list_sessions_touched_since(self, since_ms: float) -> List[str]:
        """返回 mtime（秒）* 1000 > since_ms 的 session ID"""
        result = []
        for s in self.list_sessions():
            if s["mtime"] * 1000 > since_ms:
                result.append(s["id"])
        return result


# 全局单例
_redis_store: Optional[RedisStore] = None


def get_redis_store() -> RedisStore:
    """获取 RedisStore 单例"""
    global _redis_store
    if _redis_store is None:
        _redis_store = RedisStore()
    return _redis_store
