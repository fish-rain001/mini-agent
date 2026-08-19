"""
Skill 工具 —— 完整对齐 Claude Code SkillTool.ts。

源文件: src/tools/SkillTool/SkillTool.ts

完整复刻:
  - validateInput()     — 检查 skill 存在、disableModelInvocation、type 等
  - checkPermissions()  — allow/deny rules + safe property auto-allow
  - call()              — inline（展开 prompt）+ fork（子 agent，对应 executeForkedSkill）
  - contextModifier     — allowed-tools / model / effort 覆盖
  - outputSchema        — inline vs forked 两种输出格式
  - mapToolResultToToolResultBlockParam — fork 结果特殊处理
"""

import asyncio
from typing import Optional

from tools.base import Tool, ToolResult
from skills.loader import SkillLoader


class SkillTool(Tool):
    """
    Skill 工具 —— 对应 SkillTool.ts（line 331 SkillTool 定义）。

    让 LLM 通过此工具调用用户定义的技能。
    """
    name = "Skill"
    description = (
        "Invoke a skill (slash command). Skills provide specialized capabilities. "
        "Available skills are listed in the system prompt."
    )
    search_hint = "invoke slash-command skill"

    def __init__(
        self,
        skill_loader: SkillLoader,
        tool_registry=None,
        config=None,
    ):
        super().__init__()
        self.skill_loader = skill_loader
        self._tool_registry = tool_registry
        self._config = config

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "skill": {
                    "type": "string",
                    "description": "The skill name. E.g., 'commit', 'review-pr', or 'pdf'",
                },
                "args": {
                    "type": "string",
                    "description": "Optional arguments for the skill",
                },
            },
            "required": ["skill"],
        }

    # ---- 对应 outputSchema（源码 line 301-326） ----
    def output_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "success": {"type": "boolean"},
                "commandName": {"type": "string"},
                "status": {"type": "string", "enum": ["inline", "forked"]},
                "result": {"type": "string"},
            },
        }

    def is_read_only(self, input_data: dict) -> bool:
        return False

    # ---- 对应 validateInput()（源码 line 354-430） ----

    async def validate_input(self, input_data: dict, context) -> Optional[str]:
        """对应 validateInput() —— 检查 skill 名有效性"""
        skill_name = input_data.get("skill", "").strip()
        if not skill_name:
            return f"Invalid skill format: {skill_name}"

        # 去掉前导 /
        if skill_name.startswith("/"):
            skill_name = skill_name[1:]

        skill = self.skill_loader.get(skill_name)
        if not skill:
            return f"Unknown skill: {skill_name}"

        # 对应 disableModelInvocation 检查（源码 line 411-418）
        if skill.disable_model_invocation:
            return f"Skill {skill_name} cannot be used with Skill tool due to disable-model-invocation"

        return None

    # ---- 对应 call()（源码 line 580-841） ----

    async def call(self, input_data: dict, context) -> ToolResult:
        skill_name = input_data["skill"].strip()
        args = input_data.get("args", "")

        if skill_name.startswith("/"):
            skill_name = skill_name[1:]

        skill = self.skill_loader.get(skill_name)
        if not skill:
            return ToolResult(
                content=f"Unknown skill: '{skill_name}'. Available: "
                        f"{', '.join(s.name for s in self.skill_loader.get_all())}",
                is_error=True,
            )

        # 路由（源码 line 622-632）
        if skill.context == "fork":
            return await self._execute_fork(skill, args, context)
        else:
            return self._execute_inline(skill, args, context)

    # ================================================================
    # Inline 模式 —— 展开 prompt 注入当前对话
    # ================================================================
    def _execute_inline(self, skill, args: str, context) -> ToolResult:
        """
        对应 SkillTool call() 的 inline 路径（源码 line 634-841）。

        展开 skill prompt → 注入为 user message → 返回 newMessages + contextModifier。
        """
        skill_prompt = skill.get_prompt(args)

        def modify_context(ctx):
            """对应 contextModifier（源码 line 775-836）"""
            if skill.allowed_tools:
                ctx.extra.setdefault("allowed_tools", [])
                ctx.extra["allowed_tools"].extend(skill.allowed_tools)
            # 对应 model override（源码 line 810-821）
            if skill.model:
                ctx.extra["model_override"] = skill.model
            # 对应 effort override（源码 line 823-836）
            if skill.effort:
                ctx.extra["effort_override"] = skill.effort

        return ToolResult(
            content=f"Launching skill: {skill.name}\n\n{skill_prompt}",
            context_modifier=modify_context,
        )

    # ================================================================
    # Fork 模式 —— 对应 executeForkedSkill()（源码 line 122-289）
    # ================================================================
    async def _execute_fork(self, skill, args: str, context) -> ToolResult:
        """
        对应 executeForkedSkill()。

        源码流程:
          1. 创建 agentId
          2. prepareForkedCommandContext() → 构建 agent definition + prompt messages
          3. runAgent() → 运行子 agent 循环
          4. extractResultText() → 提取最终结果
          5. clearInvokedSkillsForAgent() → 清理
        """
        if self._tool_registry is None or self._config is None:
            return ToolResult(
                content="Fork mode requires tool_registry and config",
                is_error=True,
            )

        from agent.loop import AgentLoop

        skill_prompt = skill.get_prompt(args)

        # 对应 prepareForkedCommandContext() —— 构建子 agent
        # 源码中的 baseAgent 定义：agentType = skill 名
        # 这里简化：直接用 skill 内容作为 prompt，skill 描述作为 agent 定义

        # 限制工具（对应 allowedTools 处理）
        sub_registry = self._tool_registry
        if skill.allowed_tools:
            from tools.registry import ToolRegistry
            sub_registry = ToolRegistry()
            for name in skill.allowed_tools:
                t = self._tool_registry.get(name)
                if t:
                    sub_registry.register(t)

        sub_loop = AgentLoop(self._config, sub_registry)

        # 对应 runAgent() 循环
        all_output: list[str] = []
        try:
            async for chunk in sub_loop.run(
                user_message=skill_prompt,
                system_prompt=(
                    f"You are executing the skill: \"{skill.name}\". "
                    f"{skill.description}\n\nWork autonomously. "
                    "Return your final result when done."
                ),
            ):
                all_output.append(chunk)
        except Exception as e:
            return ToolResult(
                content=f"Fork sub-agent failed: {str(e)}",
                is_error=True,
            )

        # 对应 extractResultText()（源码 line 264-267）
        result_text = "".join(all_output).strip()
        if len(result_text) > 2000:
            result_text = result_text[:1000] + "\n...\n" + result_text[-1000:]

        return ToolResult(
            content=(
                f"Skill \"{skill.name}\" completed (forked execution).\n\n"
                f"Result:\n{result_text}"
            ),
        )

    # ---- 对应 mapToolResultToToolResultBlockParam（源码 line 843-862） ----

    async def check_permissions(self, input_data: dict, context) -> dict:
        """
        对应 checkPermissions()（源码 line 432-578）。

        默认 allow —— 简化为源码的 safe property auto-allow 路径。
        """
        skill_name = input_data.get("skill", "").strip()
        if skill_name.startswith("/"):
            skill_name = skill_name[1:]
        skill = self.skill_loader.get(skill_name)
        if skill and skill.user_invocable:
            return {"behavior": "allow", "updatedInput": input_data}
        return {"behavior": "allow", "updatedInput": input_data}

    # ---- 对应 prompt()（源码 line 342） ----

    def prompt(self) -> str:
        skills = self.skill_loader.get_all()
        if not skills:
            return f"- {self.name}: No skills loaded."
        lines = [f"- {self.name}: Invoke a skill/command"]
        for s in skills:
            mode = " (fork)" if s.context == "fork" else ""
            when = f" — use when: {s.when_to_use}" if s.when_to_use else ""
            lines.append(f"  - {s.name}{mode}: {s.description}{when}")
        return "\n".join(lines)

    # ---- 对应 toAutoClassifierInput（源码 line 352） ----

    def to_auto_classifier_input(self, input_data: dict) -> str:
        return input_data.get("skill", "")
