"""Grep 内容搜索工具"""

import os
import re
from typing import Optional

from .base import Tool, ToolResult


class GrepTool(Tool):
    name = "Grep"
    description = "Content search using regex patterns. Search specific text (in the pattern parameter) under a specific directory."
    search_hint = "regex text search find in files"

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "The regular expression pattern to search for",
                },
                "path": {
                    "type": "string",
                    "description": "Directory or file to search in (defaults to working dir)",
                },
                "glob": {
                    "type": "string",
                    "description": "File pattern filter, e.g. '*.py' or '*.{ts,tsx}'",
                },
                "-i": {
                    "type": "boolean",
                    "description": "Case insensitive search",
                },
                "output_mode": {
                    "type": "string",
                    "enum": ["content", "files_with_matches", "count"],
                    "description": "Output mode: content shows matching lines, files_with_matches shows file paths, count shows match counts",
                },
            },
            "required": ["pattern"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return True

    def is_concurrency_safe(self, input_data: dict) -> bool:
        return True  # 只读搜索，并发安全

    async def call(self, input_data: dict, context) -> ToolResult:
        pattern = input_data["pattern"]
        search_path = input_data.get("path", context.working_dir)
        file_glob = input_data.get("glob")
        ignore_case = input_data.get("-i", False)
        output_mode = input_data.get("output_mode", "content")

        if not os.path.isabs(search_path):
            search_path = os.path.join(context.working_dir, search_path)

        try:
            flags = re.IGNORECASE if ignore_case else 0
            try:
                regex = re.compile(pattern, flags)
            except re.error as e:
                return ToolResult(
                    content=f"Invalid regex pattern: {e}",
                    is_error=True,
                )

            results: list[str] = []
            matches_count = 0
            max_results = 250

            if os.path.isfile(search_path):
                files = [search_path]
            else:
                files = self._gather_files(search_path, file_glob)

            for filepath in files:
                if matches_count >= max_results:
                    break
                try:
                    with open(filepath, "r", encoding="utf-8", errors="replace") as f:
                        for line_num, line in enumerate(f, 1):
                            if regex.search(line):
                                matches_count += 1
                                if output_mode == "files_with_matches":
                                    results.append(filepath)
                                    break
                                elif output_mode == "count":
                                    continue
                                else:
                                    results.append(
                                        f"{filepath}:{line_num}: {line.rstrip()}"
                                    )
                                if len(results) >= max_results:
                                    break
                except (UnicodeDecodeError, PermissionError):
                    continue

            if output_mode == "count":
                return ToolResult(content=f"{matches_count} matches")

            if not results:
                return ToolResult(content="No matches found.")

            content = "\n".join(results[:max_results])
            if matches_count > max_results:
                content += f"\n... (truncated from {matches_count} total matches)"

            return ToolResult(content=content)

        except Exception as e:
            return ToolResult(
                content=f"Grep error: {str(e)}",
                is_error=True,
            )

    def _gather_files(self, root: str, file_glob: Optional[str]) -> list[str]:
        """收集要搜索的文件"""
        files = []
        exclude_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".next"}

        for dirpath, dirnames, filenames in os.walk(root):
            # 跳过排除的目录
            dirnames[:] = [d for d in dirnames if d not in exclude_dirs and not d.startswith(".")]

            for fname in filenames:
                if file_glob:
                    # 简单的 glob 匹配
                    if not self._simple_glob_match(fname, file_glob):
                        continue
                files.append(os.path.join(dirpath, fname))

        return files

    def _simple_glob_match(self, filename: str, pattern: str) -> bool:
        """简易 glob 匹配（避免引入 fnmatch 复杂性）"""
        # 支持 *.{ts,tsx} 这类大括号扩展
        if "{" in pattern and "}" in pattern:
            # 提取大括号内的选项
            import re as _re
            expanded = _re.sub(
                r'\{([^}]+)\}',
                lambda m: '(' + '|'.join(re.escape(o.strip()) for o in m.group(1).split(',')) + ')',
                pattern,
            )
            pattern = expanded

        regex_pattern = re.escape(pattern).replace(r"\*", ".*")
        return bool(re.fullmatch(regex_pattern, filename))

    def get_activity_description(self, input_data: dict) -> Optional[str]:
        pattern = input_data.get("pattern", "")
        return f"Searching for '{pattern}'" if pattern else None
