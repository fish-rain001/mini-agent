"""配置管理 —— 从 .env 读取环境变量"""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv


@dataclass
class Config:
    """全局配置，对应 Claude Code 的 process.env + settings.json"""

    # ---- LLM ----
    api_key: str = ""
    model_id: str = "claude-sonnet-4-6"
    base_url: str = "https://api.anthropic.com"

    # ---- Agent ----
    max_turns: int = 50                    # 最大工具调用轮次
    system_prompt: str = ""                # 自定义 system prompt
    working_dir: str = field(default_factory=os.getcwd)

    # ---- Token 管理 ----
    max_context_tokens: int = 180_000      # 上下文窗口（留余量）
    compact_threshold: float = 0.8         # 触发 compact 的比例

    # ---- Skills ----
    skills_dir: str = ".claude/skills"     # 技能目录（相对于 working_dir）

    @classmethod
    def from_env(cls, env_path: str = ".env") -> "Config":
        """从 .env 文件加载配置"""
        # 多路径查找：先从 CWD 找，再从当前文件所在项目的根目录找
        load_dotenv(env_path)
        if not os.getenv("ANTHROPIC_API_KEY"):
            # 当前文件: mini-agent/agent/config.py → 上两级 = mini-agent/
            alt_path = Path(__file__).resolve().parent.parent / ".env"
            if alt_path.exists():
                load_dotenv(str(alt_path))

        return cls(
            api_key=os.getenv("ANTHROPIC_API_KEY", ""),
            model_id=os.getenv("MODEL_ID", "claude-sonnet-4-6"),
            base_url=os.getenv("ANTHROPIC_BASE_URL", "https://api.anthropic.com"),
            max_turns=int(os.getenv("MAX_TURNS", "50")),
            max_context_tokens=int(os.getenv("MAX_CONTEXT_TOKENS", "180000")),
            compact_threshold=float(os.getenv("COMPACT_THRESHOLD", "0.8")),
            working_dir=os.getcwd(),
        )

    @property
    def full_skills_dir(self) -> str:
        return str(Path(self.working_dir) / self.skills_dir)
