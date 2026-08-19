"""
记忆时效标记 —— 对应 cc-haha src/memdir/memoryAge.ts

用于在系统提示中标注记忆的"新旧程度"，提醒 LLM 旧记忆可能已过时。
"""

import time
from datetime import datetime


def memory_age_days(mtime_ms: float) -> int:
    """距今天数（向下取整） —— 对应 memoryAgeDays()"""
    now_ms = time.time() * 1000
    return int((now_ms - mtime_ms) / (1000 * 60 * 60 * 24))


def memory_age(mtime_ms: float) -> str:
    """人类可读的时效描述 —— 对应 memoryAge()

    返回:
      "today" / "yesterday" / "3 days ago" / "47 days ago" / ...
    """
    days = memory_age_days(mtime_ms)
    if days == 0:
        return "today"
    elif days == 1:
        return "yesterday"
    else:
        return f"{days} days ago"


def memory_freshness_text(mtime_ms: float) -> str:
    """时效提醒文本 —— 对应 memoryFreshnessText()

    > 1 天的记忆附带提醒：内容可能和当前代码不一致。
    """
    days = memory_age_days(mtime_ms)
    if days > 1:
        return (
            f"This memory was saved {days} days ago. "
            "If it references specific code, files, or flags, verify they still exist before acting."
        )
    return ""


def memory_freshness_note(mtime_ms: float) -> str:
    """时效提醒（带 system-reminder 标签） —— 对应 memoryFreshnessNote()"""
    text = memory_freshness_text(mtime_ms)
    if text:
        return f"<system-reminder>{text}</system-reminder>"
    return ""
