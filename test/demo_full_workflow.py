"""
完整演示：Multi-Agent + Worktree + Autonomous Task Discovery + Mailbox + Shutdown。

场景:
  Lead Agent 在 worktree 隔离区中投放 3 个修复任务，
  两个 Worker Agent 进入 autonomous 模式，自主抢任务并行工作，
  通过 mailbox 互相通信，全部完成后 shutdown。

运行:
  python test/demo_full_workflow.py                 # 默认写到演示项目目录
  DEMO_PROJECT_DIR=/path/to/proj python test/demo_full_workflow.py

运行后检查（文件都保留，不清理），在演示项目目录下:
  .claude/worktrees/fix-sprint/     — 隔离区（含项目文件副本 + 已修复的文件）
  .claude/mailbox/main.jsonl        — 主 Agent inbox
  .claude/mailbox/worker-001.jsonl  — Worker-1 inbox
  .claude/mailbox/worker-002.jsonl  — Worker-2 inbox
  .claude/mailbox/requests.json     — shutdown 请求状态
  .tasks/a_*.json                   — 任务文件
"""

import asyncio
import json
import os
import sys
import shutil

# 脚本在 test/ 下，项目根是上一级
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 演示产物写到独立的演示项目，不污染 mini-agent 源码树。
# （原来这里是 dirname(__file__)，会在框架自己的目录里生成 worktree/mailbox/.tasks，
#  实测一次运行留下 122 个文件和一个注册进 git 的 worktree。）
project_dir = os.environ.get("DEMO_PROJECT_DIR", r"E:\xqtd\demo-project-a")
if not os.path.isdir(project_dir):
    print(f"演示项目目录不存在: {project_dir}")
    print("用 DEMO_PROJECT_DIR 环境变量指定一个 git 仓库目录再跑。")
    sys.exit(1)
os.chdir(project_dir)   # worktree 工具用的是 os.getcwd()


def step_header(step, title):
    print()
    print("=" * 60)
    print(f"  Step {step}: {title}")
    print("=" * 60)


async def demo():
    print(f"Project: {project_dir}")
    print("场景: Lead 投放 3 个修复任务，2 个 Worker 自主抢任务并行修复")
    print()

    # ═══════════════════════════════════════════════════════════════
    # Step 0: 清理旧的 worktree（保证每次跑都是干净状态）
    # 注意：mailbox/tasks 等运行时数据在 worktree 里，跟着 worktree 一起删
    # ═══════════════════════════════════════════════════════════════
    import subprocess
    subprocess.run(["git", "worktree", "prune"], cwd=project_dir,
                   capture_output=True)
    # 找到所有 fix-sprint 开头的 worktree，逐个删除
    wt_list = subprocess.run(["git", "worktree", "list", "--porcelain"],
                             cwd=project_dir, capture_output=True, text=True)
    for line in wt_list.stdout.split("\n"):
        if line.startswith("worktree ") and "fix-sprint" in line:
            path = line.split(" ", 1)[1]
            subprocess.run(["git", "worktree", "remove", "--force", path],
                           cwd=project_dir, capture_output=True)
    # 删除所有 fix-sprint 开头的分支
    branch_list = subprocess.run(["git", "branch"], cwd=project_dir,
                                 capture_output=True, text=True)
    for line in branch_list.stdout.split("\n"):
        line = line.strip().lstrip("* ")
        if line.startswith("worktree/fix-sprint"):
            subprocess.run(["git", "branch", "-D", line],
                           cwd=project_dir, capture_output=True)

    # ═══════════════════════════════════════════════════════════════
    # Step 1: 用真正的 git worktree 创建隔离区
    # ═══════════════════════════════════════════════════════════════
    step_header(1, "git worktree add 创建隔离区")

    from utils.worktree import create_worktree_for_session

    # 切到项目根目录，调用真正的 worktree 创建
    os.chdir(project_dir)
    session = await create_worktree_for_session(
        session_id="demo-session",
        slug="fix-sprint",
    )
    worktree_dir = session.worktree_path
    worktree_branch = session.worktree_branch

    print(f"  隔离区: {worktree_dir}")
    print(f"  分支: {worktree_branch}")
    print(f"  git worktree 自动检出了仓库所有文件:")
    for root, dirs, files in os.walk(worktree_dir):
        for f in sorted(files):
            print(f"    {os.path.relpath(os.path.join(root, f), worktree_dir)}")

    # 在 worktree 里埋 bug 文件（git 仓库里没有这些文件，是任务要修的目标）
    with open(os.path.join(worktree_dir, "config.py"), "w") as f:
        f.write("PORT = 3000\nDEBUG = True\nAPI_KEY = 'sk-test-broken'\n")
    os.makedirs(os.path.join(worktree_dir, "src"), exist_ok=True)
    with open(os.path.join(worktree_dir, "src", "auth.py"), "w") as f:
        f.write("def login(user, pwd):\n    return check_creds(user, pwd)\n")
    with open(os.path.join(worktree_dir, "src", "email.py"), "w") as f:
        f.write("SMTP_HOST = 'localhost'\nSMTP_PORT = 25\n")
    print(f"\n  埋了 3 个 bug 文件（Worker 的任务目标）: config.py, src/auth.py, src/email.py")

    # ═══════════════════════════════════════════════════════════════
    # Step 2: 初始化 Mailbox
    # ═══════════════════════════════════════════════════════════════
    step_header(2, "初始化 Mailbox")

    from tools.mailbox import init_mailbox, get_mailbox
    mailbox = init_mailbox(worktree_dir)
    mailbox.register_agent("main")
    print(f"  mailbox 目录: {mailbox.mailbox_dir}")
    print(f"  已注册: {mailbox.list_agents()}")

    # ═══════════════════════════════════════════════════════════════
    # Step 3: Lead 投放任务到 .tasks/
    # ═══════════════════════════════════════════════════════════════
    step_header(3, "Lead 投放修复任务到 .tasks/")

    from tasks.task_list import TaskList
    tl = TaskList(worktree_dir)

    t1 = tl.create_task(
        subject="Fix API_KEY in config.py",
        description="Change sk-test-broken to sk-live in config.py",
    )
    t2 = tl.create_task(
        subject="Add login validation in src/auth.py",
        description="Add input validation to login function",
    )
    t3 = tl.create_task(
        subject="Update SMTP config in src/email.py",
        description="Change SMTP port from 25 to 587",
    )

    for t in [t1, t2, t3]:
        print(f"  [{t.status}] {t.id}: {t.subject}")
    print(f"  .tasks/ 目录: {sorted(os.listdir(tl.tasks_dir))}")

    # ═══════════════════════════════════════════════════════════════
    # Step 4: Worker-1 进入 autonomous 模式，自主抢任务
    # ═══════════════════════════════════════════════════════════════
    step_header(4, "Worker-001 进入 autonomous 模式，自主抢任务")

    worker1 = "worker-001"
    mailbox.register_agent(worker1)

    from tools.task_list_tool import TaskListTool
    from tools.task_update_tool import TaskUpdateTool
    from tools.base import ToolUseContext

    ctx1 = ToolUseContext(working_dir=worktree_dir)
    ctx1.extra["agent_name"] = worker1

    list_tool = TaskListTool(project_dir=worktree_dir)
    update_tool = TaskUpdateTool(project_dir=worktree_dir)

    result = await list_tool.call({"filter": "available"}, ctx1)
    print(f"  Worker-001 扫描可用任务:")
    for line in result.content.split("\n"):
        if line.strip():
            print(f"    {line}")

    # Worker-001 抢占 t1
    result = await update_tool.call({"task_id": t1.id, "action": "claim"}, ctx1)
    print(f"  Worker-001 claim: {result.content.split(chr(10))[0]}")

    # 修复 config.py
    config_path = os.path.join(worktree_dir, "config.py")
    with open(config_path, "r") as f:
        before = f.read()
    with open(config_path, "w") as f:
        f.write(before.replace("sk-test-broken", "sk-live"))
    print(f"  Worker-001 修复: config.py API_KEY -> sk-live")

    await update_tool.call({"task_id": t1.id, "action": "complete"}, ctx1)
    print(f"  Worker-001 完成 t1")

    # ═══════════════════════════════════════════════════════════════
    # Step 5: Worker-2 进入，抢任务，发消息协作
    # ═══════════════════════════════════════════════════════════════
    step_header(5, "Worker-002 进入，抢任务，发消息协作")

    worker2 = "worker-002"
    mailbox.register_agent(worker2)

    ctx2 = ToolUseContext(working_dir=worktree_dir)
    ctx2.extra["agent_name"] = worker2

    result = await list_tool.call({"filter": "available"}, ctx2)
    print(f"  Worker-002 扫描可用任务:")
    for line in result.content.split("\n"):
        if line.strip():
            print(f"    {line}")

    # 抢占 t2
    result = await update_tool.call({"task_id": t2.id, "action": "claim"}, ctx2)
    print(f"  Worker-002 claim: {result.content.split(chr(10))[0]}")

    # 试抢 t1（已被完成）-> 失败
    result = await update_tool.call({"task_id": t1.id, "action": "claim"}, ctx2)
    print(f"  Worker-002 抢已完成的 t1: {result.content.split(chr(10))[0]}")

    # 修复 auth.py
    auth_path = os.path.join(worktree_dir, "src", "auth.py")
    with open(auth_path, "r") as f:
        before = f.read()
    with open(auth_path, "w") as f:
        f.write(before.replace(
            "def login(user, pwd):\n    return check_creds(user, pwd)",
            "def login(user, pwd):\n    if not user or not pwd: raise ValueError('invalid')\n    return check_creds(user, pwd)"
        ))
    print(f"  Worker-002 修复: auth.py 加了输入验证")

    await update_tool.call({"task_id": t2.id, "action": "complete"}, ctx2)

    # Worker-002 给 Worker-001 发消息
    mailbox.send(
        sender=worker2, recipient=worker1,
        msg_type="message",
        content="auth.py 修复完成，加了输入验证。config.py 你那边改好了吗？",
        summary="auth.py done",
    )
    print(f"  Worker-002 -> Worker-001: 'auth.py done, config.py?'")

    # Worker-001 drain inbox 读消息
    worker1_inbox = mailbox.drain(worker1)
    for msg in worker1_inbox:
        print(f"  Worker-001 收到: [{msg.msg_type}] from {msg.sender}: {msg.summary}")

    # Worker-001 回复
    mailbox.send(
        sender=worker1, recipient=worker2,
        msg_type="message",
        content="config.py 早就改好了，API_KEY 已换成 sk-live",
        summary="config.py done",
    )
    print(f"  Worker-001 -> Worker-002: 'config.py done'")

    # Worker-002 drain 读回复
    worker2_inbox = mailbox.drain(worker2)
    for msg in worker2_inbox:
        print(f"  Worker-002 收到: [{msg.msg_type}] from {msg.sender}: {msg.summary}")

    # ═══════════════════════════════════════════════════════════════
    # Step 6: 最后一个任务 + idle -> shutdown
    # ═══════════════════════════════════════════════════════════════
    step_header(6, "Worker-001 抢最后任务 -> idle -> shutdown")

    result = await list_tool.call({"filter": "available"}, ctx1)
    print(f"  Worker-001 扫描可用任务:")
    for line in result.content.split("\n"):
        if line.strip():
            print(f"    {line}")

    result = await update_tool.call({"task_id": t3.id, "action": "claim"}, ctx1)
    print(f"  Worker-001 claim: {result.content.split(chr(10))[0]}")

    email_path = os.path.join(worktree_dir, "src", "email.py")
    with open(email_path, "r") as f:
        before = f.read()
    with open(email_path, "w") as f:
        f.write(before.replace("SMTP_PORT = 25", "SMTP_PORT = 587"))
    print(f"  Worker-001 修复: email.py SMTP_PORT 25 -> 587")

    await update_tool.call({"task_id": t3.id, "action": "complete"}, ctx1)

    # 再次扫描 -> 无任务 -> idle -> shutdown
    result = await list_tool.call({"filter": "available"}, ctx1)
    remaining = [l for l in result.content.split("\n") if "[pending]" in l]
    if not remaining:
        print(f"  Worker-001 扫描: 无可用任务 -> idle -> 连续 3 轮无任务 -> SHUTDOWN")

    result = await list_tool.call({"filter": "available"}, ctx2)
    remaining = [l for l in result.content.split("\n") if "[pending]" in l]
    if not remaining:
        print(f"  Worker-002 扫描: 无可用任务 -> SHUTDOWN")

    # ═══════════════════════════════════════════════════════════════
    # Step 7: Lead 发送 shutdown 协议（消息保留在 inbox，不 drain）
    # ═══════════════════════════════════════════════════════════════
    step_header(7, "Lead 发送 shutdown 协议")

    from tools.mailbox import create_shutdown_request

    r1 = create_shutdown_request("main", worker1, "All tasks done, please shutdown")
    r2 = create_shutdown_request("main", worker2, "All tasks done, please shutdown")
    print(f"  Lead -> worker-001: shutdown_request (request_id={r1['request_id']})")
    print(f"  Lead -> worker-002: shutdown_request (request_id={r2['request_id']})")

    print(f"  RequestStore 当前状态:")
    for rid, req in mailbox._requests.items():
        print(f"    {rid}: [{req.status}] {req.sender} -> {req.recipient}")

    # ═══════════════════════════════════════════════════════════════
    # 展示生成的文件（不清理，直接读磁盘）
    # ═══════════════════════════════════════════════════════════════
    step_header(None, "生成的文件")

    # 运行时数据都在 worktree 里
    mailbox_dir = mailbox.mailbox_dir
    tasks_dir = tl.tasks_dir

    print(f"\n  worktree: {worktree_dir}")
    for root, dirs, files in os.walk(worktree_dir):
        for f in sorted(files):
            rel = os.path.relpath(os.path.join(root, f), worktree_dir)
            if rel.startswith((".git", "__pycache__")):
                continue
            print(f"    {rel}")

    print(f"\n  mailbox: {mailbox_dir}")
    for fname in sorted(os.listdir(mailbox_dir)):
        fp = os.path.join(mailbox_dir, fname)
        size = os.path.getsize(fp)
        print(f"    {fname} ({size} bytes)")

    print(f"\n  tasks: {tasks_dir}")
    for fname in sorted(os.listdir(tasks_dir)):
        print(f"    {fname}")

    # 展示每个 inbox 文件的内容
    print(f"\n  ── inbox 文件内容 ──")
    for fname in ["main.jsonl", "worker-001.jsonl", "worker-002.jsonl"]:
        fp = os.path.join(mailbox_dir, fname)
        if os.path.isfile(fp) and os.path.getsize(fp) > 0:
            print(f"\n  {fname}:")
            with open(fp, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        msg = json.loads(line)
                        print(f"    [{msg['msg_type']}] {msg['sender']} -> {msg['recipient']}")
                        if msg['msg_type'] != 'message':
                            print(f"      request_id={msg['request_id']}")
                        print(f"      {msg['content'][:80]}")

    # 展示 requests.json
    print(f"\n  ── requests.json ──")
    with open(os.path.join(mailbox_dir, "requests.json"), "r", encoding="utf-8") as f:
        print(f"    {f.read()}")

    # 展示修复后的文件
    print(f"\n  ── worktree 修复后的文件 ──")
    for fname in ["config.py", "src/auth.py", "src/email.py"]:
        fp = os.path.join(worktree_dir, fname.replace("/", os.sep))
        if os.path.isfile(fp):
            with open(fp, "r", encoding="utf-8") as f:
                print(f"    {fname}: {f.read().strip()[:100]}")

    print()
    print("=" * 60)
    print("  Demo 完成！所有文件已保留，可手动查看。")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(demo())
