"""
Teammate Mailbox — 对应 cc-haha-main src/utils/teammateMailbox.ts。

基于 JSONL 文件的持久化 Agent 通信通道。每个 Agent 维护一个独立的 inbox 文件，
支持点对点消息、广播、以及带语义的协议消息。

协议消息类型:
  - message              — 普通通信
  - broadcast            — 广播给所有队友
  - shutdown_request     — Lead 请求子 Agent 关闭
  - shutdown_approved    — 子 Agent 同意关闭
  - shutdown_rejected    — 子 Agent 拒绝关闭
  - plan_approval_request — 请求审批计划
  - plan_approval_response — 审批响应
  - mode_set_request     — 请求切换模式

RequestStore:
  每个协议请求生成唯一 request_id，记录状态（pending/approved/rejected），
  避免一次性消息丢失导致的状态不一致。
"""

import json
import os
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from utils.file_lock import exclusive_file_lock

# ━━━ 消息类型 ━━━

MESSAGE = "message"
BROADCAST = "broadcast"
SHUTDOWN_REQUEST = "shutdown_request"
SHUTDOWN_APPROVED = "shutdown_approved"
SHUTDOWN_REJECTED = "shutdown_rejected"
PLAN_APPROVAL_REQUEST = "plan_approval_request"
PLAN_APPROVAL_RESPONSE = "plan_approval_response"
MODE_SET_REQUEST = "mode_set_request"

PROTOCOL_TYPES = {
    SHUTDOWN_REQUEST, SHUTDOWN_APPROVED, SHUTDOWN_REJECTED,
    PLAN_APPROVAL_REQUEST, PLAN_APPROVAL_RESPONSE, MODE_SET_REQUEST,
}


# ━━━ 数据结构 ━━━

@dataclass
class MailboxMessage:
    """一条 inbox 消息"""
    msg_id: str
    msg_type: str                        # message | broadcast | shutdown_request | ...
    sender: str                          # 发送方 agent name
    recipient: str                       # 接收方 agent name（broadcast 时可为 "*"）
    summary: str = ""
    content: str = ""
    request_id: Optional[str] = None     # 协议消息的请求 ID
    timestamp: float = field(default_factory=time.time)


@dataclass
class RequestState:
    """一条协议请求的状态"""
    request_id: str
    request_type: str                    # shutdown_request | plan_approval_request | ...
    sender: str
    recipient: str
    status: str = "pending"              # pending | approved | rejected
    created_at: float = field(default_factory=time.time)
    resolved_at: Optional[float] = None


# ━━━ Mailbox 管理器 ━━━

class MailboxManager:
    """
    全局 Mailbox 管理器。

    目录结构:
      <project>/.claude/mailbox/
        <agent_name>.jsonl      # 每个 agent 的 inbox
        requests.json           # RequestStore
    """

    def __init__(self, project_dir: str):
        self.project_dir = project_dir
        self.mailbox_dir = os.path.join(project_dir, ".claude", "mailbox")
        self.requests_path = os.path.join(self.mailbox_dir, "requests.json")
        os.makedirs(self.mailbox_dir, exist_ok=True)
        self._requests: Dict[str, RequestState] = {}
        self._load_requests()
        self._known_agents: set[str] = set()

    # ━━━ Inbox 路径 ━━━

    def _inbox_path(self, agent_name: str) -> str:
        return os.path.join(self.mailbox_dir, f"{agent_name}.jsonl")

    def _inbox_lock_path(self, agent_name: str) -> str:
        """inbox 的锁文件 —— 独立于数据文件，drain 要在持锁期间做「读+清空」"""
        return os.path.join(self.mailbox_dir, f"{agent_name}.jsonl.lock")

    # ━━━ 发送 ━━━

    def send(self, sender: str, recipient: str, msg_type: str,
             content: str, summary: str = "",
             request_id: str = None) -> MailboxMessage:
        """发送一条消息到指定收件人的 inbox"""
        msg = MailboxMessage(
            msg_id=uuid.uuid4().hex[:12],
            msg_type=msg_type,
            sender=sender,
            recipient=recipient,
            summary=summary or content[:100],
            content=content,
            request_id=request_id,
        )
        path = self._inbox_path(recipient)
        with exclusive_file_lock(Path(self._inbox_lock_path(recipient))):
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(self._msg_to_dict(msg), ensure_ascii=False) + "\n")

        self._known_agents.add(recipient)
        return msg

    def broadcast(self, sender: str, msg_type: str, content: str,
                  summary: str = "", exclude: set = None) -> List[MailboxMessage]:
        """广播消息给所有已知队友（排除 exclude 中的 agent）"""
        exclude = exclude or set()
        exclude.add(sender)  # 不发给自己
        sent = []
        for name in self._known_agents:
            if name not in exclude:
                msg = self.send(sender, name, BROADCAST, content, summary)
                sent.append(msg)
        return sent

    # ━━━ 接收 ━━━

    def drain(self, agent_name: str) -> List[MailboxMessage]:
        """
        排空指定 agent 的 inbox。
        读取所有未读消息，清空文件，返回消息列表。
        """
        path = self._inbox_path(agent_name)
        if not os.path.isfile(path):
            return []

        # 「读取 + 清空」必须在同一把锁里完成 —— 否则两个 agent 并发 drain
        # 同一个 inbox 时，后者清空掉的是前者已读之后新到达的消息，消息直接丢失。
        messages = []
        with exclusive_file_lock(Path(self._inbox_lock_path(agent_name))):
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            data = json.loads(line)
                            messages.append(self._dict_to_msg(data))
                        except json.JSONDecodeError:
                            continue

            # 清空文件（已消费）
            with open(path, "w", encoding="utf-8") as f:
                pass

        return messages

    def peek(self, agent_name: str) -> List[MailboxMessage]:
        """查看 inbox 消息但不清空（用于预览）"""
        path = self._inbox_path(agent_name)
        if not os.path.isfile(path):
            return []
        messages = []
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        data = json.loads(line)
                        messages.append(self._dict_to_msg(data))
                    except json.JSONDecodeError:
                        continue
        return messages

    # ━━━ Agent 注册 ━━━

    def register_agent(self, agent_name: str) -> None:
        """注册一个 agent（创建空 inbox 文件）"""
        self._known_agents.add(agent_name)
        path = self._inbox_path(agent_name)
        if not os.path.isfile(path):
            with open(path, "w", encoding="utf-8") as f:
                pass

    def unregister_agent(self, agent_name: str) -> None:
        """注销 agent（删除 inbox 文件）"""
        self._known_agents.discard(agent_name)
        path = self._inbox_path(agent_name)
        if os.path.isfile(path):
            os.remove(path)

    def list_agents(self) -> List[str]:
        """列出所有已知 agent"""
        # 扫描 mailbox 目录
        if os.path.isdir(self.mailbox_dir):
            for fname in os.listdir(self.mailbox_dir):
                if fname.endswith(".jsonl") and fname != "requests.json":
                    name = fname[:-6]  # 去掉 .jsonl
                    self._known_agents.add(name)
        return sorted(self._known_agents)

    # ━━━ RequestStore ━━━

    def create_request(self, request_type: str, sender: str,
                       recipient: str) -> RequestState:
        """创建一个协议请求"""
        req = RequestState(
            request_id=f"{request_type}-{uuid.uuid4().hex[:8]}",
            request_type=request_type,
            sender=sender,
            recipient=recipient,
        )
        self._requests[req.request_id] = req
        self._save_requests()
        return req

    def get_request(self, request_id: str) -> Optional[RequestState]:
        return self._requests.get(request_id)

    def resolve_request(self, request_id: str, status: str) -> Optional[RequestState]:
        """更新请求状态（approved/rejected）"""
        req = self._requests.get(request_id)
        if req and req.status == "pending":
            req.status = status
            req.resolved_at = time.time()
            self._save_requests()
            return req
        return None

    def get_pending_requests(self, recipient: str) -> List[RequestState]:
        """获取某个 agent 的所有待处理请求"""
        return [r for r in self._requests.values()
                if r.recipient == recipient and r.status == "pending"]

    def _load_requests(self) -> None:
        if os.path.isfile(self.requests_path):
            try:
                with open(self.requests_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                for rid, rdata in data.items():
                    self._requests[rid] = RequestState(
                        request_id=rdata.get("request_id", rid),
                        request_type=rdata.get("request_type", ""),
                        sender=rdata.get("sender", ""),
                        recipient=rdata.get("recipient", ""),
                        status=rdata.get("status", "pending"),
                        created_at=rdata.get("created_at", 0),
                        resolved_at=rdata.get("resolved_at"),
                    )
            except Exception:
                pass

    def _save_requests(self) -> None:
        data = {}
        for rid, req in self._requests.items():
            data[rid] = {
                "request_id": req.request_id,
                "request_type": req.request_type,
                "sender": req.sender,
                "recipient": req.recipient,
                "status": req.status,
                "created_at": req.created_at,
                "resolved_at": req.resolved_at,
            }
        with open(self.requests_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    # ━━━ 序列化 ━━━

    @staticmethod
    def _msg_to_dict(msg: MailboxMessage) -> dict:
        return {
            "msg_id": msg.msg_id,
            "msg_type": msg.msg_type,
            "sender": msg.sender,
            "recipient": msg.recipient,
            "summary": msg.summary,
            "content": msg.content,
            "request_id": msg.request_id,
            "timestamp": msg.timestamp,
        }

    @staticmethod
    def _dict_to_msg(data: dict) -> MailboxMessage:
        return MailboxMessage(
            msg_id=data.get("msg_id", ""),
            msg_type=data.get("msg_type", MESSAGE),
            sender=data.get("sender", ""),
            recipient=data.get("recipient", ""),
            summary=data.get("summary", ""),
            content=data.get("content", ""),
            request_id=data.get("request_id"),
            timestamp=data.get("timestamp", 0),
        )


# ━━━ 全局实例 ━━━

_mailbox: Optional[MailboxManager] = None


def get_mailbox() -> Optional[MailboxManager]:
    return _mailbox


def init_mailbox(project_dir: str) -> MailboxManager:
    global _mailbox
    _mailbox = MailboxManager(project_dir)
    return _mailbox


# ━━━ Shutdown 协议辅助函数 ━━━

def create_shutdown_request(sender: str, recipient: str, reason: str = "") -> dict:
    """创建一个 shutdown 请求"""
    mailbox = get_mailbox()
    if not mailbox:
        return {}
    req = mailbox.create_request(SHUTDOWN_REQUEST, sender, recipient)
    msg = mailbox.send(
        sender=sender, recipient=recipient,
        msg_type=SHUTDOWN_REQUEST,
        content=reason or "Requesting shutdown.",
        summary=f"Shutdown request from {sender}",
        request_id=req.request_id,
    )
    return {"request_id": req.request_id, "msg_id": msg.msg_id}


def respond_shutdown(recipient: str, request_id: str,
                     approved: bool, reason: str = "") -> dict:
    """响应 shutdown 请求"""
    mailbox = get_mailbox()
    if not mailbox:
        return {}
    req = mailbox.get_request(request_id)
    if not req:
        return {"error": "Request not found"}

    status = SHUTDOWN_APPROVED if approved else SHUTDOWN_REJECTED
    mailbox.resolve_request(request_id, "approved" if approved else "rejected")

    msg = mailbox.send(
        sender=recipient, recipient=req.sender,
        msg_type=status,
        content=reason or ("Shutdown approved." if approved else "Shutdown rejected."),
        summary=f"Shutdown {'approved' if approved else 'rejected'} by {recipient}",
        request_id=request_id,
    )
    return {"request_id": request_id, "msg_id": msg.msg_id, "status": status}
