"""
AgentTool —— 对应 Claude Code src/tools/AgentTool/AgentTool.tsx。

让 LLM 主动 spawn 子 agent 来执行子任务。子 agent 独立运行，
完成后只返回最终结果，内部工具调用不污染父对话。

对应源码核心逻辑:
  - baseInputSchema (line 82-88): description, prompt, subagent_type, model
  - call() 中使用 runAgent() 创建子 agent loop

Harness 模式:
  - 如果 .claude/agents/{subagent_type}.md 存在 → 读文件内容作为 system_prompt，
    frontmatter 中的 hooks 自动注册到子 Agent
  - 如果不存在 → 回退到主 Agent 自行编写 prompt（兼容临时/一次性子 Agent）
"""

import os
import re
from pathlib import Path
from typing import Dict, Optional, Tuple

from tools.base import Tool, ToolResult, ToolUseContext


def _parse_frontmatter(content: str) -> Tuple[dict, str]:
    """解析 YAML frontmatter，返回 (frontmatter_dict, body)"""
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
                fm[key.strip()] = value.strip().strip('"').strip("'")
        # 嵌套 hooks 配置用简单 YAML 解析
        if "hooks" not in fm:
            # 尝试从 frontmatter 文本中提取 hooks 块
            hooks_match = re.search(r'^hooks:\s*\n((?:\s+.*\n)*)', fm_text, re.MULTILINE)
            if hooks_match:
                # 保留为原始结构供 register_agent_hooks 解析
                fm["hooks"] = {"_raw": hooks_match.group(1)}
    return fm, body


def _list_agent_types(agents_dir: str) -> list:
    """扫描 .claude/agents/ 目录，返回可用 agent 类型列表"""
    types = []
    if os.path.isdir(agents_dir):
        for f in sorted(os.listdir(agents_dir)):
            if f.endswith(".md"):
                name = f[:-3]  # 去掉 .md 后缀
                # 尝试读 description
                try:
                    raw = Path(agents_dir, f).read_text(encoding="utf-8")
                    fm, _ = _parse_frontmatter(raw)
                    desc = fm.get("description", "")
                except Exception:
                    desc = ""
                types.append({"name": name, "description": desc})
    return types


def _load_agent_definition(agents_dir: str, agent_type: str) -> Optional[dict]:
    """加载 agent 定义文件，返回 {frontmatter, body, path} 或 None"""
    if not agent_type:
        return None
    path = Path(agents_dir, f"{agent_type}.md")
    if not path.is_file():
        return None
    try:
        raw = path.read_text(encoding="utf-8")
        fm, body = _parse_frontmatter(raw)
        return {"frontmatter": fm, "body": body.strip(), "path": str(path)}
    except Exception:
        return None


def _find_agents_dir(working_dir: str) -> str:
    """找到 .claude/agents/ 目录（相对于工作目录或项目根目录）"""
    # 项目级别
    project_dir = os.path.join(working_dir, ".claude", "agents")
    if os.path.isdir(project_dir):
        return project_dir
    # 用户级别
    user_dir = os.path.join(os.path.expanduser("~"), ".claude", "agents")
    if os.path.isdir(user_dir):
        return user_dir
    # 返回项目级别（即使不存在，list 时返回空列表）
    return project_dir


class AgentTool(Tool):
    """
    子 agent 生成工具 —— 对应 AgentTool。

    用法：LLM 调用 Agent(subagent_type="...", description="...", prompt="...")
    """

    name = "Agent"
    description = (
        "Launch a new agent to handle complex, multi-step tasks. "
        "Each agent type has specific capabilities and tools available to it."
    )

    def __init__(self, config=None, tool_registry=None):
        super().__init__()
        self._config = config
        self._tool_registry = tool_registry
        self._agents_dir = None

    def _get_agents_dir(self) -> str:
        if self._agents_dir is None and self._config:
            self._agents_dir = _find_agents_dir(self._config.working_dir)
        return self._agents_dir or ""

    def input_schema(self) -> dict:
        # 动态生成可用 agent 类型列表
        agent_types = _list_agent_types(self._get_agents_dir())
        type_names = [a["name"] for a in agent_types] if agent_types else ["general-purpose"]

        schema = {
            "type": "object",
            "properties": {
                "description": {
                    "type": "string",
                    "description": "A short (3-5 word) description of the task",
                },
                "prompt": {
                    "type": "string",
                    "description": "The task for the agent to perform",
                },
                "subagent_type": {
                    "type": "string",
                    "description": (
                        "The type of specialized agent to use. "
                        "Available: " + ", ".join(type_names) + ". "
                        "If the needed type isn't listed, omit this field to use "
                        "a general-purpose agent with your custom prompt."
                    ),
                },
                "model": {
                    "type": "string",
                    "enum": ["sonnet", "opus", "haiku", "fable"],
                    "description": "Optional model override for this agent",
                },
            },
            "required": ["description", "prompt"],
        }

        # 如果有已定义的 agent 类型，加到 description 里
        if agent_types:
            type_descs = "\n".join(
                f"  - {a['name']}: {a['description']}" for a in agent_types
            )
            schema["properties"]["subagent_type"]["description"] += (
                f"\n\nAvailable agent types:\n{type_descs}"
            )

        return schema

    def is_read_only(self, input_data: dict) -> bool:
        return False

    async def call(self, input_data: dict, context) -> ToolResult:
        description = input_data["description"]
        prompt = input_data["prompt"]
        subagent_type = input_data.get("subagent_type", "")

        if self._config is None or self._tool_registry is None:
            return ToolResult(
                content="AgentTool requires config and tool_registry",
                is_error=True,
            )

        from agent.loop import AgentLoop

        # 读取当前团队信息
        from tools.team_tools import get_current_team
        team = get_current_team()
        team_context = ""
        if team:
            team_context = (
                f"\n\nYou are part of team \"{team.get('team_name', '')}\". "
                f"Use SendMessage to communicate with teammates by name."
            )

        # ━━━ Harness 模式：尝试加载 .claude/agents/{type}.md ━━━
        agent_def = _load_agent_definition(self._get_agents_dir(), subagent_type)

        if agent_def:
            # 使用 .md 文件内容作为 system_prompt（harness 控制）
            system_prompt = agent_def["body"] + team_context
            source = f"harness ({agent_def['path']})"
        else:
            # 回退：主 Agent 自行编写 prompt（兼容临时子 Agent）
            type_hint = f" [{subagent_type}]" if subagent_type else ""
            system_prompt = (
                f"You are a sub-agent{type_hint}. Task: {description}\n\n"
                "Work autonomously to complete the assigned task. "
                "Use tools as needed. Return your final result clearly."
                + team_context
            )
            source = "main-agent"

        sub_loop = AgentLoop(self._config, self._tool_registry)

        # ━━━ 注册子 Agent 到 mailbox ━━━
        import uuid
        agent_id = f"agent-{uuid.uuid4().hex[:8]}"
        from tools.mailbox import get_mailbox
        mailbox = get_mailbox()
        if mailbox:
            mailbox.register_agent(agent_id)

        # ━━━ 注册 agent frontmatter hooks ━━━
        try:
            from hooks.frontmatter_hooks import register_agent_hooks
            if agent_def and "hooks" in agent_def["frontmatter"]:
                hooks_config = agent_def["frontmatter"]["hooks"]
            else:
                hooks_config = {}
            if subagent_type and hooks_config:
                register_agent_hooks(
                    agent_id=agent_id,
                    agent_frontmatter={"hooks": hooks_config},
                    agent_name=subagent_type,
                )
        except Exception:
            pass  # hooks 注册失败不阻塞 agent 创建

        all_output = []
        try:
            async for chunk in sub_loop.run(
                user_message=prompt,
                system_prompt=system_prompt,
                agent_name=agent_id,
            ):
                all_output.append(chunk)
        except Exception as e:
            return ToolResult(
                content=f"Sub-agent failed: {str(e)}",
                is_error=True,
            )

        result = "".join(all_output).strip()
        return ToolResult(
            content=f"Sub-agent [{subagent_type or 'general'}] completed: {description}\n\n{result}"
        )

    def get_activity_description(self, input_data: dict) -> str:
        return input_data.get("description", "agent task")

    def to_auto_classifier_input(self, input_data: dict) -> str:
        return input_data.get("description", "")
