"""
Multi-Agent + Worktree 演示 —— 模拟真实的团队协作修复 bug 流程。

不需要 LLM API，直接调用各个模块，生成所有配置文件。
运行完后检查:
  .claude/worktrees/    — worktree 隔离区
  .claude/mailbox/      — Agent 通信 inbox
  .claude/teams/        — 团队配置
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


async def demo():
    # 直接用 mini-agent 项目目录
    project_dir = os.path.dirname(os.path.abspath(__file__))
    print(f"  Project: {project_dir}")
    print()
    print("场景: Lead Agent 发现注册功能有 bug，派两个子 Agent 并行修 bug 和写测试")
    print()

    # ═══════════════════════════════════════════════════════════════
    # Step 1: 初始化 Mailbox
    # ═══════════════════════════════════════════════════════════════
    print("─" * 60)
    print("Step 1: 初始化 Mailbox")
    print("─" * 60)

    from tools.mailbox import init_mailbox, get_mailbox
    mailbox = init_mailbox(project_dir)
    mailbox.register_agent("main")
    print(f"  [OK] mailbox 目录: {mailbox.mailbox_dir}")
    print(f"  [OK] 已注册 agent: {mailbox.list_agents()}")

    # ═══════════════════════════════════════════════════════════════
    # Step 2: 创建 Worktree（隔离工作区）
    # ═══════════════════════════════════════════════════════════════
    print()
    print("─" * 60)
    print("Step 2: 创建 Worktree 隔离区")
    print("─" * 60)

    # Worktree 隔离区（创建目录模拟，实际代码用 git worktree add）
    worktree_dir = os.path.join(project_dir, ".claude", "worktrees", "fix-register-bug")
    os.makedirs(worktree_dir, exist_ok=True)
    print(f"  [OK] worktree 目录: {worktree_dir}")
    print(f"  [OK] 此目录下所有 Agent 操作互不干扰")

    # ═══════════════════════════════════════════════════════════════
    # Step 3: Lead Agent 创建团队
    # ═══════════════════════════════════════════════════════════════
    print()
    print("─" * 60)
    print("Step 3: Lead Agent 创建团队")
    print("─" * 60)

    # 模拟 TeamCreate（现在写项目的 .claude/teams/ 下）
    team_dir = os.path.join(project_dir, ".claude", "teams", "bug-fix-team")
    os.makedirs(team_dir, exist_ok=True)
    import json
    team_config = {
        "team_name": "bug-fix-team",
        "lead_agent": "main",
        "members": ["agent-fixer", "agent-tester"],
        "created_at": "2026-08-11T10:00:00",
    }
    with open(os.path.join(team_dir, "config.json"), "w") as f:
        json.dump(team_config, f, indent=2)
    print(f"  [OK] 团队配置: {team_dir}/config.json")
    print(f"  [OK] 内容: {json.dumps(team_config, indent=4)}")

    # ═══════════════════════════════════════════════════════════════
    # Step 4: Lead Agent 创建子 Agent（fixer）
    # ═══════════════════════════════════════════════════════════════
    print()
    print("─" * 60)
    print("Step 4: Lead Agent spawn 子 Agent: fixer")
    print("─" * 60)

    fixer_id = "agent-fixer-a1b2"
    mailbox.register_agent(fixer_id)
    print(f"  [OK] 已注册: {fixer_id}")
    print(f"  [OK] system_prompt: 从 .claude/agents/code-reviewer.md 加载（harness 控制）")
    print(f"  [OK] user_message: '修复 config.py 的 API_KEY 从 sk-test 改成 sk-live'")
    print(f"  [OK] working_dir: {worktree_dir}（所有操作在隔离区）")

    # ═══════════════════════════════════════════════════════════════
    # Step 5: Lead Agent 创建子 Agent（tester）
    # ═══════════════════════════════════════════════════════════════
    print()
    print("─" * 60)
    print("Step 5: Lead Agent spawn 子 Agent: tester")
    print("─" * 60)

    tester_id = "agent-tester-b3c4"
    mailbox.register_agent(tester_id)
    print(f"  [OK] 已注册: {tester_id}")
    print(f"  [OK] system_prompt: 从 .claude/agents/test-runner.md 加载（harness 控制）")
    print(f"  [OK] user_message: '写一个测试验证 API_KEY 用的是 sk-live 而不是 sk-test'")
    print(f"  [OK] working_dir: {worktree_dir}（和 fixer 共享同一个隔离区）")

    # ═══════════════════════════════════════════════════════════════
    # Step 6: fixer 给 tester 发消息
    # ═══════════════════════════════════════════════════════════════
    print()
    print("─" * 60)
    print("Step 6: fixer 给 tester 发消息")
    print("─" * 60)

    mailbox.send(
        sender=fixer_id,
        recipient=tester_id,
        msg_type="message",
        content="我已经把 API_KEY 改了，你跑一下测试看看通过没",
        summary="API_KEY 已修复，请测试",
    )
    print(f"  [OK] fixer → tester: 'API_KEY 已修复，请测试'")
    print(f"  [OK] 写入: {mailbox._inbox_path(tester_id)}")

    # ═══════════════════════════════════════════════════════════════
    # Step 7: tester 收到消息并回复
    # ═══════════════════════════════════════════════════════════════
    print()
    print("─" * 60)
    print("Step 7: tester drain inbox → 看到消息 → 跑测试 → 回复")
    print("─" * 60)

    # tester 的 AgentLoop 每轮 drain inbox
    tester_inbox = mailbox.drain(tester_id)
    for msg in tester_inbox:
        print(f"  [OK] tester 收到: [{msg.msg_type}] from {msg.sender}")
        print(f"    摘要: {msg.summary}")
        print(f"    内容: {msg.content}")

    # tester 回复
    mailbox.send(
        sender=tester_id,
        recipient=fixer_id,
        msg_type="message",
        content="测试全部通过 [OK]，API_KEY 已经是 sk-live",
        summary="测试通过",
    )
    print(f"  [OK] tester → fixer: '测试全部通过 [OK]'")

    # fixer drain
    fixer_inbox = mailbox.drain(fixer_id)
    for msg in fixer_inbox:
        print(f"  [OK] fixer 收到: [{msg.msg_type}] from {msg.sender}")
        print(f"    内容: {msg.content}")

    # ═══════════════════════════════════════════════════════════════
    # Step 8: Lead 发起 shutdown 协议
    # ═══════════════════════════════════════════════════════════════
    print()
    print("─" * 60)
    print("Step 8: Lead 发起 shutdown 协议")
    print("─" * 60)

    from tools.mailbox import create_shutdown_request, respond_shutdown

    # Lead 请求 fixer 关闭
    result1 = create_shutdown_request("main", fixer_id, "修复完成，请关闭")
    print(f"  [OK] Lead -> fixer: shutdown_request (request_id={result1['request_id']})")

    result2 = create_shutdown_request("main", tester_id, "测试完成，请关闭")
    print(f"  [OK] Lead -> tester: shutdown_request (request_id={result2['request_id']})")

    # 检查 RequestStore
    pending = mailbox.get_pending_requests(fixer_id)
    print(f"  [OK] fixer 待处理请求: {len(pending)} 个")
    for req in pending:
        print(f"    - {req.request_id}: {req.request_type} [{req.status}]")

    # fixer 收到 shutdown_request → 同意
    fixer_inbox = mailbox.drain(fixer_id)
    for msg in fixer_inbox:
        if msg.msg_type == "shutdown_request":
            print(f"  [OK] fixer 收到: [{msg.msg_type}] request_id={msg.request_id}")
            respond_shutdown(fixer_id, msg.request_id, True, "修复已提交，同意关闭")
            print(f"  [OK] fixer -> Lead: shutdown_approved")

    # tester 收到 shutdown_request → 同意
    tester_inbox = mailbox.drain(tester_id)
    for msg in tester_inbox:
        if msg.msg_type == "shutdown_request":
            print(f"  [OK] tester 收到: [{msg.msg_type}] request_id={msg.request_id}")
            respond_shutdown(tester_id, msg.request_id, True, "测试通过，同意关闭")
            print(f"  [OK] tester -> Lead: shutdown_approved")

    # Lead drain 看 shutdown 响应
    lead_inbox = mailbox.drain("main")
    for msg in lead_inbox:
        print(f"  [OK] Lead 收到: [{msg.msg_type}] from {msg.sender} "
              f"(request_id={msg.request_id})")

    # RequestStore 最终状态
    print()
    all_pending = mailbox.get_pending_requests(fixer_id) + mailbox.get_pending_requests(tester_id)
    print(f"  [OK] 剩余待处理请求: {len(all_pending)} 个（应为 0，全部已 resolve）")

    # ═══════════════════════════════════════════════════════════════
    # Step 9: 清理
    # ═══════════════════════════════════════════════════════════════
    print()
    print("─" * 60)
    print("Step 9: TeamDelete 解散团队，ExitWorktree 保留 worktree")
    print("─" * 60)

    # TeamDelete: 清理团队目录
    mailbox.unregister_agent(fixer_id)
    mailbox.unregister_agent(tester_id)
    print(f"  [OK] 已注销: {fixer_id}, {tester_id}")
    print(f"  [OK] 剩余 agent: {mailbox.list_agents()}")
    print(f"  [OK] worktree 保留在: {worktree_dir}")
    print(f"    用户可以 cd 进去看看，没问题就 git merge")

    # ═══════════════════════════════════════════════════════════════
    # 生成的文件清单
    # ═══════════════════════════════════════════════════════════════
    print()
    print("=" * 60)
    print("  生成的文件")
    print("=" * 60)

    def show_dir(path, indent=0):
        if os.path.isdir(path):
            print("  " * indent + f"[DIR] {os.path.basename(path)}/")
            for item in sorted(os.listdir(path)):
                show_dir(os.path.join(path, item), indent + 1)
        else:
            size = os.path.getsize(path)
            print("  " * indent + f"[FILE] {os.path.basename(path)} ({size} bytes)")

    # 项目下的 .claude 目录
    claude_dir = os.path.join(project_dir, ".claude")
    if os.path.isdir(claude_dir):
        show_dir(claude_dir)

    # 项目下的 teams
    teams_dir = os.path.join(project_dir, ".claude", "teams")
    if os.path.isdir(teams_dir):
        print()
        print(f"  [DIR] .claude/teams/")
        show_dir(teams_dir, 1)

    print()
    print("=" * 60)
    print("  Demo 完成！你可以手动查看以上文件。")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(demo())
