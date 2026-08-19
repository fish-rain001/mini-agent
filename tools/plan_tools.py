"""
EnterPlanModeTool + ExitPlanModeV2Tool —— 对应 Claude Code:
  src/tools/EnterPlanModeTool/EnterPlanModeTool.ts
  src/tools/ExitPlanModeTool/ExitPlanModeV2Tool.ts

计划模式：进入后 LLM 只读不写，先探索代码并设计方案，用户批准后再退出执行。
"""

from tools.base import Tool, ToolResult


class EnterPlanModeTool(Tool):
    """
    进入计划模式 —— 对应 EnterPlanModeTool。

    让 LLM 先探索代码、设计方案、获得用户批准，再执行变更。
    """
    name = "EnterPlanMode"
    description = (
        "Enter plan mode to design an implementation approach before writing code. "
        "In plan mode, explore the codebase and present a plan for user approval. "
        "Use for non-trivial tasks where user sign-off on the approach matters."
    )
    search_hint = "plan design approach architecture"

    def input_schema(self) -> dict:
        return {"type": "object", "properties": {}}

    def is_read_only(self, input_data: dict) -> bool:
        return True

    async def call(self, input_data: dict, context) -> ToolResult:
        return ToolResult(
            content=(
                "Plan mode activated.\n\n"
                "Instructions:\n"
                "- Explore the codebase to understand the current state.\n"
                "- Design an implementation approach.\n"
                "- Present your plan to the user for approval.\n"
                "- Use ExitPlanMode to leave plan mode once approved."
            ),
            context_modifier=lambda ctx: ctx.extra.update({"_plan_mode": True}),
        )


class ExitPlanModeTool(Tool):
    """
    退出计划模式 —— 对应 ExitPlanModeV2Tool。
    """
    name = "ExitPlanMode"
    description = (
        "Exit plan mode after user approval. "
        "Call this when your plan is approved and you are ready to implement."
    )
    search_hint = "exit plan mode execute"

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "plan": {
                    "type": "string",
                    "description": "Summary of the approved plan",
                },
            },
            "required": ["plan"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return True

    async def call(self, input_data: dict, context) -> ToolResult:
        plan = input_data["plan"]
        return ToolResult(
            content=f"Plan approved. Exiting plan mode.\n\nPlan: {plan}",
            context_modifier=lambda ctx: ctx.extra.update({"_plan_mode": False}),
        )
