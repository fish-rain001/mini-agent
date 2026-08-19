"""
VerifyPlanExecutionTool —— 原创设计

cc-haha-main 中此工具由 CLAUDE_CODE_VERIFY_PLAN 环境变量控制（ant-internal stub）。
在 mini-agent 中设计为验证 EnterPlanMode → ExitPlanMode 之后计划的执行情况。

功能:
  - 读取 plan 文件，解析预期文件变更清单
  - 通过 git diff 获取实际变更
  - 逐文件对比，生成验证报告
"""

import os
import re
from tools.base import Tool, ToolResult


# ---- Plan 文件目录 ----

_PLANS_DIR = ".claude/plans"


def _find_latest_plan(working_dir: str) -> str:
    """找到最新的 plan 文件"""
    plans_dir = os.path.join(working_dir, _PLANS_DIR)
    if not os.path.isdir(plans_dir):
        return ""

    plan_files = []
    for f in os.listdir(plans_dir):
        if f.endswith(".md"):
            path = os.path.join(plans_dir, f)
            plan_files.append((os.path.getmtime(path), path))

    plan_files.sort(reverse=True)
    return plan_files[0][1] if plan_files else ""


def _parse_plan_files(plan_content: str) -> list:
    """
    从 plan 文件中解析预期的文件变更。

    识别模式:
      - `[file.py](file.py)` — markdown 链接
      - `file.py:42` — file:line 引用
      - `**/file.py**` — 粗体文件名
    """
    files = set()

    # Markdown 链接: [name](path)
    for match in re.finditer(r'\[([^\]]+)\]\(([^)]+)\)', plan_content):
        path = match.group(2)
        if '.' in os.path.basename(path) and not path.startswith(('http://', 'https://')):
            files.add(path)

    # file:line 引用
    for match in re.finditer(r'`?([\w./-]+\.[\w]+)(?::\d+(?:-\d+)?)?`?', plan_content):
        path = match.group(1)
        if os.path.sep in path or '/' in path:
            files.add(path)

    return sorted(files)


async def _get_git_diff(working_dir: str) -> dict:
    """获取 git diff 信息"""
    import asyncio

    # git diff --stat
    proc = await asyncio.create_subprocess_exec(
        "git", "diff", "--stat", "HEAD",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=working_dir,
    )
    stdout, _ = await proc.communicate()
    diff_text = stdout.decode("utf-8", errors="replace").strip()

    # 解析变更文件
    changed_files = {}
    for line in diff_text.split("\n"):
        line = line.strip()
        if not line or "|" not in line:
            continue
        parts = line.split("|")
        if len(parts) >= 2:
            file_path = parts[0].strip()
            changes = parts[1].strip()
            changed_files[file_path] = changes

    return {
        "diff_text": diff_text,
        "changed_files": changed_files,
    }


class VerifyPlanExecutionTool(Tool):
    """
    计划执行验证工具。

    验证 EnterPlanMode → ExitPlanMode 之后计划的执行情况。
    对比 plan 文件中的预期变更与 git diff 的实际变更。
    对应 cc-haha-main 中 CLAUDE_CODE_VERIFY_PLAN 环境变量控制的工具。
    """
    name = "VerifyPlanExecution"
    description = (
        "Verify that a plan (from EnterPlanMode/ExitPlanMode) was executed correctly. "
        "Compares the expected file changes listed in the plan against git diff. "
        "Reports on completed, incomplete, and unexpected changes."
    )
    search_hint = "verify plan execution against git diff"

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "plan_file": {
                    "type": "string",
                    "description": (
                        "Path to the plan file. If not specified, "
                        "the latest plan in .claude/plans/ is used."
                    ),
                },
                "strict": {
                    "type": "boolean",
                    "description": (
                        "Strict mode: extra file changes (not in the plan) "
                        "are also flagged as failures."
                    ),
                    "default": False,
                },
            },
        }

    def is_read_only(self, input_data: dict) -> bool:
        return True

    def is_concurrency_safe(self, input_data: dict) -> bool:
        return True

    async def call(self, input_data: dict, context) -> ToolResult:
        working_dir = getattr(context, 'working_dir', os.getcwd())
        strict = input_data.get("strict", False)

        # 1. 定位 plan 文件
        plan_file = input_data.get("plan_file", "")
        if not plan_file:
            plan_file = _find_latest_plan(working_dir)
        if not plan_file or not os.path.isfile(plan_file):
            return ToolResult(
                content=(
                    "No plan file found. "
                    "Specify one with plan_file parameter, or create one with EnterPlanMode/ExitPlanMode."
                ),
                is_error=True,
            )

        # 2. 解析 plan 中的预期文件
        try:
            with open(plan_file, "r", encoding="utf-8") as f:
                plan_content = f.read()
        except Exception as e:
            return ToolResult(
                content=f"Error reading plan file: {e}",
                is_error=True,
            )

        expected_files = _parse_plan_files(plan_content)

        # 3. 获取实际 git diff
        try:
            diff_info = await _get_git_diff(working_dir)
        except Exception as e:
            return ToolResult(
                content=f"Error getting git diff: {e}\n\n"
                        "Make sure the project is a git repository with committed changes to verify.",
                is_error=True,
            )

        actual_files = diff_info["changed_files"]

        # 4. 对比
        completed = []
        incomplete = []
        unexpected = []

        for f in expected_files:
            basename = os.path.basename(f)
            # 匹配（按 basename 或完整路径）
            matched = None
            for actual in actual_files:
                if basename in actual or f in actual or actual.endswith(f):
                    matched = actual
                    break

            if matched:
                completed.append({"expected": f, "actual": matched, "changes": actual_files[matched]})
                del actual_files[matched]
            else:
                incomplete.append(f)

        # 剩余的是意外修改
        unexpected = list(actual_files.items())

        # 5. 报告
        lines = [
            f"# Plan Verification Report",
            f"",
            f"**Plan file:** `{plan_file}`",
            f"**Expected files:** {len(expected_files)}",
            f"**Mode:** {'Strict' if strict else 'Standard'}",
            f"",
        ]

        if completed:
            lines.append("## ✅ Completed")
            for item in completed:
                lines.append(f"- {item['expected']} → `{item['actual']}` ({item['changes']})")
            lines.append("")

        if incomplete:
            lines.append("## ⚠️ Incomplete")
            for f in incomplete:
                lines.append(f"- {f} — not found in git diff")
            lines.append("")

        if unexpected:
            if strict:
                lines.append("## ❌ Unexpected Changes (strict mode)")
            else:
                lines.append("## ℹ️ Additional Changes")
            for f, changes in unexpected:
                lines.append(f"- `{f}` ({changes})")
            lines.append("")

        # 总结
        total_issues = len(incomplete)
        if strict:
            total_issues += len(unexpected)

        if total_issues == 0:
            lines.append("**Result: All planned changes verified.** ✅")
        elif not strict:
            lines.append(f"**Result: {len(incomplete)} incomplete item(s). Review needed.** ⚠️")
        else:
            lines.append(f"**Result: {total_issues} issue(s) found. Review needed.** ❌")

        return ToolResult(content="\n".join(lines))
