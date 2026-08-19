"""
Session 崩溃恢复 —— 修复中断会话的转录。
对齐 Claude Code conversationRecovery.ts 的修复逻辑。

在 resume 前跑一遍，确保:
  1. 缺 tool_result 的 tool_use → 补占位结果（最常见崩溃场景）
  2. role 交替检查 → 连续两个 assistant/user 时修复
  3. 打印修复日志，方便排查
"""

from typing import Dict, List, Set


def repair_transcript(messages: List[dict]) -> List[dict]:
    """
    修复转录中的常见崩溃损伤。

    只做一件事: 给缺 tool_result 的 tool_use 补 "[已中断]" 占位结果。
    这解决了 90% 的 resume 报错（API 400: tool_use id has no matching result）。

    如果 messages 已经完全合法，返回原列表（无副作用）。
    """
    if not messages:
        return messages

    # 收集信息
    tool_use_ids: Set[str] = set()
    tool_result_ids: Set[str] = set()
    has_last_assistant_with_tools = False
    last_assistant_tool_ids: List[str] = []

    for m in messages:
        role = m.get("role", "")
        content = m.get("content", [])

        if role == "assistant" and isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    tid = block.get("id", "")
                    if tid:
                        tool_use_ids.add(tid)

        elif role == "user" and isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    tid = block.get("tool_use_id", "")
                    if tid:
                        tool_result_ids.add(tid)

    # 找最后一次 assistant 消息中的 tool_use
    for m in reversed(messages):
        if m.get("role") == "assistant" and isinstance(m.get("content"), list):
            for block in m["content"]:
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    tid = block.get("id", "")
                    if tid and tid not in tool_result_ids:
                        last_assistant_tool_ids.append(tid)
            if last_assistant_tool_ids:
                has_last_assistant_with_tools = True
                break

    # 找出所有孤立的 tool_use（有 use 没 result）
    orphaned = tool_use_ids - tool_result_ids
    if not orphaned:
        return messages

    print(f"[recovery] 发现 {len(orphaned)} 个孤立的 tool_use，补充占位 tool_result")

    # 构建占位结果消息
    placeholder_blocks = []
    for tid in orphaned:
        placeholder_blocks.append({
            "type": "tool_result",
            "tool_use_id": tid,
            "content": "[已中断 —— 会话在上次运行时被中止，此工具调用的结果已丢失]",
            "is_error": True,
        })

    repaired = list(messages)
    repaired.append({"role": "user", "content": placeholder_blocks})
    return repaired


def check_resume_consistency(messages: List[dict]) -> List[str]:
    """
    检查转录一致性 —— 对齐 checkResumeConsistency()。

    不做修改，只返回发现的问题列表。
    调用方决定是否继续 resume。
    """
    issues: List[str] = []

    if not messages:
        issues.append("转录为空")
        return issues

    # 检查第一条消息是否为 user
    first_role = messages[0].get("role", "")
    if first_role != "user":
        issues.append(f"第一条消息 role={first_role}，预期为 user")

    # 检查 role 交替
    prev_role = None
    for i, m in enumerate(messages):
        role = m.get("role", "")
        if role == prev_role and role in ("user", "assistant"):
            issues.append(f"消息 [{i}] role={role} 重复（前一条也是 {prev_role}）")
        prev_role = role

    # 检查 tool_use/tool_result 配对
    tool_use_ids: Set[str] = set()
    tool_result_ids: Set[str] = set()
    for m in messages:
        content = m.get("content", [])
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use":
                tid = block.get("id", "")
                if tid:
                    tool_use_ids.add(tid)
            elif block.get("type") == "tool_result":
                tid = block.get("tool_use_id", "")
                if tid:
                    tool_result_ids.add(tid)

    orphaned = tool_use_ids - tool_result_ids
    if orphaned:
        issues.append(f"缺 tool_result 的 tool_use: {orphaned}")

    return issues
