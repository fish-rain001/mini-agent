"""
PermissionRequest Hook 示例脚本。

对应 cc-haha PermissionRequest hook 的 stdin/stdout 接口。

接收 stdin JSON:
  {
    "hook_event_name": "PermissionRequest",
    "tool_name": "Bash",
    "tool_input": {"command": "npm test", ...},
    "permission_mode": "default",
    "permission_suggestions": null,
    "working_dir": "/path/to/project"
  }

返回 stdout JSON:
  { "behavior": "allow" }             → 允许
  { "behavior": "deny", "message": "不允许执行此命令" }  → 拒绝
  ""                                  → 无决策，交给用户
"""

import json
import sys


def main():
    try:
        raw = sys.stdin.read()
        if not raw.strip():
            # 空输入 = 无决策
            print("")
            return

        hook_input = json.loads(raw)
    except json.JSONDecodeError:
        print("")
        return

    tool_name = hook_input.get("tool_name", "")
    tool_input = hook_input.get("tool_input", {})

    # ---- 自定义规则：在这里添加你的权限逻辑 ----

    if tool_name == "Bash":
        command = tool_input.get("command", "")

        # 自动允许: npm test
        if command.strip().startswith("npm test"):
            print(json.dumps({"behavior": "allow"}))
            return

        # 自动允许: git 命令
        if command.strip().startswith("git "):
            print(json.dumps({"behavior": "allow"}))
            return

        # 自动拒绝: rm -rf
        if "rm -rf" in command:
            print(json.dumps({
                "behavior": "deny",
                "message": "Hook 规则: 禁止 rm -rf 操作"
            }))
            return

    # 没有匹配的规则 → 无决策，让用户决定
    print("")


if __name__ == "__main__":
    main()
