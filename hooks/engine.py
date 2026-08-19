"""
Hook 执行引擎 —— 对应 cc-haha src/utils/hooks.ts

核心函数:
  - execute_hooks(): 执行匹配的 hook，返回异步生成器
  - exec_command_hook(): 执行 shell 命令
  - exec_prompt_hook(): LLM 评估
  - exec_http_hook(): HTTP 请求
  - exec_agent_hook(): 子 Agent
"""

import asyncio
import json
import re
from typing import Any, AsyncGenerator, Dict, List, Optional

from .types import (
    HookCommand,
    HookCommandType,
    HookDecision,
    HookEvent,
    HookInput,
    HookMatcher,
    HookOutput,
    HookResult,
)


# ═══════════════════════════════════════════════════════════════════
# execute_hooks() —— 对应 cc-haha executeHooks()
# ═══════════════════════════════════════════════════════════════════

async def execute_hooks(
    event: HookEvent,
    hook_input: HookInput,
    hook_matchers: List[HookMatcher],
    match_query: str = "",
    working_dir: str = ".",
    abort_signal: Optional[asyncio.Event] = None,
    api_config: Optional[Dict[str, str]] = None,
    tool_registry=None,
    config=None,
) -> AsyncGenerator[HookResult, None]:
    """
    执行匹配的 hook —— 对应 cc-haha executeHooks()。

    流程:
      1. 找到 matcher 匹配 match_query 的 HookMatcher
      2. 展开所有 HookCommand
      3. 逐个检查 if 条件
      4. 逐个执行（async 的异步执行）
      5. yield HookResult
    """
    if not hook_matchers:
        return

    # 1. 找到匹配的 HookMatcher
    matching = []
    for hm in hook_matchers:
        if _matcher_matches(hm.matcher, match_query):
            matching.append(hm)

    if not matching:
        return

    # 2. 展开所有 HookCommand
    all_commands: List[HookCommand] = []
    for hm in matching:
        all_commands.extend(hm.hooks)

    # 3. 逐个执行
    for cmd in all_commands:
        if abort_signal and abort_signal.is_set():
            break

        # if 条件过滤
        if cmd.if_condition and not _check_if(cmd.if_condition, hook_input):
            continue

        try:
            if cmd.async_mode:
                asyncio.create_task(_run_async(cmd, event, hook_input, working_dir, api_config, tool_registry, config))
                continue

            result = await _exec_single(cmd, event, hook_input, working_dir,
                                        abort_signal, api_config, tool_registry, config)

            if result is not None and result.output is not None:
                yield result
                decision = result.output.decision
                if decision and decision.behavior in ("allow", "deny", "block"):
                    if decision.behavior == "block":
                        return
                    return  # allow/deny 也停（第一个有效决策）

        except Exception:
            continue


# ═══════════════════════════════════════════════════════════════════
# 执行单个 hook
# ═══════════════════════════════════════════════════════════════════

async def _exec_single(
    cmd: HookCommand,
    event: HookEvent,
    hook_input: HookInput,
    working_dir: str,
    abort_signal: Optional[asyncio.Event],
    api_config: Optional[Dict[str, str]],
    tool_registry=None,
    config=None,
) -> Optional[HookResult]:

    if cmd.type == HookCommandType.COMMAND:
        return await _exec_command(cmd, event, hook_input, working_dir)
    elif cmd.type == HookCommandType.PROMPT:
        return await _exec_prompt(cmd, event, hook_input, api_config)
    elif cmd.type == HookCommandType.AGENT:
        return await _exec_agent(cmd, event, hook_input, working_dir, tool_registry, config)
    elif cmd.type == HookCommandType.HTTP:
        return await _exec_http(cmd, event, hook_input)
    return None


# ═══════════════════════════════════════════════════════════════════
# Command Hook
# ═══════════════════════════════════════════════════════════════════

async def _exec_command(
    cmd: HookCommand,
    event: HookEvent,
    hook_input: HookInput,
    working_dir: str,
) -> Optional[HookResult]:
    """执行 shell 命令 hook —— 对应 cc-haha execCommandHook()"""
    input_json = _build_input_json(event, hook_input)

    try:
        process = await asyncio.create_subprocess_shell(
            cmd.command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=working_dir,
        )

        try:
            stdout_bytes, _ = await asyncio.wait_for(
                process.communicate(input=input_json.encode("utf-8")),
                timeout=cmd.timeout,
            )
        except asyncio.TimeoutError:
            try:
                process.kill()
            except Exception:
                pass
            return HookResult(error="timeout")

        if process.returncode != 0 and process.returncode is not None:
            return None

        stdout_str = stdout_bytes.decode("utf-8", errors="replace").strip()
        if not stdout_str:
            return None

        output = _parse_output(stdout_str)
        if output:
            return HookResult(hook_event=event, output=output)

    except Exception:
        pass

    return None


# ═══════════════════════════════════════════════════════════════════
# Prompt Hook
# ═══════════════════════════════════════════════════════════════════

async def _exec_prompt(
    cmd: HookCommand,
    event: HookEvent,
    hook_input: HookInput,
    api_config: Optional[Dict[str, str]],
) -> Optional[HookResult]:
    """LLM 评估 hook —— 对应 cc-haha execPromptHook()"""
    if not api_config or not api_config.get("api_key"):
        return None

    input_str = _build_input_json(event, hook_input)
    prompt = cmd.prompt.replace("$ARGUMENTS", input_str)

    try:
        import anthropic

        client = anthropic.AsyncAnthropic(
            api_key=api_config["api_key"],
            base_url=api_config.get("base_url") or None,
        )

        response = await asyncio.wait_for(
            client.messages.create(
                model=cmd.model or api_config.get("model_id", ""),
                max_tokens=512,
                system="你是权限决策助手。分析输入并返回 JSON 决策。",
                messages=[{"role": "user", "content": prompt}],
            ),
            timeout=cmd.timeout,
        )

        for block in response.content:
            if block.type == "text":
                output = _parse_output(block.text)
                if output:
                    return HookResult(hook_event=event, output=output)

    except Exception:
        pass

    return None


# ═══════════════════════════════════════════════════════════════════
# Agent Hook
# ═══════════════════════════════════════════════════════════════════

async def _exec_agent(
    cmd: HookCommand,
    event: HookEvent,
    hook_input: HookInput,
    working_dir: str,
    tool_registry=None,
    config=None,
) -> Optional[HookResult]:
    """子 Agent hook —— 对应 cc-haha execAgentHook()"""
    if not tool_registry or not config:
        return None

    input_str = _build_input_json(event, hook_input)
    prompt = cmd.prompt.replace("$ARGUMENTS", input_str)

    try:
        from agent.loop import AgentLoop

        sub_loop = AgentLoop(config, tool_registry)
        all_output = []

        async for chunk in asyncio.wait_for(
            _run_sub_agent(sub_loop, prompt),
            timeout=cmd.timeout,
        ):
            all_output.append(chunk)

        full = "".join(all_output)
        output = _parse_output(full)
        if output:
            return HookResult(hook_event=event, output=output)

    except asyncio.TimeoutError:
        return HookResult(error="timeout")
    except Exception:
        pass

    return None


async def _run_sub_agent(sub_loop, prompt: str) -> AsyncGenerator[str, None]:
    async for chunk in sub_loop.run(user_message=prompt):
        yield chunk


# ═══════════════════════════════════════════════════════════════════
# HTTP Hook
# ═══════════════════════════════════════════════════════════════════

async def _exec_http(
    cmd: HookCommand,
    event: HookEvent,
    hook_input: HookInput,
) -> Optional[HookResult]:
    """HTTP hook —— 对应 cc-haha execHttpHook()"""
    import urllib.request

    input_json = _build_input_json(event, hook_input)
    data = input_json.encode("utf-8")

    try:
        req = urllib.request.Request(
            cmd.url,
            data=data,
            headers={"Content-Type": "application/json", **cmd.headers},
            method="POST",
        )

        response = await asyncio.get_event_loop().run_in_executor(
            None,
            lambda: urllib.request.urlopen(req, timeout=cmd.timeout)
        )

        body = response.read().decode("utf-8")
        output = _parse_output(body)
        if output:
            return HookResult(hook_event=event, output=output)

    except Exception:
        pass

    return None


# ═══════════════════════════════════════════════════════════════════
# 异步 hook
# ═══════════════════════════════════════════════════════════════════

async def _run_async(cmd, event, hook_input, working_dir, api_config, tool_registry, config):
    try:
        await _exec_single(cmd, event, hook_input, working_dir, None, api_config, tool_registry, config)
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════════════
# Matcher 匹配 —— 对应 cc-haha matchesPattern
# ═══════════════════════════════════════════════════════════════════

def _matcher_matches(matcher_pattern: str, query: str) -> bool:
    """matcher 匹配逻辑"""
    if not matcher_pattern:
        return True
    if "|" in matcher_pattern:
        return any(query == p.strip() for p in matcher_pattern.split("|"))
    if matcher_pattern.startswith("^"):
        return bool(re.match(matcher_pattern, query))
    return query == matcher_pattern


# ═══════════════════════════════════════════════════════════════════
# if 条件过滤
# ═══════════════════════════════════════════════════════════════════

def _check_if(if_condition: str, hook_input: HookInput) -> bool:
    """检查 if 条件 —— 权限规则语法 "Bash(git *)" """
    import fnmatch

    match = re.match(r'^(\w+)\(([^)]*)\)$', if_condition)
    if not match:
        return True

    cond_tool = match.group(1)
    cond_content = match.group(2).strip()

    if cond_tool != hook_input.tool_name:
        return False

    if not cond_content:
        return True

    content = ""
    if hook_input.tool_name == "Bash":
        content = hook_input.tool_input.get("command", "")
    elif hook_input.tool_name in ("Write", "Edit", "Read"):
        content = hook_input.tool_input.get("file_path", "")

    return fnmatch.fnmatch(content, cond_content)


# ═══════════════════════════════════════════════════════════════════
# 构建输入/解析输出
# ═══════════════════════════════════════════════════════════════════

def _build_input_json(event: HookEvent, hook_input: HookInput) -> str:
    """构建传给 hook 的 JSON"""
    data = {
        "hook_event_name": event.value,
        "session_id": hook_input.session_id,
        "transcript_path": hook_input.transcript_path,
        "cwd": hook_input.cwd,
        "permission_mode": hook_input.permission_mode,
        "tool_name": hook_input.tool_name,
        "tool_input": hook_input.tool_input,
        "tool_use_id": hook_input.tool_use_id,
        "user_prompt": hook_input.user_prompt,
        "stop_hook_active": hook_input.stop_hook_active,
    }
    return json.dumps(data, ensure_ascii=False, default=str)


def _parse_output(stdout: str) -> Optional[HookOutput]:
    """解析 hook 的 stdout JSON —— 支持 cc-haha 格式和简化格式"""
    if not stdout.strip():
        return None

    # 尝试提取 JSON（可能在 markdown 代码块或普通文本中）
    text = stdout.strip()
    if "```" in text:
        lines = text.split("\n")
        json_lines = []
        in_json = False
        for line in lines:
            if line.startswith("```") and not in_json:
                in_json = True
                continue
            elif line.startswith("```") and in_json:
                break
            if in_json:
                json_lines.append(line)
        if json_lines:
            text = "\n".join(json_lines)

    if "{" in text:
        text = text[text.index("{"):text.rindex("}") + 1]

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None

    # cc-haha 格式: hookSpecificOutput.decision
    decision = None
    if "hookSpecificOutput" in data:
        hs = data["hookSpecificOutput"]
        if "decision" in hs:
            d = hs["decision"]
            decision = HookDecision(
                behavior=d.get("behavior", ""),
                message=d.get("message", ""),
                updated_input=d.get("updatedInput"),
                updated_permissions=d.get("updatedPermissions", []),
                interrupt=d.get("interrupt", False),
            )
    elif "behavior" in data:
        decision = HookDecision(behavior=data.get("behavior", ""))

    if decision and decision.behavior:
        return HookOutput(
            decision=decision,
            system_message=data.get("systemMessage", ""),
            continue_=data.get("continue", True),
            stop_reason=data.get("stopReason", ""),
            suppress_output=data.get("suppressOutput", False),
        )

    return None
