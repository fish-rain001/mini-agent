"""
CLAUDE.md 加载器 —— 对齐 claudemd.ts getMemoryFiles()（line 790-940）。

加载顺序（优先级从低到高，后者覆盖前者）:
  1. User:    ~/.claude/CLAUDE.md + ~/.claude/rules/*.md
  2. Project: 从根目录向下到 cwd 的每一层:
       - CLAUDE.md
       - .claude/CLAUDE.md
       - .claude/rules/*.md（无条件规则）
  3. Local:   CLAUDE.local.md（每层）
"""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set


# 对应源码 MEMORY_INSTRUCTION_PROMPT（claudemd.ts:89-90）
MEMORY_INSTRUCTION_PROMPT = (
    "Codebase and user instructions are shown below. "
    "Be sure to adhere to these instructions. "
    "IMPORTANT: These instructions OVERRIDE any default behavior "
    "and you MUST follow them exactly as written."
)


@dataclass
class ClaudeMdFile:
    """单个 CLAUDE.md 文件 —— 对应 MemoryFileInfo"""
    path: str                           # 文件路径
    content: str                        # 文件内容
    source_type: str                    # "User" | "Project" | "Local"
    paths: Optional[List[str]] = None   # paths frontmatter（条件规则）
    priority: int = 0                   # 优先级（越大越后加载）


@dataclass
class ConditionalRule:
    """条件规则 —— 对应 conditionalRule MemoryFileInfo"""
    path: str
    content: str
    patterns: List[str]  # paths frontmatter 的模式列表
    source_type: str
    activated: bool = False


class ClaudeMdLoader:
    """
    CLAUDE.md 层级加载器 —— 对应 getMemoryFiles()。

    每次对话启动时调用 load_all()。
    """

    def __init__(self, cwd: str = None):
        self.cwd = cwd or os.getcwd()
        self._loaded: List[ClaudeMdFile] = []
        self._conditional_rules: List[ConditionalRule] = []
        self._activated_rules: Set[str] = set()
        self.user_home = os.path.expanduser("~")

    # ---- 主加载（对应 getMemoryFiles） ----

    def load_all(self) -> List[ClaudeMdFile]:
        """
        对应 getMemoryFiles()（line 790-940）。

        User → Project（root→cwd）→ Local。
        """
        self._loaded = []
        self._conditional_rules = []

        # 1. User: ~/.claude/CLAUDE.md（对应源码 line 826-833）
        self._load_user_files()

        # 2. 收集从根到 cwd 的目录链（对应源码 line 850-857）
        dirs = self._collect_dirs()

        # 3. 从根向下处理每一层（对应源码 line 878-934）
        for d in dirs:
            self._load_project_files(d, "Project")
            self._load_local_files(d, "Local")

        return self._loaded

    # ---- User 文件 ----

    def _load_user_files(self):
        """对应源码 line 826-846：User CLAUDE.md + rules"""
        # 走 _classify 而不是直接 append —— 否则用户级 CLAUDE.md 里写的 paths
        # 条件规则永远不会进 _conditional_rules，等于每轮无条件注入。
        user_claude = os.path.join(self.user_home, ".claude", "CLAUDE.md")
        if os.path.isfile(user_claude):
            content = self._read_file(user_claude)
            md = self._parse_one(user_claude, content, "User", 0)
            self._classify(md)

        user_rules = os.path.join(self.user_home, ".claude", "rules")
        if os.path.isdir(user_rules):
            for f in sorted(os.listdir(user_rules)):
                if f.endswith(".md"):
                    fp = os.path.join(user_rules, f)
                    content = self._read_file(fp)
                    md = self._parse_one(fp, content, "User", 0)
                    self._classify(md)

    # ---- Project 文件 ----

    def _load_project_files(self, directory: str, source_type: str):
        """对应源码 line 887-919：每层的 CLAUDE.md + .claude/CLAUDE.md + rules"""
        priority = self._calc_priority(directory)

        # CLAUDE.md
        fp = os.path.join(directory, "CLAUDE.md")
        if os.path.isfile(fp):
            content = self._read_file(fp)
            md = self._parse_one(fp, content, source_type, priority)
            self._classify(md)

        # .claude/CLAUDE.md
        fp = os.path.join(directory, ".claude", "CLAUDE.md")
        if os.path.isfile(fp):
            content = self._read_file(fp)
            md = self._parse_one(fp, content, source_type, priority)
            self._classify(md)

        # .claude/rules/*.md
        rules_dir = os.path.join(directory, ".claude", "rules")
        if os.path.isdir(rules_dir):
            for f in sorted(os.listdir(rules_dir)):
                if f.endswith(".md"):
                    fp = os.path.join(rules_dir, f)
                    content = self._read_file(fp)
                    md = self._parse_one(fp, content, source_type, priority)
                    self._classify(md)

    # ---- Local 文件 ----

    def _load_local_files(self, directory: str, source_type: str):
        """对应源码 line 923-933：CLAUDE.local.md"""
        fp = os.path.join(directory, "CLAUDE.local.md")
        if os.path.isfile(fp):
            content = self._read_file(fp)
            priority = self._calc_priority(directory)
            md = self._parse_one(fp, content, source_type, priority)
            self._loaded.append(md)

    # ---- 分类：无条件 → _loaded，条件 → _conditional_rules ----

    def _classify(self, md: ClaudeMdFile):
        """对应源码中 processMemoryFile 的 conditional 判断"""
        if md.paths:
            # 条件规则：有 paths frontmatter
            self._conditional_rules.append(
                ConditionalRule(
                    path=md.path,
                    content=md.content,
                    patterns=md.paths,
                    source_type=md.source_type,
                )
            )
        else:
            self._loaded.append(md)

    # ---- 条件规则激活（对应 activateConditionalSkillsForPaths + getConditionalRules） ----

    def activate_rules_for_paths(self, file_paths: List[str]) -> List[ConditionalRule]:
        """
        对应源码中 conditional rule 的激活逻辑。

        当 LLM 操作文件时调用，检查是否有条件规则匹配。
        """
        activated = []
        for rule in self._conditional_rules:
            if rule.path in self._activated_rules:
                continue
            for fp in file_paths:
                if self._path_matches_any(fp, rule.patterns):
                    rule.activated = True
                    self._activated_rules.add(rule.path)
                    activated.append(rule)
                    break
        return activated

    def get_active_conditional_rules(self) -> List[ConditionalRule]:
        return [r for r in self._conditional_rules if r.activated]

    # ---- Prompt 构建 ----

    def build_section(self, extra_rules: List[ConditionalRule] = None) -> str:
        """
        构建注入 system prompt 的 CLAUDE.md 段落。

        对应源码 attachments.ts 中 memoryFilesToAttachments 的格式。
        """
        if not self._loaded and not extra_rules:
            return ""

        lines = [MEMORY_INSTRUCTION_PROMPT, ""]

        for f in self._loaded:
            lines.append(f"Contents of {f.path} ({f.source_type}):")
            lines.append("")
            lines.append(f.content)
            lines.append("")

        if extra_rules:
            for rule in extra_rules:
                lines.append(f"Contents of {rule.path} ({rule.source_type}, matched by active paths):")
                lines.append("")
                lines.append(rule.content)
                lines.append("")

        return "\n".join(lines)

    # ---- 辅助 ----

    def _collect_dirs(self) -> List[str]:
        """收集 cwd 到根目录的所有目录，返回从根到 cwd 的有序列表"""
        dirs = []
        current = os.path.abspath(self.cwd)
        while True:
            dirs.append(current)
            parent = os.path.dirname(current)
            if parent == current:
                break
            current = parent
        return list(reversed(dirs))  # 根 → cwd

    def _calc_priority(self, directory: str) -> int:
        """计算优先级：越靠近 cwd 越高"""
        return len(os.path.abspath(directory).split(os.sep))

    def _parse_one(self, path: str, content: str, source_type: str, priority: int) -> ClaudeMdFile:
        """解析单个文件，提取 frontmatter"""
        frontmatter, body = self._parse_frontmatter(content)
        raw_paths = frontmatter.get("paths")
        if raw_paths:
            patterns = _split_paths(raw_paths)
            if not patterns:
                patterns = None
        else:
            patterns = None

        return ClaudeMdFile(
            path=path,
            content=body.strip(),
            source_type=source_type,
            paths=patterns,
            priority=priority,
        )

    @staticmethod
    def _parse_frontmatter(content: str) -> tuple:
        """
        解析 frontmatter，支持两种 paths 写法：

            paths: **/*.py, **/*.ts      # 内联
            paths:                        # 块列表
              - '**/*.py'
              - '**/*.ts'

        块列表必须支持 —— 少了它，`paths:` 会被解析成空值，条件规则会被
        当成无条件规则每轮注入，功能静默失效（skills/loader.py 一直支持
        块列表，两边行为不一致就是这个 bug 的信号）。
        """
        fm: dict = {}
        body = content
        match = re.match(r'^---\s*\n(.*?)\n---\s*\n', content, re.DOTALL)
        if match:
            fm_text = match.group(1)
            body = content[match.end():]
            lines = fm_text.split("\n")
            i = 0
            while i < len(lines):
                line = lines[i].strip()
                i += 1
                if ":" not in line:
                    continue
                key, _, value = line.partition(":")
                key = key.strip()
                value = value.strip().strip('"').strip("'")

                # 值为空 → 看下面是不是 "- item" 块列表
                if not value:
                    items = []
                    while i < len(lines) and lines[i].strip().startswith("- "):
                        items.append(lines[i].strip()[2:].strip().strip('"').strip("'"))
                        i += 1
                    if items:
                        fm[key] = items
                        continue

                if isinstance(value, str) and value.lower() in ("true", "false"):
                    value = value.lower() == "true"
                fm[key] = value
        return fm, body

    @staticmethod
    def _path_matches_any(file_path: str, patterns: List[str]) -> bool:
        """检查文件路径是否匹配任一模式"""
        import fnmatch
        for pat in patterns:
            if fnmatch.fnmatch(os.path.basename(file_path), pat):
                return True
            if fnmatch.fnmatch(file_path, pat):
                return True
        return False

    @staticmethod
    def _read_file(path: str) -> str:
        try:
            with open(path, "r", encoding="utf-8") as f:
                return f.read()
        except Exception:
            return ""


def _split_paths(raw) -> List[str]:
    """把 paths 值拆成模式列表，兼容 [\"*.py\", \"*.ts\"] 与 *.py,*.ts 两种写法。"""
    if isinstance(raw, list):
        return [str(p) for p in raw if str(p) != "**"]

    s = str(raw).strip()
    if s.startswith("[") and s.endswith("]"):
        s = s[1:-1]
    return [
        p.strip().strip('"').strip("'")
        for p in s.split(",")
        if p.strip().strip('"').strip("'") and p.strip().strip('"').strip("'") != "**"
    ]