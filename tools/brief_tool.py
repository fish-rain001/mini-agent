"""
BriefTool —— 对应 Claude Code src/tools/BriefTool/BriefTool.ts。

允许用户上传对话上下文用于生成摘要/简报。
"""

from tools.base import Tool, ToolResult


class BriefTool(Tool):
    name = "Brief"
    description = (
        "Upload conversation context for summarization or brief generation. "
        "Prepares a compact summary of the current session."
    )
    search_hint = "brief summary context upload"

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "content": {
                    "type": "string",
                    "description": "The content to include in the brief",
                },
            },
            "required": ["content"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return True

    async def call(self, input_data: dict, context) -> ToolResult:
        content = input_data["content"]
        # 简约实现：返回一份格式化的摘要
        lines = ["## Session Brief", "", content]
        return ToolResult(content="\n".join(lines))
