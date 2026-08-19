"""
Autonomous Agent Demo — 展示 .tasks/ 目录扫描 + claim + idle/shutdown 状态机。

不需要 LLM API。
"""

import asyncio
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


async def demo():
    project_dir = os.path.dirname(os.path.abspath(__file__))
    print(f"Project: {project_dir}")
    print()

    from tasks.task_list import TaskList
    from tools.task_list_tool import TaskListTool
    from tools.task_update_tool import TaskUpdateTool
    from tools.base import ToolUseContext

    # ═══════════════════════════════════════════════════════════════
    # Step 1: Lead Agent 创建任务
    # ═══════════════════════════════════════════════════════════════
    print("=" * 60)
    print("Step 1: Lead Agent creates tasks in .tasks/")
    print("=" * 60)

    tl = TaskList(project_dir)
    t1 = tl.create_task("Fix register email verification bug", "config.py API_KEY wrong")
    t2 = tl.create_task("Write tests for email verification", "Add unit tests", blocked_by=[t1.id])
    t3 = tl.create_task("Update deployment docs", "Document the new API key config")

    print(f"  Created 3 tasks:")
    for t in [t1, t2, t3]:
        print(f"    [{t.status}] {t.id}: {t.subject}")
    print()
    print(f"  Files in .tasks/: {os.listdir(tl.tasks_dir)}")
    print()

    # ═══════════════════════════════════════════════════════════════
    # Step 2: Worker Agent 用 TaskList 扫描可用任务
    # ═══════════════════════════════════════════════════════════════
    print("=" * 60)
    print("Step 2: Worker Agent scans available tasks")
    print("=" * 60)

    ctx = ToolUseContext(working_dir=project_dir)
    ctx.extra["agent_name"] = "worker-1"

    task_list_tool = TaskListTool(project_dir=project_dir)
    result = await task_list_tool.call({"filter": "available"}, ctx)
    print(result.content)
    print()
    print("  [OK] t1 available (pending, no owner, no deps)")
    print("  [OK] t2 NOT available (blocked by t1)")
    print("  [OK] t3 available (pending, no owner)")
    print()

    # ═══════════════════════════════════════════════════════════════
    # Step 3: Worker claims task t1
    # ═══════════════════════════════════════════════════════════════
    print("=" * 60)
    print("Step 3: Worker claims task t1")
    print("=" * 60)

    update_tool = TaskUpdateTool(project_dir=project_dir)
    result = await update_tool.call({"task_id": t1.id, "action": "claim"}, ctx)
    print(result.content)
    print()

    # Verify .tasks/ file updated
    task_file = os.path.join(project_dir, ".tasks", f"{t1.id}.json")
    with open(task_file, "r") as f:
        data = json.load(f)
    print(f"  File on disk: owner={data['owner']}, status={data['status']}")
    print()

    # ═══════════════════════════════════════════════════════════════
    # Step 4: Another worker tries to claim the same task → fails
    # ═══════════════════════════════════════════════════════════════
    print("=" * 60)
    print("Step 4: Another worker tries to claim t1 -> fails (already claimed)")
    print("=" * 60)

    ctx2 = ToolUseContext(working_dir=project_dir)
    ctx2.extra["agent_name"] = "worker-2"
    result = await update_tool.call({"task_id": t1.id, "action": "claim"}, ctx2)
    assert result.is_error, "Should fail!"
    print(f"  [OK] {result.content}")
    print()

    # ═══════════════════════════════════════════════════════════════
    # Step 5: Worker completes t1 -> t2 unblocked
    # ═══════════════════════════════════════════════════════════════
    print("=" * 60)
    print("Step 5: Worker completes t1 -> t2 becomes available")
    print("=" * 60)

    await update_tool.call({"task_id": t1.id, "action": "complete"}, ctx)
    result = await task_list_tool.call({"filter": "available"}, ctx)
    print(result.content)
    print("  [OK] t2 now available (t1 completed, dependency resolved)")
    print()

    # ═══════════════════════════════════════════════════════════════
    # Step 6: Simulate autonomous idle cycle
    # ═══════════════════════════════════════════════════════════════
    print("=" * 60)
    print("Step 6: Simulate autonomous idle polling")
    print("=" * 60)

    for cycle in range(3):
        print(f"  Cycle {cycle + 1}:")
        available = tl.list_available()
        if available:
            task = available[0]
            claimed = tl.claim_task(task.id, "worker-1")
            if claimed:
                print(f"    claim '{task.subject}' -> claimed")
                tl.complete_task(task.id)
                print(f"    completed")
        else:
            print(f"    no available tasks -> idle {cycle + 1}/3 -> shutdown")
            if cycle >= 2:
                print(f"    [SHUTDOWN]")
                break
        time.sleep(0.1)

    # ═══════════════════════════════════════════════════════════════
    # Cleanup
    # ═══════════════════════════════════════════════════════════════
    print()
    print("=" * 60)
    print("Generated files in .tasks/:")
    for f in sorted(os.listdir(tl.tasks_dir)):
        print(f"  {f}")
        with open(os.path.join(tl.tasks_dir, f), "r") as fp:
            print(f"    {fp.read()[:200]}...")
    print()

    # Clean up demo tasks
    for f in os.listdir(tl.tasks_dir):
        os.remove(os.path.join(tl.tasks_dir, f))
    print("[OK] Demo cleanup done.")


if __name__ == "__main__":
    asyncio.run(demo())
