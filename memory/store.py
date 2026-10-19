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

# Milvus 向量存储开关（benchmark/测试时设 MILVUS_ENABLED=false 禁用，
# 避免触发 embedding 模型加载 + 污染真实 Milvus 数据）
_VECTOR_ENABLED = os.getenv("MILVUS_ENABLED", "true").lower() != "false"


class MemoryStore:
    """
    文件系统 Memory 存储。

    对应 Claude Code 的 memdir.ts + MEMORY.md 索引模式。
    """

    MEMORY_INDEX_FILE = "MEMORY.md"

    def __init__(self, memory_dir: str):
        self.memory_dir = Path(memory_dir)
        # 签名缓存: {文件名: ((mtime_ns, size), signature, memory.name)}
        self._sig_cache: dict = {}
        self._ensure_dir()
        # BM25 状态跟随 memory 目录（而非包目录）
        from . import vector_config
        vector_config.set_bm25_state_dir(self.memory_dir)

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

    def _refresh_signature_cache(self):
        """
        增量刷新签名缓存 —— 只读「新增或改过」的文件。

        朴素写法是每次 find_duplicate 都 load_all()，那是 O(n²) 次文件读：
        实测保存 500 条记忆从 0.4s 涨到 15.6s。这里用 scandir 拿到的
        (mtime, size) 当指纹，没变的文件直接复用上次算好的签名。
        """
        seen = set()
        try:
            entries = list(os.scandir(self.memory_dir))
        except OSError:
            return

        for entry in entries:
            if not entry.name.endswith(".md") or entry.name == self.MEMORY_INDEX_FILE:
                continue
            seen.add(entry.name)
            try:
                st = entry.stat()
            except OSError:
                continue
            stamp = (st.st_mtime_ns, st.st_size)
            cached = self._sig_cache.get(entry.name)
            if cached and cached[0] == stamp:
                continue  # 没变，复用
            try:
                raw = Path(entry.path).read_text(encoding="utf-8")
                mem = Memory.from_markdown(raw, entry.path)
            except Exception:
                continue
            if mem.name:
                self._sig_cache[entry.name] = (stamp, mem.signature(), mem.name)

        for gone in set(self._sig_cache) - seen:
            del self._sig_cache[gone]

    def find_duplicate(self, memory: Memory) -> Optional[Memory]:
        """
        按内容指纹找重复 —— 对应 OpenHarness add_memory_entry 的写入前比对。

        只认「**不同名字、相同内容**」才算重复；同名视为更新，正常覆盖。
        """
        self._refresh_signature_cache()
        sig = memory.signature()
        for _stamp, cached_sig, cached_name in self._sig_cache.values():
            if cached_sig == sig and cached_name != memory.name:
                return self.get(cached_name)
        return None

    def save(self, memory: Memory, dedupe: bool = True) -> str:
        """
        保存（创建或更新）一条记忆。同时写文件 + 写 Milvus（连不上降级回文件）。

        dedupe=True 时，内容与已有记忆完全重复（换个名字重写一遍）会跳过写入，
        直接返回已有文件的路径 —— 记忆库长期不去重会自己淹死自己。
        """
        self._ensure_dir()

        if dedupe:
            dup = self.find_duplicate(memory)
            if dup is not None:
                return dup.file_path or str(self.memory_dir / f"{dup.name}.md")

        file_path = self.memory_dir / f"{memory.name}.md"
        file_path.write_text(memory.to_markdown(), encoding="utf-8")
        self._update_index(memory)

        # 尝试写入 Milvus（延迟加载，失败静默降级）
        if _VECTOR_ENABLED:
            try:
                from .milvus_store import get_milvus_store
                store = get_milvus_store()
                if store.connected:
                    store.insert_memory(
                        memory_id=memory.name,
                        description=memory.description,
                        content=memory.content,
                        memory_type=memory.memory_type,
                    )
            except Exception:
                pass  # Milvus 不可用，文件存储兜底

        return str(file_path)

    def delete(self, name: str) -> bool:
        """删除一条记忆。同时删文件 + 删 Milvus"""
        file_path = self.memory_dir / f"{name}.md"
        deleted = False
        if file_path.exists():
            file_path.unlink()
            self._rebuild_index()
            deleted = True

        # 尝试删除 Milvus 中的记录
        if _VECTOR_ENABLED:
            try:
                from .milvus_store import get_milvus_store
                store = get_milvus_store()
                if store.connected:
                    store.delete_memory(name)
            except Exception:
                pass

        # 清掉这条记忆的使用统计，避免 usage_index.json 里留孤儿
        if deleted:
            try:
                from .usage import prune_usage
                prune_usage(self.memory_dir, [m.name for m in self.load_all()])
            except Exception:
                pass

        return deleted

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

    def search_vector(self, query: str, top_k: int = 5) -> List[Memory]:
        """
        向量检索（Milvus 混合检索）。

        Milvus 连不上时返回空列表（调用方降级回文件/LLM 直选）。
        """
        if not _VECTOR_ENABLED:
            return []
        try:
            from .milvus_store import get_milvus_store
            store = get_milvus_store()
            if not store.connected:
                return []
            results = store.hybrid_retrieve(query, top_k=top_k)
            memories = []
            for r in results:
                mem = Memory(
                    name=r.get("memory_id", ""),
                    description=r.get("description", ""),
                    content=r.get("content", ""),
                    memory_type=r.get("memory_type", "project"),
                )
                memories.append(mem)
            return memories
        except Exception:
            return []

    def sync_to_milvus(self) -> int:
        """
        把 memory/ 目录所有记忆批量同步到 Milvus。

        用于：提取子 Agent 用 Write 工具直接写了 .md 文件（不走 save()），
        提取完成后批量同步这些文件到 Milvus。

        返回同步的记忆条数。Milvus 不可用时返回 0。
        """
        memories = self.load_all()
        if not memories:
            return 0

        if not _VECTOR_ENABLED:
            return 0

        try:
            from .milvus_store import get_milvus_store
            store = get_milvus_store()
            if not store.connected:
                return 0

            data = [
                {
                    "memory_id": m.name,
                    "description": m.description,
                    "content": m.content,
                    "memory_type": m.memory_type,
                }
                for m in memories
            ]
            if store.insert_memories(data):
                return len(memories)
            return 0
        except Exception:
            return 0

    def __len__(self) -> int:
        return len(self.load_all())
