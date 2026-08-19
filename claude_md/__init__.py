"""
CLAUDE.md 层级加载 —— 对齐 Claude Code claudemd.ts。

每次对话启动时:
  1. 从 cwd 向上遍历到根目录
  2. 加载每一层的 CLAUDE.md、.claude/CLAUDE.md、.claude/rules/*.md
  3. 加载 ~/.claude/CLAUDE.md
  4. 条件规则（paths frontmatter）在工具触碰匹配文件时激活

注入到 system prompt 的格式（对应源码 MEMORY_INSTRUCTION_PROMPT）:
  "Codebase and user instructions are shown below..."

对应源码关键函数:
  - getMemoryFiles()           → load_all()
  - getConditionalRules...()   → get_conditional_rules()
  - activateConditionalSkills  → activate_rules_for_paths()
"""
from .loader import ClaudeMdLoader, ClaudeMdFile, ConditionalRule

__all__ = ["ClaudeMdLoader", "ClaudeMdFile", "ConditionalRule"]
