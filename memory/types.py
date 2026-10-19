"""
Memory 类型定义 —— 对应 Claude Code src/memdir/memoryTypes.ts

四种记忆类型:
  user      — 用户角色、偏好、技能水平
  feedback  — 用户给予的行为指导（纠正/确认）
  project   — 项目目标、约束、决策、截止日期
  reference — 外部系统指针（URL、仪表盘、频道）
"""

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

MEMORY_TYPES = ["user", "feedback", "project", "reference"]
MemoryType = str  # "user" | "feedback" | "project" | "reference"


@dataclass
class Memory:
    """单条记忆记录 —— 对应 Claude Code memory/ 目录中的一个 .md 文件"""

    name: str                           # 短横线命名的 slug（文件名，不含 .md）
    description: str                    # 一行摘要，用于相关性判断
    content: str                        # 正文内容
    memory_type: MemoryType = "project" # 类型
    file_path: str = ""                 # 源文件路径
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now().isoformat())

    # frontmatter 格式示例（Claude Code 兼容）
    @staticmethod
    def frontmatter_template() -> str:
        return """```markdown
---
name: {{memory name}}
description: {{one-line description}}
type: {{user, feedback, project, reference}}
---

{{memory content — for feedback/project, include **Why:** and **How to apply:**}}
```"""

    def to_markdown(self) -> str:
        """序列化为 .md 文件"""
        return f"""---
name: {self.name}
description: {self.description}
type: {self.memory_type}
---

{self.content}
"""

    @classmethod
    def from_markdown(cls, raw: str, file_path: str = "") -> "Memory":
        """从 .md 文件反序列化"""
        frontmatter, body = cls._parse_frontmatter(raw)
        return cls(
            name=frontmatter.get("name", ""),
            description=frontmatter.get("description", ""),
            content=body.strip(),
            memory_type=frontmatter.get("type", "project"),
            file_path=file_path,
        )

    @classmethod
    def _parse_frontmatter(cls, content: str) -> tuple[dict, str]:
        """解析 YAML frontmatter"""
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
        return fm, body

    def relevance_keywords(self) -> str:
        """用于相关性搜索的关键词（name + description）"""
        return f"{self.name} {self.description}"

    def signature(self) -> str:
        """
        内容指纹 —— 对应 OpenHarness compute_memory_signature()，用于去重。

        归一化后取 sha256：正文压掉空白差异 + 大小写，再拼上类型。
        不含 name/description —— 目的正是识别"换了个名字但内容一样"的重复记忆。

        与原实现的差异：OpenHarness 把 signature 存进 frontmatter（它有 18 个
        字段）；这里按需计算，不落盘 —— mini-agent 的记忆文件只有 3 个字段，
        是 Claude Code 的兼容格式，不该为了去重往里塞字段。
        """
        import hashlib
        normalized = " ".join(self.content.split()).lower()
        payload = f"{self.memory_type}\n{normalized}"
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()
