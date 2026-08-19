"""
AskUserQuestionTool —— 对应 Claude Code src/tools/AskUserQuestionTool/AskUserQuestionTool.tsx。

在需要用户选择时向用户提问确认。
"""

from tools.base import Tool, ToolResult


class AskUserQuestionTool(Tool):
    name = "AskUserQuestion"
    description = (
        "Ask the user a multiple-choice question when you are blocked on a decision. "
        "Use only when genuinely stuck — not for trivial confirmations."
    )
    search_hint = "ask user question confirm choice"

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "questions": {
                    "type": "array",
                    "description": "Questions to ask the user (1-4 questions)",
                    "items": {
                        "type": "object",
                        "properties": {
                            "question": {
                                "type": "string",
                                "description": "The complete question to ask",
                            },
                            "header": {
                                "type": "string",
                                "description": "Short label (max 12 chars)",
                            },
                            "options": {
                                "type": "array",
                                "description": "2-4 options",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "label": {"type": "string", "description": "Display text"},
                                        "description": {"type": "string", "description": "What this option means"},
                                    },
                                    "required": ["label", "description"],
                                },
                            },
                            "multiSelect": {
                                "type": "boolean",
                                "description": "Allow multiple selections",
                            },
                        },
                        "required": ["question", "header", "options", "multiSelect"],
                    },
                },
            },
            "required": ["questions"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return True

    async def call(self, input_data: dict, context) -> ToolResult:
        questions = input_data.get("questions", [])
        output = ["## Questions\n"]

        for i, q in enumerate(questions, 1):
            output.append(f"**{i}. {q['question']}**")
            for j, opt in enumerate(q.get("options", [])):
                output.append(f"  {j + 1}. {opt['label']}: {opt['description']}")

        output.append("\nPlease respond with your choices (e.g., '1: option 2, 2: option 1').")

        return ToolResult(content="\n".join(output))

    async def check_permissions(self, input_data: dict, context) -> dict:
        return {"behavior": "allow", "updatedInput": input_data}
