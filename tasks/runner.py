"""Task 执行器 —— 后台运行 shell 命令，输出写磁盘文件。"""

import asyncio
import sys
from typing import Optional

from .types import TaskState, TaskType
from .store import TaskStore
from .disk_output import get_task_output_path, ensure_output_file


class TaskRunner:
    """使用 asyncio.create_subprocess_shell 后台运行命令，stdout/stderr 写入磁盘文件。"""

    def __init__(self, task_store: TaskStore):
        self.store = task_store
        self._running: dict[str, asyncio.subprocess.Process] = {}
        self._abort_events: dict[str, asyncio.Event] = {}

    # ---- 对应 LocalShellTask spawn ----

    async def run_bash(
        self,
        task: TaskState,
        command: str,
        cwd: str = ".",
        timeout_s: float = 300,
    ):
        """
        后台执行 bash 命令 —— 对应 LocalShellTask 的 spawn。

        输出写入磁盘文件（对应 getTaskOutputPath / tailFile 模式）。
        """
        # 对应 createTaskStateBase() + registerTask()
        task.mark_running()
        abort = asyncio.Event()
        self._abort_events[task.id] = abort

        output_path = ensure_output_file(task.id)
        task.extra = {"output_file": output_path}

        try:
            with open(output_path, "w", encoding="utf-8") as out_f:
                proc = await asyncio.create_subprocess_shell(
                    command,
                    stdout=out_f,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=cwd,
                )
                self._running[task.id] = proc

                # 读取 stderr（也是写入磁盘）
                async def drain_stderr():
                    while True:
                        line = await proc.stderr.readline()
                        if not line:
                            break
                        text = line.decode(sys.getdefaultencoding(), errors="replace")
                        out_f.write(f"[stderr] {text}")
                        out_f.flush()
                        task.append_output(f"[stderr] {text}")

                stderr_task = asyncio.create_task(drain_stderr())

                # 等待进程结束或中止
                done, pending = await asyncio.wait(
                    [asyncio.create_task(proc.wait()), asyncio.create_task(abort.wait())],
                    return_when=asyncio.FIRST_COMPLETED,
                )

                if abort.is_set():
                    # 对应 killTask()
                    proc.kill()
                    task.mark_killed()
                    return

                await stderr_task
                exit_code = await proc.wait()

                if exit_code == 0:
                    task.mark_completed(exit_code)
                else:
                    task.mark_failed(exit_code)

        except Exception as e:
            task.output += f"\n[Error: {e}]"
            task.mark_failed()
        finally:
            self._abort_events.pop(task.id, None)
            self._running.pop(task.id, None)

    # ---- 对应 backgroundAgentTask / LocalAgentTask ----

    async def run_agent(
        self,
        task: TaskState,
        user_message: str,
        config,          # Config
        tool_registry,   # ToolRegistry
        system_prompt: str = "",
        agent_name: str = "main",
    ):
        """
        后台执行 agent 子任务 —— 对应 LocalAgentTask。

        system_prompt / agent_name 由 AgentTool 传入：前者是 .claude/agents/*.md
        的定义，后者用于把子 agent 注册进 mailbox（队友之间能互发消息）。
        """
        task.mark_running()
        abort = asyncio.Event()
        self._abort_events[task.id] = abort

        # 输出也写磁盘
        output_path = ensure_output_file(task.id)
        task.extra = {"output_file": output_path}

        try:
            from agent.loop import AgentLoop

            loop = AgentLoop(config, tool_registry)

            with open(output_path, "w", encoding="utf-8") as out_f:
                async for chunk in loop.run(
                    user_message,
                    system_prompt=system_prompt or None,
                    agent_name=agent_name,
                ):
                    if abort.is_set():
                        task.mark_killed()
                        return
                    out_f.write(chunk)
                    out_f.flush()
                    task.append_output(chunk)

            task.mark_completed()

        except Exception as e:
            task.output += f"\n[Agent error: {e}]"
            task.mark_failed()
        finally:
            self._abort_events.pop(task.id, None)

    # ---- 对应 Task.spawn 入口 ----

    def launch(
        self,
        task: TaskState,
        command: str = "",
        user_message: str = "",
        config=None,
        tool_registry=None,
        cwd: str = ".",
        timeout_s: float = 300,
        system_prompt: str = "",
        agent_name: str = "main",
    ):
        """
        启动后台任务 —— 对应 Task.spawn。

        根据 task.type 路由到 run_bash 或 run_agent。
        """
        if task.type == "local_bash":
            coro = self.run_bash(task, command, cwd, timeout_s)
        elif task.type == "local_agent":
            coro = self.run_agent(
                task, user_message, config, tool_registry,
                system_prompt=system_prompt, agent_name=agent_name,
            )
        else:
            raise ValueError(f"Unknown task type: {task.type}")

        return asyncio.create_task(coro)

    # ---- 对应 killTask() ----

    def stop(self, task_id: str):
        """中止运行中的任务 —— 对应 killTask()"""
        task = self.store.get(task_id)
        if task is None or task.is_terminal():
            return

        # 设置 abort event
        abort = self._abort_events.get(task_id)
        if abort:
            abort.set()

        # 直接 kill 进程
        proc = self._running.get(task_id)
        if proc:
            try:
                proc.kill()
            except Exception:
                pass

    def is_running(self, task_id: str) -> bool:
        return task_id in self._running

    # ---- 对应 getTaskOutputPath + tailFile ----

    def get_output_file(self, task_id: str) -> Optional[str]:
        """获取任务输出文件路径 —— 对应 getTaskOutputPath()"""
        task = self.store.get(task_id)
        if task and task.extra:
            return task.extra.get("output_file")
        return get_task_output_path(task_id)

    def read_output_file(self, task_id: str, max_chars: int = 5000) -> str:
        """读取输出文件内容"""
        from .disk_output import get_task_output
        return get_task_output(task_id, max_chars)
