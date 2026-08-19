"""
Git Worktree 工具函数 —— 1:1 复刻 cc-haha-main src/utils/worktree.ts

提供:
  - create_worktree_for_session(): 为 session 创建隔离的 git worktree
  - get_current_worktree_session(): 获取当前 session 的 worktree 信息
  - cleanup_worktree(): 删除 worktree 目录和分支
  - keep_worktree(): 保留 worktree 并退出
  - validate_worktree_slug(): 验证 worktree 名称
"""

import asyncio
import os
import random
import re
import string
from dataclasses import dataclass, field
from typing import Optional


# ---- 常量（对应 worktree.ts 的常量） ----

_WORKTREE_DIR = ".claude/worktrees"

# 对应 validateWorktreeSlug 的规则
_SLUG_RE = re.compile(r'^[a-zA-Z0-9._-]+(?:/[a-zA-Z0-9._-]+)*$')
_SLUG_MAX_LEN = 64


# ---- 类型（对应 worktree.ts 的 WorktreeSession） ----

@dataclass
class WorktreeSession:
    """对应 createWorktreeForSession 返回的 WorktreeSession"""
    session_id: str
    worktree_path: str
    worktree_branch: str = ""
    original_cwd: str = ""
    original_head_commit: str = ""
    tmux_session_name: str = ""


# 模块级状态（对应 cc-haha 的 module-level state）
_current_worktree_session: Optional[WorktreeSession] = None


def get_current_worktree_session() -> Optional[WorktreeSession]:
    """对应 getCurrentWorktreeSession()"""
    return _current_worktree_session


def save_worktree_state(session: Optional[WorktreeSession]) -> None:
    """对应 saveWorktreeState()"""
    global _current_worktree_session
    _current_worktree_session = session


def validate_worktree_slug(slug: str) -> None:
    """
    对应 validateWorktreeSlug()

    每个 "/" 分隔的段只能包含字母、数字、点、下划线、破折号；最大 64 字符。
    """
    if not slug:
        raise ValueError("Worktree name is required")
    if len(slug) > _SLUG_MAX_LEN:
        raise ValueError(f"Worktree name must be at most {_SLUG_MAX_LEN} characters")
    for segment in slug.split("/"):
        if not segment:
            raise ValueError("Worktree name segment cannot be empty")
        if not re.match(r'^[a-zA-Z0-9._-]+$', segment):
            raise ValueError(
                f"Worktree name segment '{segment}' contains invalid characters. "
                "Only letters, digits, dots, underscores, and dashes are allowed."
            )


def _generate_random_slug() -> str:
    """生成随机 worktree 名称 —— 对应 cc-haha 的 getPlanSlug() 回退"""
    chars = string.ascii_lowercase + string.digits
    return ''.join(random.choices(chars, k=10))


async def _run_git(args: list, cwd: str = ".") -> tuple:
    """运行 git 命令，返回 (returncode, stdout, stderr)"""
    proc = await asyncio.create_subprocess_exec(
        "git", *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=cwd,
    )
    stdout, stderr = await proc.communicate()
    return (
        proc.returncode or 0,
        stdout.decode("utf-8", errors="replace").strip(),
        stderr.decode("utf-8", errors="replace").strip(),
    )


def _find_canonical_git_root(cwd: str) -> Optional[str]:
    """
    对应 findCanonicalGitRoot() —— 找到主仓库根目录。
    从 worktree 内部也能找到主仓库。
    """
    current = os.path.abspath(cwd)
    while True:
        git_dir = os.path.join(current, ".git")
        if os.path.isfile(git_dir):
            # .git 是文件 → 这是 worktree，读 gitdir 指向
            try:
                with open(git_dir, "r") as f:
                    content = f.read().strip()
                # gitdir: /path/to/main/.git/worktrees/name
                # 提取主仓库路径
                match = re.search(r'gitdir:\s*(.+)', content)
                if match:
                    gitdir = match.group(1).strip()
                    # 去掉 .git/worktrees/xxx → .git
                    main_git = gitdir.replace("/.git/", "/.git").split("/.git/")[0]
                    if os.path.isdir(main_git):
                        return main_git
            except Exception:
                pass
        elif os.path.isdir(git_dir):
            return current

        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent

    return None


async def create_worktree_for_session(session_id: str, slug: str) -> WorktreeSession:
    """
    对应 createWorktreeForSession()

    在 .claude/worktrees/ 下创建 git worktree，
    切换到新分支，返回 WorktreeSession。
    """
    validate_worktree_slug(slug)

    cwd = os.getcwd()
    original_cwd = cwd

    # 找主仓库根目录
    main_root = _find_canonical_git_root(cwd) or cwd
    os.chdir(main_root)

    worktree_dir = os.path.join(main_root, _WORKTREE_DIR)
    os.makedirs(worktree_dir, exist_ok=True)

    worktree_path = os.path.join(worktree_dir, slug)

    # 检查是否已存在
    if os.path.exists(worktree_path):
        # 生成带后缀的唯一名称
        suffix = _generate_random_slug()[:6]
        slug = f"{slug}-{suffix}"
        worktree_path = os.path.join(worktree_dir, slug)

    # 获取当前分支名作为 worktree 分支名
    rc, current_branch, _ = await _run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=main_root)
    base_branch = current_branch if rc == 0 else "main"

    worktree_branch = f"worktree/{slug}"

    # 获取原始 HEAD commit（用于 ExitWorktree 安全检查）
    rc, original_head, _ = await _run_git(["rev-parse", "HEAD"], cwd=main_root)

    # 创建 worktree
    rc, stdout, stderr = await _run_git(
        ["worktree", "add", "-b", worktree_branch, worktree_path, base_branch],
        cwd=main_root,
    )

    if rc != 0:
        raise RuntimeError(f"Failed to create worktree: {stderr}")

    os.chdir(worktree_path)

    session = WorktreeSession(
        session_id=session_id,
        worktree_path=worktree_path,
        worktree_branch=worktree_branch,
        original_cwd=original_cwd,
        original_head_commit=original_head,
    )

    save_worktree_state(session)
    return session


async def keep_worktree() -> None:
    """
    对应 keepWorktree() —— 保留 worktree 在磁盘上。
    仅清除 session 状态，不删除任何文件。
    """
    global _current_worktree_session
    session = _current_worktree_session
    if session and session.original_cwd:
        os.chdir(session.original_cwd)
    _current_worktree_session = None


async def cleanup_worktree() -> None:
    """
    对应 cleanupWorktree() —— 删除 worktree 目录和分支。
    """
    global _current_worktree_session
    session = _current_worktree_session
    if not session:
        return

    # 找到主仓库根目录
    main_root = _find_canonical_git_root(session.worktree_path)
    if not main_root:
        main_root = os.path.dirname(session.worktree_path)

    # 切换到原始目录（必须先切换，因为不能删除当前目录）
    if session.original_cwd:
        os.chdir(session.original_cwd)

    # 删除 worktree
    await _run_git(
        ["worktree", "remove", "--force", session.worktree_path],
        cwd=main_root,
    )

    # 删除分支
    await _run_git(
        ["branch", "-D", session.worktree_branch],
        cwd=main_root,
    )

    _current_worktree_session = None


async def count_worktree_changes(worktree_path: str, original_head_commit: str) -> Optional[dict]:
    """
    对应 countWorktreeChanges() —— 统计 worktree 中的未提交变更。
    返回 None 表示无法确定状态（fail-closed）。
    返回 {"changed_files": int, "commits": int}
    """
    # git status --porcelain
    rc, stdout, _ = await _run_git(
        ["status", "--porcelain"],
        cwd=worktree_path,
    )
    if rc != 0:
        return None

    changed_files = len([l for l in stdout.split("\n") if l.strip()])

    if not original_head_commit:
        return None  # 无法计算 commits

    # git rev-list --count
    rc, stdout, _ = await _run_git(
        ["rev-list", "--count", f"{original_head_commit}..HEAD"],
        cwd=worktree_path,
    )
    if rc != 0:
        return None

    commits = int(stdout.strip() or "0")
    return {"changed_files": changed_files, "commits": commits}
