"""
记忆使用统计 —— 移植自 OpenHarness memory/usage.py。

解决的问题：记忆库只增不减。没有使用统计，dream 整理时只能靠 LLM 主观
判断"这条还有用吗"，而它并不知道哪条记忆过去两个月一次都没被召回过。

数据落在 memory_dir/usage_index.json：
  {
    "windows-encoding": {"use_count": 12, "last_used_at": 1756...},
    "old-api-endpoint": {"use_count": 1,  "last_used_at": 1740...}
  }

与原实现的差异（仅适配）：
  - 原实现的 importance 来自 18 字段 frontmatter，mini-agent 的记忆只有
    name/description/type 三个字段，所以 stale 判定去掉 importance 维度，
    只按「多久没用过 + 用过几次」判断
"""

import json
import time
from pathlib import Path
from typing import Dict, Iterable, List

USAGE_INDEX_FILE = "usage_index.json"

# stale 判定阈值（对齐 OpenHarness find_stale_memory_candidates 的 60 天）
STALE_DAYS = 60
STALE_MAX_USE_COUNT = 1


def _index_path(memory_dir) -> Path:
    return Path(memory_dir) / USAGE_INDEX_FILE


def load_usage(memory_dir) -> Dict[str, dict]:
    """读取使用统计。文件不存在或损坏都返回空表 —— 统计缺失不该影响主流程。"""
    path = _index_path(memory_dir)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_usage(memory_dir, usage: Dict[str, dict]) -> None:
    """原子写 —— tmp + replace，避免写一半崩溃留下损坏的 JSON"""
    path = _index_path(memory_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(usage, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    except Exception:
        pass  # 统计写失败不该影响记忆本身


def mark_used(memory_dir, names: Iterable[str]) -> None:
    """
    标记这些记忆被召回过 —— 对应 mark_memory_used()。

    在 recall 命中后调用。没有这个打点，usage 表永远是空的。
    """
    names = [n for n in names if n]
    if not names:
        return
    usage = load_usage(memory_dir)
    now = time.time()
    for name in names:
        entry = usage.setdefault(name, {"use_count": 0, "last_used_at": 0})
        entry["use_count"] = int(entry.get("use_count", 0)) + 1
        entry["last_used_at"] = now
    _save_usage(memory_dir, usage)


def find_stale_candidates(
    memory_dir,
    known_names: Iterable[str],
    stale_days: int = STALE_DAYS,
    max_use_count: int = STALE_MAX_USE_COUNT,
) -> List[str]:
    """
    找出「很久没被召回、且历史上也几乎没用过」的记忆 —— 对应
    find_stale_memory_candidates()。

    注意这里只产出**候选**，不删除任何东西。删不删由 dream 的 LLM 决定 ——
    使用统计只是给它一个它自己看不到的信号。

    从未被记录过的记忆（usage 表里没有）不算 stale：可能是刚写入的。
    """
    usage = load_usage(memory_dir)
    cutoff = time.time() - stale_days * 86400
    stale = []
    for name in known_names:
        entry = usage.get(name)
        if entry is None:
            continue  # 没有记录 ≠ 没用过，可能是新写的
        if int(entry.get("use_count", 0)) > max_use_count:
            continue
        if float(entry.get("last_used_at", 0)) >= cutoff:
            continue
        stale.append(name)
    return stale


def prune_usage(memory_dir, known_names: Iterable[str]) -> int:
    """删掉已经不存在的记忆的统计条目，返回清理条数"""
    usage = load_usage(memory_dir)
    known = set(known_names)
    orphans = [k for k in usage if k not in known]
    if orphans:
        for k in orphans:
            del usage[k]
        _save_usage(memory_dir, usage)
    return len(orphans)
