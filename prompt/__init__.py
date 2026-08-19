"""
System Prompt 构建 —— 对应 Claude Code src/constants/prompts.ts + src/utils/systemPrompt.ts

builder.py — 7 个 getSimple* 函数逐段翻译 prompts.ts
"""
from .builder import PromptBuilder

__all__ = ["PromptBuilder"]
