"""
Git Worktree 工具 —— 1:1 复刻 cc-haha-main

对应源文件:
  - src/tools/EnterWorktreeTool/EnterWorktreeTool.ts
  - src/tools/ExitWorktreeTool/ExitWorktreeTool.ts
"""

from tools.base import Tool, ToolResult


# ================================================================
# EnterWorktreeTool —— 对应 EnterWorktreeTool.ts
# ================================================================

class EnterWorktreeTool(Tool):
    """
    对应 EnterWorktreeTool — 创建隔离的 git worktree 并切换 session 进去。

    源: src/tools/EnterWorktreeTool/EnterWorktreeTool.ts
    """
    name = "EnterWorktree"
    description = (
        "Creates an isolated worktree (via git) and switches the session into it. "
        "Use this tool ONLY when explicitly instructed to work in a worktree — "
        "either by the user directly, or by project instructions (CLAUDE.md / memory)."
    )
    search_hint = "create an isolated git worktree and switch into it"

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": (
                        "Optional name for the worktree. Each \"/\"-separated segment "
                        "may contain only letters, digits, dots, underscores, and dashes; "
                        "max 64 chars total. A random name is generated if not provided."
                    ),
                },
                "path": {
                    "type": "string",
                    "description": (
                        "Path to an existing worktree of the current repository to "
                        "switch into instead of creating a new one. Must appear in "
                        "git worktree list for the current repo. Mutually exclusive with name."
                    ),
                },
            },
        }

    def is_read_only(self, input_data: dict) -> bool:
        return False

    def is_concurrency_safe(self, input_data: dict) -> bool:
        return False

    def is_destructive(self, input_data: dict) -> bool:
        return False

    def user_facing_name(self, input_data: dict = None) -> str:
        return "Creating worktree"

    async def call(self, input_data: dict, context) -> ToolResult:
        """对应 EnterWorktreeTool.call()"""
        from utils.worktree import (
            get_current_worktree_session,
            create_worktree_for_session,
            _generate_random_slug,
            _find_canonical_git_root,
        )
        import os

        # 验证：不在已有 worktree session 中
        if get_current_worktree_session():
            return ToolResult(
                content="Error: Already in a worktree session. Use ExitWorktree to leave first.",
                is_error=True,
            )

        # path 模式：切换到已有 worktree（先检查是否在 git worktree list 中）
        if "path" in input_data and input_data["path"]:
            import asyncio
            target_path = input_data["path"]
            if not os.path.exists(target_path):
                return ToolResult(
                    content=f"Error: Worktree path does not exist: {target_path}",
                    is_error=True,
                )

            cwd = context.working_dir or os.getcwd()
            main_root = _find_canonical_git_root(cwd) or cwd

            # 验证目标路径在 git worktree list 中
            proc = await asyncio.create_subprocess_exec(
                "git", "worktree", "list", "--porcelain",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=main_root,
            )
            stdout, _ = await proc.communicate()
            worktree_paths = []
            for line in stdout.decode("utf-8", errors="replace").split("\n"):
                if line.startswith("worktree "):
                    worktree_paths.append(line[9:])

            if target_path not in worktree_paths:
                return ToolResult(
                    content=f"Error: {target_path} is not a registered worktree of this repository. "
                            "Only paths listed in `git worktree list` are accepted.",
                    is_error=True,
                )

            switch_session_dir(context, target_path)
            return ToolResult(
                content=f"Switched to existing worktree at {target_path}.",
            )

        # name 模式：创建新 worktree
        slug = input_data.get("name") or _generate_random_slug()

        try:
            session = await create_worktree_for_session(
                session_id=getattr(context, "session_id", "unknown"),
                slug=slug,
            )
        except Exception as e:
            return ToolResult(content=f"Error creating worktree: {e}", is_error=True)

        # create_worktree_for_session 内部已经 os.chdir 过去了，但它在工具层之下、
        # 拿不到 context。这里补齐其余三样，否则文件工具还在主目录上操作。
        switch_session_dir(context, session.worktree_path)

        branch_info = f" on branch {session.worktree_branch}" if session.worktree_branch else ""
        return ToolResult(
            content=(
                f"Created worktree at {session.worktree_path}{branch_info}. "
                "The session is now working in the worktree. "
                "Use ExitWorktree to leave mid-session, "
                "or exit the session to be prompted."
            ),
        )


# ================================================================
# ExitWorktreeTool —— 对应 ExitWorktreeTool.ts
# ================================================================

def switch_session_dir(context, new_dir: str) -> None:
    """
    把整个会话切换到 new_dir —— 隔离区切换的唯一入口。

    只 os.chdir 是不够的：工具解析相对路径用的是 context.working_dir，
    不是进程 cwd。只改其中一个，就会出现「Bash 在隔离区、Read/Write 在主目录」
    这种半隔离状态 —— Agent 以为自己在隔离区干活，改动却落在主目录上。

    四样东西必须一起走：
      1. 进程 cwd        —— Bash 子进程继承它
      2. context.working_dir —— 文件工具（Read/Write/Edit/Glob/Grep）解析相对路径的基准
      3. mailbox         —— 模块级单例，得按新目录重建
      4. .tasks / teams  —— 分别读 context.working_dir，跟着 2 一起生效
    """
    import os
    os.chdir(new_dir)
    if context is not None:
        context.working_dir = new_dir
    try:
        from tools.mailbox import init_mailbox
        init_mailbox(new_dir)
    except Exception:
        pass  # mailbox 重建失败不该让切换本身失败


class ExitWorktreeTool(Tool):
    """
    对应 ExitWorktreeTool — 退出 worktree session 并恢复原始工作目录。

    源: src/tools/ExitWorktreeTool/ExitWorktreeTool.ts
    """
    name = "ExitWorktree"
    description = (
        "Exit a worktree session created by EnterWorktree and return the "
        "session to the original working directory."
    )
    search_hint = "exit a worktree session and return to the original directory"

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["keep", "remove"],
                    "description": (
                        "\"keep\" leaves the worktree and branch on disk; "
                        "\"remove\" deletes both."
                    ),
                },
                "discard_changes": {
                    "type": "boolean",
                    "description": (
                        "Required true when action is \"remove\" and the worktree has "
                        "uncommitted files or unmerged commits. The tool will refuse "
                        "and list them otherwise."
                    ),
                },
            },
            "required": ["action"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return False

    def is_concurrency_safe(self, input_data: dict) -> bool:
        return False

    def is_destructive(self, input_data: dict) -> bool:
        return input_data.get("action") == "remove"

    def user_facing_name(self, input_data: dict = None) -> str:
        return "Exiting worktree"

    async def call(self, input_data: dict, context) -> ToolResult:
        """对应 ExitWorktreeTool.call()"""
        import os
        from utils.worktree import (
            get_current_worktree_session,
            save_worktree_state,
            keep_worktree,
            cleanup_worktree,
            count_worktree_changes,
        )

        session = get_current_worktree_session()
        if not session:
            return ToolResult(
                content=(
                    "No-op: there is no active EnterWorktree session to exit. "
                    "This tool only operates on worktrees created by EnterWorktree "
                    "in the current session — it will not touch worktrees created "
                    "manually or in a previous session. No filesystem changes were made."
                ),
                is_error=False,
            )

        action = input_data["action"]

        if action == "remove" and not input_data.get("discard_changes"):
            summary = await count_worktree_changes(
                session.worktree_path,
                session.original_head_commit,
            )
            if summary is None:
                return ToolResult(
                    content=(
                        f"Could not verify worktree state at {session.worktree_path}. "
                        "Refusing to remove without explicit confirmation. "
                        "Re-invoke with discard_changes: true to proceed — or use "
                        'action: "keep" to preserve the worktree.'
                    ),
                    is_error=True,
                )

            changed_files = summary["changed_files"]
            commits = summary["commits"]
            if changed_files > 0 or commits > 0:
                parts = []
                if changed_files > 0:
                    parts.append(
                        f"{changed_files} uncommitted {'file' if changed_files == 1 else 'files'}"
                    )
                if commits > 0:
                    parts.append(
                        f"{commits} {'commit' if commits == 1 else 'commits'} on "
                        f"{session.worktree_branch or 'the worktree branch'}"
                    )
                return ToolResult(
                    content=(
                        f"Worktree has {' and '.join(parts)}. "
                        "Removing will discard this work permanently. "
                        "Confirm with the user, then re-invoke with discard_changes: true — "
                        'or use action: "keep" to preserve the worktree.'
                    ),
                    is_error=True,
                )

        # Re-count at execution time for accurate output
        original_cwd = session.original_cwd
        worktree_path = session.worktree_path
        worktree_branch = session.worktree_branch

        final_summary = await count_worktree_changes(
            worktree_path,
            session.original_head_commit,
        )
        changed_files = final_summary["changed_files"] if final_summary else 0
        commits = final_summary["commits"] if final_summary else 0

        if action == "keep":
            await keep_worktree()
            # keep_worktree/cleanup_worktree 内部已 chdir 回 original_cwd，
            # 这里补齐 context.working_dir + mailbox，保持四样同步
            switch_session_dir(context, original_cwd)

            return ToolResult(
                content=(
                    f"Exited worktree. Your work is preserved at {worktree_path}"
                    f"{' on branch ' + worktree_branch if worktree_branch else ''}. "
                    f"Session is now back in {original_cwd}."
                ),
            )

        # action == "remove"
        await cleanup_worktree()
        save_worktree_state(None)
        switch_session_dir(context, original_cwd)

        discard_parts = []
        if commits > 0:
            discard_parts.append(f"{commits} {'commit' if commits == 1 else 'commits'}")
        if changed_files > 0:
            discard_parts.append(
                f"{changed_files} uncommitted {'file' if changed_files == 1 else 'files'}"
            )
        discard_note = f" Discarded {' and '.join(discard_parts)}." if discard_parts else ""

        return ToolResult(
            content=(
                f"Exited and removed worktree at {worktree_path}.{discard_note} "
                f"Session is now back in {original_cwd}."
            ),
        )
