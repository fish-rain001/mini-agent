"""
SendMessageTool —— 对应 cc-haha-main src/tools/SendMessageTool/SendMessageTool.ts。

通过 MailboxManager 发送消息到目标 Agent 的 JSONL inbox 文件。
支持普通消息、广播、以及带语义的协议消息。
"""

from tools.base import Tool, ToolResult
from tools.mailbox import get_mailbox, MESSAGE


class SendMessageTool(Tool):
    """
    发送消息给其他 Agent。

    用法:
      - 普通消息: SendMessage(to="alice", message="hello")
      - 广播:     SendMessage(to="*", message="所有人注意")
      - 协议消息: SendMessage(to="alice", msg_type="shutdown_request",
                              message="请关闭")
    """

    name = "SendMessage"
    description = (
        "Send a message to another agent via their persistent JSONL mailbox. "
        "Use 'to' for the recipient agent name, or '*' to broadcast to all teammates. "
        "Use msg_type for protocol messages: shutdown_request, shutdown_approved, "
        "shutdown_rejected, plan_approval_request, plan_approval_response, mode_set_request. "
        "Messages are delivered automatically when the recipient drains their inbox."
    )

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "to": {
                    "type": "string",
                    "description": "Recipient agent name, or '*' to broadcast to all known agents"
                },
                "summary": {
                    "type": "string",
                    "description": "A 5-10 word summary shown as a one-line preview"
                },
                "message": {
                    "type": "string",
                    "description": "The message content"
                },
                "msg_type": {
                    "type": "string",
                    "enum": [
                        "message", "broadcast",
                        "shutdown_request", "shutdown_approved", "shutdown_rejected",
                        "plan_approval_request", "plan_approval_response",
                        "mode_set_request",
                    ],
                    "description": "Message type. Defaults to 'message'."
                },
            },
            "required": ["to", "message"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return False

    def is_concurrency_safe(self, input_data: dict) -> bool:
        return True

    async def call(self, input_data: dict, context) -> ToolResult:
        mailbox = get_mailbox()
        if not mailbox:
            return ToolResult(
                content="Mailbox not initialized. Start agent with init_mailbox().",
                is_error=True,
            )

        recipient = input_data["to"]
        message = input_data["message"]
        summary = input_data.get("summary", message[:100])
        msg_type = input_data.get("msg_type", MESSAGE)

        sender = context.extra.get("agent_name", "main")

        # ━━━ 广播 ━━━
        if recipient == "*":
            sent = mailbox.broadcast(
                sender=sender, msg_type=msg_type,
                content=message, summary=summary,
            )
            names = [m.recipient for m in sent]
            return ToolResult(
                content=f"Broadcast sent to {len(sent)} agent(s): "
                        f"{', '.join(names) if names else 'none'}."
            )

        # ━━━ 点对点 ━━━
        msg = mailbox.send(
            sender=sender, recipient=recipient,
            msg_type=msg_type, content=message, summary=summary,
        )
        return ToolResult(content=f"Message [{msg.msg_id}] sent to {recipient}.")


# ━━━ AgentLoop 集成接口 ━━━

def drain_messages(agent_name: str = "main") -> list:
    """
    排空指定 agent 的 inbox。
    由 AgentLoop._run_loop() 每轮调用。
    返回格式与旧版兼容: [{"to":..., "summary":..., "message":...}, ...]
    """
    mailbox = get_mailbox()
    if not mailbox:
        return []
    msgs = mailbox.drain(agent_name)
    return [
        {
            "to": m.recipient,
            "from": m.sender,
            "summary": m.summary,
            "message": m.content,
            "msg_type": m.msg_type,
            "request_id": m.request_id,
        }
        for m in msgs
    ]
