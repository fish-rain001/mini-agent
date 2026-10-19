"""
技能加载器 —— 完整对齐 Claude Code loadSkillsDir.ts。

源文件: src/skills/loadSkillsDir.ts

完整复刻的功能:
  1. parseSkillFrontmatterFields() — 解析全部 15 个 frontmatter 字段
  2. createSkillCommand()         — 创建 Skill 对象（含 getPromptForCommand）
  3. loadSkillsFromSkillsDir()    — 从 /skills/ 目录加载
  4. activateConditionalSkillsForPaths() — 条件激活（paths frontmatter）
  5. discoverSkillDirsForPaths()  — 动态发现技能目录
  6. Dedup by realpath
  7. ${CLAUDE_SKILL_DIR} / ${CLAUDE_SESSION_ID} 变量替换
"""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set


# ================================================================
# Skill 模型 —— 对应 createSkillCommand() 返回的 Command 对象
# ================================================================
@dataclass
class Skill:
    """
    单个技能模型 —— 对应 PromptCommand 类型。

    字段对齐源码 createSkillCommand() 的参数列表（loadSkillsDir.ts:294-316）。
    """
    name: str                           # skillName
    display_name: str = ""              # displayName
    description: str = ""               # description
    has_user_specified_description: bool = False
    content: str = ""                   # markdownContent
    allowed_tools: List[str] = field(default_factory=list)
    argument_hint: Optional[str] = None
    argument_names: List[str] = field(default_factory=list)
    when_to_use: Optional[str] = None
    version: Optional[str] = None
    model: Optional[str] = None
    disable_model_invocation: bool = False
    user_invocable: bool = True
    base_dir: str = ""                  # baseDir（skill 根目录）
    source: str = "projectSettings"     # SettingSource
    loaded_from: str = "skills"         # LoadedFrom
    hooks: Optional[dict] = None
    context: str = "inline"             # executionContext: 'inline' | 'fork'
    agent: Optional[str] = None
    paths: Optional[List[str]] = None   # conditional skill paths
    effort: Optional[str] = None        # EffortValue
    shell: Optional[str] = None         # FrontmatterShell
    content_length: int = 0

    # ---- 对应 getPromptForCommand()（loadSkillsDir.ts:344-398） ----
    def get_prompt(self, args: str = "", session_id: str = "") -> str:
        """
        生成技能提示文本 —— 对应 getPromptForCommand()。

        包含:
          - Base directory header
          - $ARGUMENTS 替换（对应 substituteArguments）
          - ${CLAUDE_SKILL_DIR} 替换
          - ${CLAUDE_SESSION_ID} 替换
        """
        final = f"Base directory for this skill: {self.base_dir}\n\n{self.content}"

        # 对应 substituteArguments() —— $ARGUMENTS 替换
        if args:
            final = final.replace("$ARGUMENTS", args)

        # 对应 ${CLAUDE_SKILL_DIR} 替换（源码 line 359-362）
        if self.base_dir:
            skill_dir = self.base_dir.replace("\\", "/")
            final = final.replace("${CLAUDE_SKILL_DIR}", skill_dir)

        # 对应 ${CLAUDE_SESSION_ID} 替换（源码 line 366-369）
        if session_id:
            final = final.replace("${CLAUDE_SESSION_ID}", session_id)

        return final

    # ---- 关键词相关（用于条件激活的路径匹配） ----
    def relevance_keywords(self) -> str:
        return f"{self.name} {self.description} {self.when_to_use or ''}"


# ================================================================
# 前端解析 —— 对应 parseSkillFrontmatterFields()（line 185-265）
# ================================================================
def parse_skill_frontmatter_fields(
    frontmatter: dict,
    markdown_content: str,
    resolved_name: str,
) -> dict:
    """
    对应 parseSkillFrontmatterFields()。

    解析所有 15 个 frontmatter 字段。
    """
    # description（源码 line 208-214）
    validated = frontmatter.get("description")
    if validated and not isinstance(validated, str):
        validated = str(validated)
    description = validated or _extract_description_from_markdown(markdown_content)

    # user-invocable（源码 line 216-219）—— 默认 true
    raw_ui = frontmatter.get("user-invocable", "true")
    user_invocable = raw_ui if isinstance(raw_ui, bool) else raw_ui.lower() != "false"

    # model（源码 line 221-226）
    raw_model = frontmatter.get("model")
    model = None if raw_model == "inherit" else (raw_model or None)

    # effort（源码 line 228-235）
    effort = frontmatter.get("effort") or None

    # executionContext（源码 line 260）—— context: fork
    exec_ctx = frontmatter.get("context", "inline")
    if exec_ctx == "fork":
        execution_context = "fork"
    else:
        execution_context = "inline"

    # paths（源码 line 159-178）—— parseSkillPaths
    raw_paths = frontmatter.get("paths")
    paths = None
    if raw_paths:
        paths = _split_paths(raw_paths)
        if not paths:
            paths = None

    return {
        "display_name": frontmatter.get("name", resolved_name),
        "description": description or f"Skill: {resolved_name}",
        "has_user_specified_description": validated is not None,
        "allowed_tools": _parse_allowed_tools(frontmatter.get("allowed-tools", "")),
        "argument_hint": frontmatter.get("argument-hint") or None,
        "argument_names": _parse_argument_names(frontmatter.get("arguments")),
        "when_to_use": frontmatter.get("when_to_use") or None,
        "version": frontmatter.get("version") or None,
        "model": model,
        "disable_model_invocation": str(frontmatter.get("disable-model-invocation", "false")).lower() == "true",
        "user_invocable": user_invocable,
        "hooks": frontmatter.get("hooks") or None,
        "execution_context": execution_context,
        "agent": frontmatter.get("agent") or None,
        "paths": paths,
        "effort": effort,
        "shell": frontmatter.get("shell") or None,
    }


def _extract_description_from_markdown(content: str) -> Optional[str]:
    """从 markdown 内容中提取第一个有意义行作为描述"""
    for line in content.strip().split("\n"):
        line = line.strip()
        if line and not line.startswith("#") and not line.startswith("```"):
            return line[:200]
    return None


def _parse_allowed_tools(tools_raw) -> List[str]:
    """对应 parseSlashCommandToolsFromFrontmatter()"""
    if not tools_raw:
        return []
    if isinstance(tools_raw, list):
        return [str(t).strip() for t in tools_raw if str(t).strip()]
    if isinstance(tools_raw, str):
        return [t.strip() for t in tools_raw.split(",") if t.strip()]
    return []


def _parse_argument_names(args_raw) -> List[str]:
    """对应 parseArgumentNames()"""
    if not args_raw:
        return []
    if isinstance(args_raw, list):
        return [str(a).strip() for a in args_raw if str(a).strip()]
    if isinstance(args_raw, str):
        return [a.strip() for a in args_raw.split(",") if a.strip()]
    return []


def _parse_frontmatter(content: str) -> tuple:
    """简易 YAML frontmatter 解析"""
    fm: dict = {}
    body = content
    match = re.match(r'^---\s*\n(.*?)\n---\s*\n', content, re.DOTALL)
    if match:
        fm_text = match.group(1)
        body = content[match.end():]
        for line in fm_text.split("\n"):
            line = line.strip()
            if ":" in line:
                key, _, value = line.partition(":")
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                # 布尔值
                if value.lower() in ("true", "false"):
                    value = value.lower() == "true"
                fm[key] = value
    return fm, body


def _split_paths(raw) -> List[str]:
    """把 paths 值拆成模式列表。

    兼容两种写法：
      paths: ["*.py", "*.ts"]   ← JSON 数组（frontmatter 解析器只会得到字符串）
      paths: "*.py, *.ts"       ← 逗号分隔
    两种都会被拆成干净的 ['*.py', '*.ts']，剥掉括号和引号。
    """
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


# ================================================================
# SkillLoader —— 对应 getSkillDirCommands() + 动态发现 + 条件激活
# ================================================================
class SkillLoader:
    """
    技能加载器 —— 对应 getSkillDirCommands()（line 638-804）。

    功能:
      - load_all(): 加载技能目录
      - discover_skill_dirs_for_paths(): 动态发现（对应 discoverSkillDirsForPaths）
      - add_skill_directories(): 注册发现的技能（对应 addSkillDirectories）
      - activate_conditional_for_paths(): 条件激活（对应 activateConditionalSkillsForPaths）
      - get_all(): 返回所有已激活技能
    """

    def __init__(self, skills_dir: str):
        self.skills_dir = skills_dir
        self._skills: Dict[str, Skill] = {}
        # 对应 conditionalSkills / activatedConditionalSkillNames
        self._conditional_skills: Dict[str, Skill] = {}
        self._activated_conditional: Set[str] = set()
        # 对应 dynamicSkillDirs / dynamicSkills
        self._seen_dirs: Set[str] = set()
        self._dynamic_skills: Dict[str, Skill] = {}
        # 去重
        self._seen_file_ids: Set[str] = set()

    # ---- 主加载（对应 loadSkillsFromSkillsDir + createSkillCommand） ----

    def load_all(self) -> List[Skill]:
        """加载所有技能 —— 对应 getSkillDirCommands()"""
        self._skills.clear()
        self._seen_file_ids.clear()

        if not os.path.isdir(self.skills_dir):
            return []

        for entry in os.scandir(self.skills_dir):
            if not entry.is_dir():
                continue
            skill_file = os.path.join(entry.path, "SKILL.md")
            if not os.path.isfile(skill_file):
                continue

            try:
                skill = self._parse_one(entry.name, skill_file)
                if skill:
                    # 去重（对应 realpath dedup）
                    real = os.path.realpath(skill_file)
                    if real in self._seen_file_ids:
                        continue
                    self._seen_file_ids.add(real)

                    # 注册 skill frontmatter hooks（对应 registerSkillHooks）
                    if skill.hooks:
                        try:
                            from hooks.frontmatter_hooks import register_skill_hooks
                            register_skill_hooks(
                                session_id="main",
                                skill_frontmatter={"hooks": skill.hooks},
                                skill_name=skill.name,
                            )
                        except Exception:
                            pass  # hooks 注册失败不阻塞 skill 加载

                    # 条件技能 vs 无条件技能（源码 line 772-785）
                    if skill.paths and skill.name not in self._activated_conditional:
                        self._conditional_skills[skill.name] = skill
                    else:
                        self._skills[skill.name] = skill
            except Exception as e:
                pass  # 对应源码 catch 中的 skip

        return list(self._skills.values())

    def _parse_one(self, dir_name: str, file_path: str) -> Optional[Skill]:
        """解析单个 SKILL.md —— 对应 _parse_skill_file + createSkillCommand"""
        with open(file_path, "r", encoding="utf-8") as f:
            raw = f.read()

        frontmatter, body = _parse_frontmatter(raw)

        # 对应 parseSkillFrontmatterFields()
        fields = parse_skill_frontmatter_fields(frontmatter, body.strip(), dir_name)

        # 映射 parse_skill_frontmatter_fields 的 key 到 Skill 构造参数
        field_map = {
            "display_name": "display_name",
            "has_user_specified_description": "has_user_specified_description",
            "allowed_tools": "allowed_tools",
            "argument_hint": "argument_hint",
            "argument_names": "argument_names",
            "when_to_use": "when_to_use",
            "version": "version",
            "model": "model",
            "disable_model_invocation": "disable_model_invocation",
            "user_invocable": "user_invocable",
            "hooks": "hooks",
            "agent": "agent",
            "paths": "paths",
            "effort": "effort",
            "shell": "shell",
        }
        kwargs = {}
        for src_key, dst_key in field_map.items():
            if src_key in fields:
                kwargs[dst_key] = fields[src_key]
        # execution_context → context
        if "execution_context" in fields:
            kwargs["context"] = fields["execution_context"]

        return Skill(
            name=dir_name,
            content=body.strip(),
            base_dir=os.path.dirname(file_path),
            content_length=len(body.strip()),
            **kwargs,
        )

    # ---- 条件激活（对应 activateConditionalSkillsForPaths, line 997-1058） ----

    def activate_conditional_for_paths(self, file_paths: List[str], cwd: str) -> List[str]:
        """
        对应 activateConditionalSkillsForPaths()。

        用 gitignore 风格的 paths 匹配，激活匹配的条件技能。
        """
        if not self._conditional_skills:
            return []

        activated = []
        for name, skill in list(self._conditional_skills.items()):
            if not skill.paths:
                continue
            for fp in file_paths:
                if self._path_matches(fp, skill.paths, cwd):
                    self._dynamic_skills[name] = skill
                    del self._conditional_skills[name]
                    self._activated_conditional.add(name)
                    activated.append(name)
                    break

        return activated

    @staticmethod
    def _path_matches(file_path: str, patterns: List[str], cwd: str) -> bool:
        """简易 gitignore 风格路径匹配"""
        import fnmatch
        rel = os.path.relpath(file_path, cwd) if os.path.isabs(file_path) else file_path
        if rel.startswith(".."):
            return False
        for pat in patterns:
            if fnmatch.fnmatch(rel, pat):
                return True
            # 目录级匹配：pattern 匹配文件所在目录
            if fnmatch.fnmatch(os.path.dirname(rel), pat):
                return True
        return False

    # ---- 动态发现（对应 discoverSkillDirsForPaths, line 861-915） ----

    def discover_skill_dirs(self, file_paths: List[str], cwd: str) -> List[str]:
        """
        对应 discoverSkillDirsForPaths()。

        从给定文件路径向上遍历，发现 .claude/skills/ 目录。
        """
        resolved_cwd = cwd.rstrip(os.sep)
        new_dirs = []

        for fp in file_paths:
            current = os.path.dirname(os.path.abspath(fp))
            while current.startswith(resolved_cwd + os.sep):
                skill_dir = os.path.join(current, ".claude", "skills")
                if skill_dir not in self._seen_dirs:
                    self._seen_dirs.add(skill_dir)
                    if os.path.isdir(skill_dir):
                        new_dirs.append(skill_dir)
                parent = os.path.dirname(current)
                if parent == current:
                    break
                current = parent

        return sorted(new_dirs, key=lambda d: d.count(os.sep), reverse=True)

    def add_skill_directories(self, dirs: List[str]) -> None:
        """
        对应 addSkillDirectories()（line 923-975）。

        加载发现的技能目录。
        """
        if not dirs:
            return

        for d in dirs:
            if not os.path.isdir(d):
                continue
            for entry in os.scandir(d):
                if not entry.is_dir():
                    continue
                sf = os.path.join(entry.path, "SKILL.md")
                if not os.path.isfile(sf):
                    continue
                try:
                    skill = self._parse_one(entry.name, sf)
                    if skill:
                        self._dynamic_skills[skill.name] = skill
                except Exception:
                    pass

    # ---- 查询 ----

    def get(self, name: str) -> Optional[Skill]:
        return self._skills.get(name) or self._dynamic_skills.get(name)

    def get_all(self) -> List[Skill]:
        all_skills = list(self._skills.values())
        # 添加已激活的条件技能
        for name in self._activated_conditional:
            if name in self._dynamic_skills:
                all_skills.append(self._dynamic_skills[name])
        # 添加动态发现的技能
        all_skills.extend(self._dynamic_skills.values())
        # 去重
        seen = set()
        unique = []
        for s in all_skills:
            if s.name not in seen:
                seen.add(s.name)
                unique.append(s)
        return unique

    # ---- 缓存管理（对应 clearSkillCaches, line 806-811） ----

    def clear_caches(self):
        self._skills.clear()
        self._conditional_skills.clear()
        self._activated_conditional.clear()
        self._dynamic_skills.clear()
        self._seen_file_ids.clear()

    def get_conditional_count(self) -> int:
        """对应 getConditionalSkillCount()"""
        return len(self._conditional_skills)
