"""
API 重试与退避 —— 对齐 Claude Code withRetry.ts。

源文件: src/services/api/withRetry.ts

对应关系:
  - DEFAULT_MAX_RETRIES / BASE_DELAY_MS  → 同名常量
  - getRetryDelay()                      → get_retry_delay()
  - shouldRetry()                        → should_retry()
  - withRetry()                          → with_retry()

核心策略（对齐源码 line 523-541 / 689-780）:
  1. 指数退避 BASE_DELAY_MS * 2^(attempt-1)，上限 MAX_DELAY_S
  2. 叠加 25% 随机 jitter，避免多 agent 同时重试打同一个尖峰
  3. 优先服从服务端 retry-after 响应头
  4. 按错误类型分流：网络/超时/429/5xx 重试，4xx 语义错误不重试
"""

import asyncio
import random
from typing import Awaitable, Callable, Optional, TypeVar

import anthropic

T = TypeVar("T")


# ---- 常量（对应 withRetry.ts:51-54） ----
DEFAULT_MAX_RETRIES = 10
BASE_DELAY_S = 0.5          # 源码 BASE_DELAY_MS = 500
MAX_DELAY_S = 32.0          # 退避上限
JITTER_RATIO = 0.25         # 源码同样是 25% jitter


def should_retry(err: Exception) -> bool:
    """
    对应 shouldRetry() —— 判断该错误是否值得重试。

    重试:
      - 连接错误 / 超时（网络抖动、keep-alive socket 失效）
      - 429 限流（服务端会给 retry-after）
      - 408 超时 / 409 冲突 / 5xx 服务端错误（含 529 过载）

    不重试:
      - 401/403 鉴权错误 —— 静态 API key 重试多少次都不会变好
        （源码对 401 会重试，因为它要走 OAuth token 刷新；mini-agent 没有
          token 刷新链路，所以这里改为不重试，避免浪费 10 次退避）
      - 400 参数错误 —— 包括 prompt too long，那条路由给 compact 处理
      - 404 模型不存在
    """
    if isinstance(err, (anthropic.APIConnectionError, anthropic.APITimeoutError)):
        return True

    status = getattr(err, "status_code", None)
    if status is None:
        return False
    if status == 429:
        return True
    if status in (408, 409):
        return True
    return status >= 500


def _get_retry_after(err: Exception) -> Optional[float]:
    """从响应头读取服务端指定的重试等待时间（对应源码对 retry-after 的服从）"""
    response = getattr(err, "response", None)
    headers = getattr(response, "headers", None)
    if not headers:
        return None
    raw = headers.get("retry-after")
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except (TypeError, ValueError):
        return None  # 忽略 HTTP-date 格式，退回本地退避


def get_retry_delay(attempt: int, err: Exception) -> float:
    """
    对应 getRetryDelay() —— 计算第 attempt 次重试前的等待秒数。

    attempt 从 1 开始：1 → 0.5s, 2 → 1s, 3 → 2s ... 上限 32s，再加 jitter。
    服务端给了 retry-after 就直接服从，不叠 jitter。
    """
    retry_after = _get_retry_after(err)
    if retry_after is not None:
        return retry_after

    delay = min(BASE_DELAY_S * (2 ** (attempt - 1)), MAX_DELAY_S)
    return delay * (1 + random.random() * JITTER_RATIO)


async def with_retry(
    fn: Callable[[], Awaitable[T]],
    max_retries: int = DEFAULT_MAX_RETRIES,
    on_retry: Optional[Callable[[int, float, Exception], None]] = None,
) -> T:
    """
    对应 withRetry() —— 带指数退避的重试包装。

    fn 是一个无参 async 工厂（每次重试重新调用），失败超过 max_retries 次
    后把最后一个异常原样抛出，交给上层决定是崩溃还是降级。

    on_retry(attempt, delay, err) 用于把重试事件透出到 UI/日志。
    """
    attempt = 0
    while True:
        try:
            return await fn()
        except Exception as err:
            attempt += 1
            if attempt > max_retries or not should_retry(err):
                raise
            delay = get_retry_delay(attempt, err)
            if on_retry:
                on_retry(attempt, delay, err)
            await asyncio.sleep(delay)
