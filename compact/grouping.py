"""
消息分组逻辑 —— 1:1 复刻 cc-haha-main src/services/compact/grouping.ts

按 API round 边界对消息分组。一个新的 assistant 消息（message.id 变化）
标志着一轮新的 API round-trip 开始。这比按"用户输入"分组更细粒度，
允许在单用户提示的长时间 agentic session 中进行 reactive compact。

核心:
  - 边界在 assistant message.id 变化时触发
  - 同一次 API 响应的 streaming chunks 共享同一个 id，不会误拆分
"""

from typing import Any, Dict, List


def group_messages_by_api_round(messages: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    """
    对应 groupMessagesByApiRound()

    将消息按 API round 分组：每个 API 往返一个组。
    当遇到新的 assistant 消息（message.id 不同于上一个）时触发边界。

    对于结构良好的对话，这是一个 API 安全的拆分点——
    API 协议要求每个 tool_use 在下一次 assistant turn 之前被 resolve，
    因此配对有效性自然由 assistant-id 边界保证。
    """
    groups = []
    current = []
    last_assistant_id = None

    for msg in messages:
        if msg.get("role") == "assistant" and current:
            msg_id = msg.get("message_id") or msg.get("id")
            if msg_id != last_assistant_id:
                groups.append(current)
                current = [msg]
            else:
                current.append(msg)
        else:
            current.append(msg)

        if msg.get("role") == "assistant":
            last_assistant_id = msg.get("message_id") or msg.get("id")

    if current:
        groups.append(current)

    return groups


def find_api_round_boundaries(messages: List[Dict[str, Any]]) -> List[int]:
    """
    返回每个 API round 边界的消息索引列表。
    可用于在 reactive compact 时选择安全的拆分点。
    """
    boundaries = [0]
    last_assistant_id = None

    for i, msg in enumerate(messages):
        if msg.get("role") == "assistant":
            msg_id = msg.get("message_id") or msg.get("id")
            if last_assistant_id is not None and msg_id != last_assistant_id:
                boundaries.append(i)
            last_assistant_id = msg_id

    return boundaries
