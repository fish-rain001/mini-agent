# CLAUDE.md

Behavioral guidelines to reduce common LLM coding mistakes. Merge with project-specific instructions as needed.

**Tradeoff:** These guidelines bias toward caution over speed. For trivial tasks, use judgment.

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:
- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them - don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.

Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

When editing existing code:
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it - don't delete it.

When your changes create orphans:
- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

The test: Every changed line should trace directly to the user's request.

## 4. Goal-Driven Execution

**Define success criteria. Loop until verified.**

Transform tasks into verifiable goals:
- "Add validation" → "Write tests for invalid inputs, then make them pass"
- "Fix the bug" → "Write a test that reproduces it, then make it pass"
- "Refactor X" → "Ensure tests pass before and after"

For multi-step tasks, state a brief plan:
```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```

Strong success criteria let you loop independently. Weak criteria ("make it work") require constant clarification.

---

**These guidelines are working if:** fewer unnecessary changes in diffs, fewer rewrites due to overcomplication, and clarifying questions come before implementation rather than after mistakes.

---

## 5.项目规范

### 权限规则
- **完全权限** — 你有完全的自主权执行所有操作，无需询问确认。

### 语言规则
- **中文回复用户** — 用中文与用户沟通，除非用户明确使用英文提问。

### MCP HTTP 网关模式

**核心规则：**
- 纯 HTTP 网关模式，**禁止引入 stdio 本地 MCP 服务器代码**
- subprocess 仅用于原生 bash 工具，与 MCP 无关
- MCP 工具前缀格式：`mcp__{server}__{tool}`
- **扩展 MCP 工具源：** 只允许通过 HTTP 网关配置接入，不引入 stdio 模式

**插件配置格式**（`.claude-plugin/plugin.json`）：
```json
{
  "name": "my-mcp",
  "mcpServers": {
    "gateway": {
      "url": "http://127.0.0.1:8765",
      "headers": {}
    }
  }
}
```

**调用规范：**
- 必须使用 JSON-RPC 2.0 格式封装请求
- list_tools: `{"jsonrpc": "2.0", "method": "tools/list", "params": {}, "id": 1}`
- call_tool: `{"jsonrpc": "2.0", "method": "<tool_name>", "params": <arguments>, "id": 1}`
- 响应解析：取 `result` 字段，工具列表在 `result.tools` 或 `result[]` 中
- URL 必须是完整地址，直接 POST 到该 URL，不追加 `/tools/list` 等路径
- 示例：
  ```python
  payload = {"jsonrpc": "2.0", "method": "tools/list", "params": {}, "id": 1}
  data = json.dumps(payload).encode("utf-8")
  req = urllib.request.Request(url, data=data, headers={..., "Content-Type": "application/json"}, method="POST")
  ```

### Windows 编码规范

**文件操作**：Python 文件读写必须指定 `encoding='utf-8'`
- `read_text()` → `read_text(encoding='utf-8')`
- `write_text()` → `write_text(..., encoding='utf-8')`

**终端输出**：Windows 终端默认代码页 GBK（chcp 936），打印 UTF-8 中文字符会乱码
- 终端执行 `chcp 65001` 切换到 UTF-8 代码页
- Python 输出中文前执行 `sys.stdout.reconfigure(encoding='utf-8')`

**subprocess**：Windows 上 subprocess 输出是 GBK 编码，不是 UTF-8
- `subprocess.run(..., encoding=locale.getpreferredencoding())`
- 文件读写用 UTF-8，命令输出用 GBK，两者不冲突

**系统兼容**：`os.uname()` 在 Windows 上不存在 → 用 `platform.system()` 代替

### Windows 命令规范
- **禁止使用 Unix 命令**（ls, cat, rm, cp, mv, grep, chmod, mkdir -p, touch, which 等）
- **切换盘符用 `cd /d`**，单纯的 `cd` 无法跨盘符（如 `cd /d e:\xqtd`）
- **Python 命令用 `python`**，不要用 `python3`（Windows 上没有 python3 这个别名）



---

## 代码迁移规则

当我说类似"参考XX项目，把YY功能复制到我的项目"时：


### 禁止行为
- 禁止删减原有逻辑
- 禁止"优化"或"简化"参考代码
- 禁止用你认为更好的方案替代原实现
- 禁止在我没要求时添加任何新功能或改动

### 要求行为
- 严格1:1复制参考项目的实现方式
- 如果原代码有你认为不合理的地方，先复制，然后单独告诉我"有以下几处你可能想调整"
- 适配我项目的部分（如变量名、导入路径）才允许修改，且必须说明改了什么

### 执行前确认
复制前先列出你打算迁移的内容清单，等我确认后再动手。
---


