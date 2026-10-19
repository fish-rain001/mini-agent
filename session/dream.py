"""
autoDream —— 对齐 Claude Code autoDream/。

源文件:
  - autoDream.ts (line 54-103: DEFAULTS + gate 检查)
  - consolidationLock.ts (lock + PID + stale 回收)
  - consolidationPrompt.ts (4-phase dream prompt)

Gate 顺序（autoDream.ts:5-8，cheapest first）:
  1. Time gate:     距上次整理 >= minHours 小时
  2. Session gate:  上次整理后新增 >= minSessions 个 session
  3. Lock gate:     没有其他进程在整理
"""

import os
import shutil
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from .transcript import TranscriptStore

# 对齐 autoDream.ts:63-66 DEFAULTS
DEFAULT_MIN_HOURS = 24
DEFAULT_MIN_SESSIONS = 5

# 对齐 consolidationLock.ts:19 HOLDER_STALE_MS
HOLDER_STALE_MS = 60 * 60 * 1000  # 1 小时

# 对齐 memdir.ts ENTRYPOINT_NAME + MAX_ENTRYPOINT_LINES
ENTRYPOINT_NAME = "MEMORY.md"
MAX_ENTRYPOINT_LINES = 200
DIR_EXISTS_GUIDANCE = (
    "The directory already exists and contains memory files. "
    "Skim the index and existing files before writing."
)


def _build_consolidation_prompt(memory_root: str, transcript_dir: str, extra: str = "") -> str:
    """
    对齐 consolidationPrompt.ts buildConsolidationPrompt()（line 10-65）。
    4 phases: orient → gather → consolidate → prune。
    """
    extra_section = f"\n\n## Additional context\n\n{extra}" if extra else ""
    return f"""# Dream: Memory Consolidation

You are performing a dream — a reflective pass over your memory files. Synthesize what you've learned recently into durable, well-organized memories so that future sessions can orient quickly.

Memory directory: `{memory_root}`
{DIR_EXISTS_GUIDANCE}

Session transcripts: `{transcript_dir}` (large JSONL files — grep narrowly, don't read whole files)

---

## Phase 1 — Orient

- `ls` the memory directory to see what already exists
- Read `{ENTRYPOINT_NAME}` to understand the current index
- Skim existing topic files so you improve them rather than creating duplicates
- If `logs/` or `sessions/` subdirectories exist (assistant-mode layout), review recent entries there

## Phase 2 — Gather recent signal

Look for new information worth persisting. Sources in rough priority order:

1. **Daily logs** (`logs/YYYY/MM/YYYY-MM-DD.md`) if present — these are the append-only stream
2. **Existing memories that drifted** — facts that contradict something you see in the codebase now
3. **Transcript search** — if you need specific context (e.g., "what was the error message from yesterday's build failure?"), grep the JSONL transcripts for narrow terms:
   `grep -rn "<narrow term>" {transcript_dir}/ --include="*.jsonl" | tail -50`

Don't exhaustively read transcripts. Look only for things you already suspect matter.

## Phase 3 — Consolidate

For each thing worth remembering, write or update a memory file at the top level of the memory directory. Use the memory file format and type conventions from your system prompt's auto-memory section — it's the source of truth for what to save, how to structure it, and what NOT to save.

Focus on:
- Merging new signal into existing topic files rather than creating near-duplicates
- Converting relative dates ("yesterday", "last week") to absolute dates so they remain interpretable after time passes
- Deleting contradicted facts — if today's investigation disproves an old memory, fix it at the source

## Phase 4 — Prune and index

Update `{ENTRYPOINT_NAME}` so it stays under {MAX_ENTRYPOINT_LINES} lines AND under ~25KB. It's an **index**, not a dump — each entry should be one line under ~150 characters: `- [Title](file.md) — one-line hook`. Never write memory content directly into it.

- Remove pointers to memories that are now stale, wrong, or superseded
- Demote verbose entries: if an index line is over ~200 chars, it's carrying content that belongs in the topic file — shorten the line, move the detail
- Add pointers to newly important memories
- Resolve contradictions — if two files disagree, fix the wrong one

---

Return a brief summary of what you consolidated, updated, or pruned. If nothing changed (memories are already tight), say so.{extra_section}"""


class DreamService:
    """
    autoDream 服务 —— 对齐 autoDream.ts + consolidationLock.ts。

    对应源码 initAutoDream() 的 closure-scoped 状态管理。
    """

    def __init__(
        self,
        transcript_store: TranscriptStore,
        memory_dir: str,
        min_hours: int = DEFAULT_MIN_HOURS,
        min_sessions: int = DEFAULT_MIN_SESSIONS,
    ):
        self.store = transcript_store
        self.memory_dir = memory_dir
        self.min_hours = min_hours
        self.min_sessions = min_sessions
        # 对应源码 closure-scoped runner（autoDream.ts:111-116）
        self._config = None
        self._tool_registry = None

    def configure(self, config, tool_registry):
        self._config = config
        self._tool_registry = tool_registry

    # ---- Gate 检查（对齐 autoDream.ts shouldRunDream） ----

    def should_run(self) -> bool:
        """三层 gate —— 对应 autoDream.ts:95-100 isGateOpen() + runDream() 的 gate 检查"""
        last = self._read_last_consolidated_at()

        # 1. Time gate: 距上次整理 >= minHours
        hours_since = (time.time() * 1000 - last) / (1000 * 60 * 60)
        if hours_since < self.min_hours:
            return False

        # 2. Session gate: 新增足够 session
        new_sessions = self.store.list_sessions_touched_since(last)
        if len(new_sessions) < self.min_sessions:
            return False

        # 3. Lock gate: 没有其他进程在整理
        if self._is_locked():
            return False

        return True

    # ---- Lock 管理（对齐 consolidationLock.ts） ----

    def acquire_lock(self) -> Optional[float]:
        """对应 tryAcquireConsolidationLock() —— PID 写入锁文件，返回 priorMtime 或 None"""
        lock_path = self._lock_path()
        os.makedirs(os.path.dirname(lock_path), exist_ok=True)

        prior = self._read_last_consolidated_at()

        # 检查是否被 live PID 持有（stale 则回收）
        if os.path.isfile(lock_path):
            mtime = os.path.getmtime(lock_path) * 1000
            if (time.time() * 1000) - mtime < HOLDER_STALE_MS:
                try:
                    with open(lock_path, "r") as f:
                        pid = int(f.read().strip())
                    if self._is_pid_running(pid):
                        return None
                except Exception:
                    pass  # unparseable → reclaim

        # 写 PID
        with open(lock_path, "w") as f:
            f.write(str(os.getpid()))

        # 验证（对齐源码 re-read 防竞争，line 75-81）
        try:
            with open(lock_path, "r") as f:
                if int(f.read().strip()) != os.getpid():
                    return None
        except Exception:
            return None

        return prior if prior > 0 else 0

    def rollback_lock(self, prior_mtime: float):
        """对应 rollbackConsolidationLock() —— priorMtime=0 时删文件"""
        lock_path = self._lock_path()
        try:
            if prior_mtime == 0:
                os.unlink(lock_path)
            else:
                with open(lock_path, "w") as f:
                    f.write("")
                t = prior_mtime / 1000
                os.utime(lock_path, (t, t))
        except Exception:
            pass

    def record_consolidation(self):
        """对应 recordConsolidation() —— 手动 /dream 后标记"""
        lock_path = self._lock_path()
        os.makedirs(os.path.dirname(lock_path), exist_ok=True)
        with open(lock_path, "w") as f:
            f.write(str(os.getpid()))

    # ---- Dream 执行（对齐 autoDream.ts runDream + consolidationPrompt.ts） ----

    async def run_dream(self) -> str:
        """Fork 子 agent 执行 4-phase dream"""
        if self._config is None or self._tool_registry is None:
            return "DreamService: not configured"

        # 获取锁（对齐 tryAcquireConsolidationLock）
        prior_mtime = self.acquire_lock()
        if prior_mtime is None:
            return "DreamService: lock held by another process"

        from agent.loop import AgentLoop

        dream_prompt = _build_consolidation_prompt(
            self.memory_dir,
            self.store.project_dir,
        )

        last = self._read_last_consolidated_at()
        new_sessions = self.store.list_sessions_touched_since(last)

        # ---- 备份（对齐 OpenHarness autodream/backup.py）----
        # dream 是 fork 一个子 agent 去直接改写记忆文件，跑坏了没有回头路。
        # 先复制一份，异常时整体还原。
        backup_dir = self._backup_memories()

        # ---- stale 候选注入 ----
        # 使用统计是 LLM 自己看不到的信号：哪些记忆很久没被召回过。
        stale_section = self._build_stale_section()

        sub_loop = AgentLoop(self._config, self._tool_registry)

        all_output = []
        try:
            async for chunk in sub_loop.run(
                user_message=(
                    f"Sessions since last consolidation: {len(new_sessions)}\n"
                    f"Last consolidated: {datetime.fromtimestamp(last / 1000).isoformat() if last else 'never'}\n"
                    f"{stale_section}"
                    "Follow the dream phases to consolidate memories."
                ),
                system_prompt=dream_prompt,
            ):
                all_output.append(chunk)
        except Exception as e:
            restored = ""
            if backup_dir:
                if self._restore_memories(backup_dir):
                    restored = "，记忆已还原到 dream 前的状态"
                self._cleanup_backup(backup_dir)
            self.rollback_lock(prior_mtime)
            return f"Dream failed: {e}{restored}"

        # ---- diff（对齐 diff_memory_dirs）----
        diff_line = ""
        if backup_dir:
            diff = self._diff_memories(backup_dir)
            self._cleanup_backup(backup_dir)
            if any(diff.values()):
                diff_line = (
                    f"\n\n[Dream diff] 新增 {len(diff['added'])} / "
                    f"修改 {len(diff['changed'])} / 删除 {len(diff['removed'])}"
                )
                for label, key in (("新增", "added"), ("修改", "changed"), ("删除", "removed")):
                    if diff[key]:
                        diff_line += f"\n  {label}: {', '.join(diff[key])}"
            else:
                diff_line = "\n\n[Dream diff] 记忆文件无变化"

        self.record_consolidation()
        return "".join(all_output).strip() + diff_line

    # ---- 备份 / 还原 / diff（对齐 autodream/backup.py） ----

    def _md_files(self, directory) -> dict:
        """读取目录下所有 .md 记忆文件，返回 {文件名: 内容}"""
        result = {}
        try:
            for f in Path(directory).glob("*.md"):
                result[f.name] = f.read_text(encoding="utf-8")
        except Exception:
            pass
        return result

    def _backup_memories(self) -> Optional[str]:
        """复制 memory/*.md 到临时目录，返回备份路径（失败返回 None，不阻塞 dream）"""
        try:
            backup = tempfile.mkdtemp(prefix="dream-backup-")
            for f in Path(self.memory_dir).glob("*.md"):
                shutil.copy2(f, Path(backup) / f.name)
            return backup
        except Exception:
            return None

    def _restore_memories(self, backup_dir: str) -> bool:
        """把备份的 .md 还原回 memory/（只动 .md，锁文件和 usage 统计不碰）"""
        try:
            for f in Path(self.memory_dir).glob("*.md"):
                f.unlink()
            for f in Path(backup_dir).glob("*.md"):
                shutil.copy2(f, Path(self.memory_dir) / f.name)
            return True
        except Exception:
            return False

    def _diff_memories(self, backup_dir: str) -> dict:
        """对比 dream 前后，返回 {added, changed, removed} 文件名列表"""
        before = self._md_files(backup_dir)
        after = self._md_files(self.memory_dir)
        return {
            "added": sorted(set(after) - set(before)),
            "removed": sorted(set(before) - set(after)),
            "changed": sorted(n for n in set(before) & set(after) if before[n] != after[n]),
        }

    def _cleanup_backup(self, backup_dir: str) -> None:
        try:
            shutil.rmtree(backup_dir, ignore_errors=True)
        except Exception:
            pass

    def _build_stale_section(self) -> str:
        """把「很久没被召回」的记忆作为删除候选提示给 dream 子 agent"""
        try:
            from memory.usage import find_stale_candidates, STALE_DAYS
            names = [f.stem for f in Path(self.memory_dir).glob("*.md")
                     if f.name != "MEMORY.md"]
            stale = find_stale_candidates(self.memory_dir, names)
            if not stale:
                return ""
            return (
                f"Memories not recalled in the last {STALE_DAYS} days "
                f"(consider pruning if still irrelevant): {', '.join(stale)}\n"
            )
        except Exception:
            return ""

    # ---- 辅助 ----

    def _lock_path(self) -> str:
        return os.path.join(self.memory_dir, ".consolidate-lock")

    def _read_last_consolidated_at(self) -> float:
        """对应 readLastConsolidatedAt() —— 锁文件 mtime = 上次整理时间"""
        try:
            return os.path.getmtime(self._lock_path()) * 1000
        except OSError:
            return 0

    def _is_locked(self) -> bool:
        """只读检查锁是否被 live PID 持有"""
        lock_path = self._lock_path()
        if not os.path.isfile(lock_path):
            return False
        mtime = os.path.getmtime(lock_path) * 1000
        if (time.time() * 1000) - mtime >= HOLDER_STALE_MS:
            return False
        try:
            with open(lock_path, "r") as f:
                pid = int(f.read().strip())
            return self._is_pid_running(pid)
        except Exception:
            return False

    @staticmethod
    def _is_pid_running(pid: int) -> bool:
        try:
            os.kill(pid, 0)
            return True
        except (OSError, PermissionError):
            return False
