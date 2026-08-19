"""
Memory 持久化存储 —— 对应 Claude Code memory/ 目录的文件系统管理。

文件结构:
  memory/
    ├── MEMORY.md          ← 索引文件（每行一个文件的链接）
    ├── user-role.md       ← 单条记忆
    ├── feedback-no-mocks.md
    └── ...

每条记忆 = 一个 .md 文件（YAML frontmatter + markdown body）

对应关系:
  - memory/types.ts  →  MEMORY_TYPES
  - memdir/memdir.ts →  MemoryStore (ENTRYPOINT_NAME="MEMORY.md")
"""

import os
from pathlib import Path
from typing import List, Optional

from .types import Memory, MemoryType, MEMORY_TYPES


class MemoryStore:
    """
    文件系统 Memory 存储。

    对应 Claude Code 的 memdir.ts + MEMORY.md 索引模式。
    """

    MEMORY_INDEX_FILE = "MEMORY.md"

    def __init__(self, memory_dir: str):
        self.memory_dir = Path(memory_dir)
        self._ensure_dir()

    def _ensure_dir(self):
        self.memory_dir.mkdir(parents=True, exist_ok=True)

    # ---- 读取 ----

    def load_all(self) -> List[Memory]:
        """加载所有记忆文件"""
        memories = []
        if not self.memory_dir.is_dir():
            return memories

        for entry in sorted(self.memory_dir.iterdir()):
            if entry.name == self.MEMORY_INDEX_FILE:
                continue
            if not entry.suffix == ".md":
                continue
            try:
                raw = entry.read_text(encoding="utf-8")
                mem = Memory.from_markdown(raw, str(entry))
                if mem.name:
                    memories.append(mem)
            except Exception:
                continue

        return memories

    def get(self, name: str) -> Optional[Memory]:
        """按 name (slug) 获取"""
        file_path = self.memory_dir / f"{name}.md"
        if not file_path.exists():
            return None
        raw = file_path.read_text(encoding="utf-8")
        return Memory.from_markdown(raw, str(file_path))

    def get_index_content(self) -> str:
        """读取 MEMORY.md 索引文件"""
        idx = self.memory_dir / self.MEMORY_INDEX_FILE
        if idx.exists():
            return idx.read_text(encoding="utf-8")
        return ""

    # ---- 写入 ----

    def save(self, memory: Memory) -> str:
        """保存（创建或更新）一条记忆"""
        self._ensure_dir()
        file_path = self.memory_dir / f"{memory.name}.md"
        file_path.write_text(memory.to_markdown(), encoding="utf-8")
        self._update_index(memory)
        return str(file_path)

    def delete(self, name: str) -> bool:
        """删除一条记忆"""
        file_path = self.memory_dir / f"{name}.md"
        if file_path.exists():
            file_path.unlink()
            self._rebuild_index()
            return True
        return False

    # ---- 索引管理 ----

    def _update_index(self, memory: Memory):
        """在 MEMORY.md 中添加/更新条目"""
        idx_path = self.memory_dir / self.MEMORY_INDEX_FILE
        existing = self.get_index_content()

        # 查找已存在的行
        target = f"- [{memory.name}]"
        new_line = f"- [{memory.name}]({memory.name}.md) — {memory.description}"

        lines = existing.split("\n") if existing else []
        updated = False
        new_lines = []
        for line in lines:
            if line.strip().startswith(target):
                new_lines.append(new_line)
                updated = True
            else:
                new_lines.append(line)

        if not updated:
            new_lines.append(new_line)

        idx_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")

    def _rebuild_index(self):
        """从文件系统重建 MEMORY.md"""
        memories = self.load_all()
        idx_path = self.memory_dir / self.MEMORY_INDEX_FILE
        lines = []
        for m in memories:
            lines.append(f"- [{m.name}]({m.name}.md) — {m.description}")
        idx_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # ---- 查询 ----

    def get_by_type(self, memory_type: MemoryType) -> List[Memory]:
        """按类型过滤"""
        return [m for m in self.load_all() if m.memory_type == memory_type]

    def __len__(self) -> int:
        return len(self.load_all())
