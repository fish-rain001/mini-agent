"""
Team 工具 —— 1:1 复刻 cc-haha-main

对应源文件:
  - src/tools/TeamCreateTool/TeamCreateTool.ts
  - src/tools/TeamDeleteTool/TeamDeleteTool.ts
"""

import json
import os
import time
from tools.base import Tool, ToolResult


# ---- Team 文件管理（对应 swarm/teamHelpers.ts） ----

_TEAM_LEAD_NAME = "team-lead"


def _get_teams_dir(working_dir: str = None) -> str:
    """团队配置目录 —— 跟随 working_dir（对齐其他组件，不再用 os.getcwd()）"""
    base = working_dir or os.getcwd()
    return os.path.join(base, ".claude", "teams")


def _get_team_path(team_name: str, working_dir: str = None) -> str:
    return os.path.join(_get_teams_dir(working_dir), team_name, "config.json")


def _read_team_file(team_name: str, working_dir: str = None) -> dict:
    """对应 readTeamFile()"""
    path = _get_team_path(team_name, working_dir)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _write_team_file(team_name: str, data: dict, working_dir: str = None) -> None:
    """对应 writeTeamFileAsync()"""
    path = _get_team_path(team_name, working_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def _cleanup_team_directories(team_name: str, working_dir: str = None) -> None:
    """对应 cleanupTeamDirectories()"""
    import shutil
    team_dir = os.path.join(_get_teams_dir(working_dir), team_name)
    if os.path.isdir(team_dir):
        shutil.rmtree(team_dir)


# ---- Team State（对应 AppState teamContext） ----

_current_team: dict = {}


def get_current_team() -> dict:
    return _current_team


def set_current_team(team: dict) -> None:
    global _current_team
    _current_team = team


# ================================================================
# TeamCreateTool —— 对应 TeamCreateTool.ts
# ================================================================

class TeamCreateTool(Tool):
    """
    对应 TeamCreateTool — 创建多 Agent 协作团队。

    源: src/tools/TeamCreateTool/TeamCreateTool.ts
    """
    name = "TeamCreate"
    description = (
        "Create a new team for coordinating multiple agents. "
        "Teams share a task list and can communicate via SendMessage. "
        "A leader can only manage one team at a time."
    )
    search_hint = "create a multi-agent team"

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "team_name": {
                    "type": "string",
                    "description": "Name for the new team to create.",
                },
                "description": {
                    "type": "string",
                    "description": "Team description/purpose.",
                },
                "agent_type": {
                    "type": "string",
                    "description": (
                        "Type/role of the team lead (e.g. \"researcher\", \"test-runner\"). "
                        "Used for team file and inter-agent coordination."
                    ),
                },
            },
            "required": ["team_name"],
        }

    def is_read_only(self, input_data: dict) -> bool:
        return False

    def is_concurrency_safe(self, input_data: dict) -> bool:
        return False

    async def call(self, input_data: dict, context) -> ToolResult:
        """对应 TeamCreateTool.call()"""
        team_name = input_data["team_name"]
        description = input_data.get("description", "")
        agent_type = input_data.get("agent_type", _TEAM_LEAD_NAME)

        # 检查是否已有 team
        if _current_team:
            return ToolResult(
                content=(
                    f"Already leading team \"{_current_team.get('team_name')}\". "
                    "A leader can only manage one team at a time. "
                    "Use TeamDelete to end the current team before creating a new one."
                ),
                is_error=True,
            )

        # 生成唯一名称（如果已存在则加后缀）
        final_name = team_name
        if _read_team_file(team_name, context.working_dir):
            suffix = os.urandom(3).hex()
            final_name = f"{team_name}-{suffix}"

        lead_agent_id = f"team-lead@{final_name}"

        team_file = {
            "name": final_name,
            "description": description,
            "createdAt": int(time.time() * 1000),
            "leadAgentId": lead_agent_id,
            "members": [
                {
                    "agentId": lead_agent_id,
                    "name": _TEAM_LEAD_NAME,
                    "agentType": agent_type,
                    "joinedAt": int(time.time() * 1000),
                    "cwd": context.working_dir,
                },
            ],
        }

        _write_team_file(final_name, team_file, context.working_dir)
        set_current_team({
            "team_name": final_name,
            "team_file_path": _get_team_path(final_name, context.working_dir),
            "lead_agent_id": lead_agent_id,
        })

        return ToolResult(
            content=(
                f"Team created: {final_name}\n"
                f"  Team file: {_get_team_path(final_name, context.working_dir)}\n"
                f"  Lead: {lead_agent_id} ({agent_type})\n"
                f"  Members: 1\n\n"
                f"Use the Agent tool with team_name=\"{final_name}\" to spawn teammates. "
                f"Use TeamDelete to disband the team when done."
            ),
        )


# ================================================================
# TeamDeleteTool —— 对应 TeamDeleteTool.ts
# ================================================================

class TeamDeleteTool(Tool):
    """
    对应 TeamDeleteTool — 解散团队并清理。

    源: src/tools/TeamDeleteTool/TeamDeleteTool.ts
    """
    name = "TeamDelete"
    description = (
        "Clean up team and task directories when the swarm is complete. "
        "Only works when all non-lead members have finished."
    )
    search_hint = "disband a team and clean up"

    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {},
        }

    def is_read_only(self, input_data: dict) -> bool:
        return False

    def is_concurrency_safe(self, input_data: dict) -> bool:
        return False

    def is_destructive(self, input_data: dict) -> bool:
        return True

    async def call(self, input_data: dict, context) -> ToolResult:
        """对应 TeamDeleteTool.call()"""
        if not _current_team:
            return ToolResult(
                content="No active team to delete.",
                is_error=True,
            )

        team_name = _current_team.get("team_name", "")

        # 检查是否有活跃的非 leader 成员
        team_file = _read_team_file(team_name, context.working_dir)
        if team_file:
            non_lead = [
                m for m in team_file.get("members", [])
                if m.get("name") != _TEAM_LEAD_NAME and m.get("isActive") is not False
            ]
            if non_lead:
                names = ", ".join(m["name"] for m in non_lead)
                return ToolResult(
                    content=(
                        f"Cannot cleanup team with {len(non_lead)} active member(s): {names}. "
                        "Use SendMessage to request shutdown from teammates first."
                    ),
                    is_error=True,
                )

        # 清理
        _cleanup_team_directories(team_name, context.working_dir)
        set_current_team({})

        return ToolResult(
            content=(
                f"Cleaned up directories for team \"{team_name}\".\n"
                f"Team has been disbanded."
            ),
        )
