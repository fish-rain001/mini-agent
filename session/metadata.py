"""
Session 元数据管理 —— 通过 index.json 管理所有 session 的元信息。

对齐 Claude Code session 元数据系统（sessionStorage.ts 中的 metadata 部分）。

结构:
  <project_dir>/sessions/
    index.json           # 所有 session 的元数据索引
    <session_id>.jsonl   # 转录文件（由 TranscriptStore 管理）

index.json 格式:
  {
    "sessions": {
      "a1b2c3d4": {
        "work_dir": "/home/me/project-x",
        "title": "修登录页 bug",
        "tags": ["bug-fix", "frontend"],
        "created_at": "2026-07-01T10:00:00",
        "last_active_at": "2026-07-01T14:30:00",
        "message_count": 42,
        "parent_session_id": null,
        "branch_point": null
      }
    }
  }
"""

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional


class SessionMetadata:
    """
    Session 元数据管理器。

    管理项目目录下的 sessions/index.json。
    线程安全: 单进程使用，无并发问题。
    """

    def __init__(self, project_dir: str):
        self.project_dir = project_dir
        self._index_dir = os.path.join(project_dir, "sessions")
        self._index_path = os.path.join(self._index_dir, "index.json")
        self._cache: Optional[dict] = None
        self._cache_mtime: float = 0

    # ---- 内部 ----

    def _ensure_dir(self):
        os.makedirs(self._index_dir, exist_ok=True)

    def _read_index(self) -> dict:
        """读取 index.json，使用 mtime 做简单缓存"""
        if not os.path.isfile(self._index_path):
            return {"sessions": {}}

        mtime = os.path.getmtime(self._index_path)
        if self._cache is not None and mtime == self._cache_mtime:
            return self._cache

        try:
            with open(self._index_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict) or "sessions" not in data:
                data = {"sessions": {}}
            self._cache = data
            self._cache_mtime = mtime
            return data
        except (json.JSONDecodeError, IOError):
            return {"sessions": {}}

    def _write_index(self, data: dict):
        """写回 index.json"""
        self._ensure_dir()
        tmp_path = self._index_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, self._index_path)
        self._cache = data
        self._cache_mtime = os.path.getmtime(self._index_path)

    # ---- CRUD ----

    def upsert(
        self,
        session_id: str,
        *,
        work_dir: Optional[str] = None,
        title: Optional[str] = None,
        tags: Optional[List[str]] = None,
        message_count: Optional[int] = None,
        parent_session_id: Optional[str] = None,
        branch_point: Optional[int] = None,
    ):
        """
        创建或更新 session 元数据。

        只更新传入的字段，其余保持不变。
        """
        data = self._read_index()
        sessions = data["sessions"]

        if session_id not in sessions:
            sessions[session_id] = {
                "created_at": datetime.now(timezone.utc).isoformat(),
            }

        entry = sessions[session_id]
        entry["last_active_at"] = datetime.now(timezone.utc).isoformat()

        if work_dir is not None:
            entry["work_dir"] = work_dir
        if title is not None:
            entry["title"] = title
        if tags is not None:
            entry["tags"] = tags
        if message_count is not None:
            entry["message_count"] = message_count
        if parent_session_id is not None:
            entry["parent_session_id"] = parent_session_id
        if branch_point is not None:
            entry["branch_point"] = branch_point

        self._write_index(data)

    def get(self, session_id: str) -> Optional[dict]:
        """获取单个 session 的元数据"""
        data = self._read_index()
        return data["sessions"].get(session_id)

    def delete(self, session_id: str) -> bool:
        """删除 session 元数据"""
        data = self._read_index()
        if session_id not in data["sessions"]:
            return False
        del data["sessions"][session_id]
        self._write_index(data)
        return True

    def list_sessions(
        self,
        tag: Optional[str] = None,
        work_dir: Optional[str] = None,
        limit: int = 50,
    ) -> List[dict]:
        """
        列出 session，支持按 tag 和 work_dir 过滤。

        按 last_active_at 降序排列。
        """
        data = self._read_index()
        sessions = data["sessions"]

        result = []
        for sid, entry in sessions.items():
            if tag is not None:
                entry_tags = entry.get("tags", [])
                if tag not in entry_tags:
                    continue
            if work_dir is not None:
                if entry.get("work_dir") != work_dir:
                    continue
            result.append({"session_id": sid, **entry})

        result.sort(
            key=lambda s: s.get("last_active_at", ""),
            reverse=True,
        )
        return result[:limit]

    def set_title(self, session_id: str, title: str):
        """快捷方法：设置标题"""
        self.upsert(session_id, title=title)

    def add_tag(self, session_id: str, tag: str):
        """添加快捷标签"""
        data = self._read_index()
        sessions = data["sessions"]
        if session_id not in sessions:
            return
        tags = sessions[session_id].get("tags", [])
        if tag not in tags:
            tags.append(tag)
            sessions[session_id]["tags"] = tags
            self._write_index(data)

    def touch(self, session_id: str):
        """更新最后活跃时间"""
        data = self._read_index()
        if session_id not in data["sessions"]:
            return
        data["sessions"][session_id]["last_active_at"] = (
            datetime.now(timezone.utc).isoformat()
        )
        self._write_index(data)
