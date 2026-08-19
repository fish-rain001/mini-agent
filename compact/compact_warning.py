"""
Compact Warning 状态管理 —— 1:1 复刻 cc-haha-main compactWarningState.ts

追踪"距离 autocompact 还剩多少上下文"的警告是否应被抑制。
压缩成功后立即抑制，因为没有准确的 token 计数（需等下一次 API 响应）。
下一次压缩尝试开始时清除抑制。

cc-haha-main 中 compactWarningHook.ts 是 React hook 包装器，
这里仅实现底层的状态管理（mini-agent 无 UI 层）。
"""

from threading import Lock


class CompactWarningState:
    """
    对应 compactWarningStore (createStore<boolean>)

    追踪压缩警告的抑制状态。
    线程安全——可能被 Agent Loop 和 transcript 系统同时访问。
    """

    def __init__(self):
        self._suppressed = False
        self._lock = Lock()

    def is_suppressed(self) -> bool:
        """对应 getState() —— 当前是否抑制警告"""
        with self._lock:
            return self._suppressed

    def suppress(self) -> None:
        """
        对应 suppressCompactWarning()

        压缩成功后调用——抑制警告直到下一次 API 响应返回准确的 token 计数。
        """
        with self._lock:
            self._suppressed = True

    def clear(self) -> None:
        """
        对应 clearCompactWarningSuppression()

        新一轮压缩尝试开始时调用——允许警告再次显示。
        """
        with self._lock:
            self._suppressed = False

    def reset(self) -> None:
        """完全重置状态"""
        with self._lock:
            self._suppressed = False


# 全局单例
_compact_warning = CompactWarningState()


def get_compact_warning_state() -> CompactWarningState:
    """获取全局 compact warning 状态"""
    return _compact_warning


def should_warn_before_compact(estimated_tokens: int, threshold: int) -> bool:
    """
    检查是否应该警告用户即将触发 autocompact。

    仅在以下情况发出警告:
      1. 警告未被抑制
      2. 当前 token 估算值超过阈值（但未达到 autocompact 触发点）
    """
    if _compact_warning.is_suppressed():
        return False

    # 当 token 数超过阈值的 80% 时发出预警
    warn_threshold = int(threshold * 0.8)
    return estimated_tokens >= warn_threshold
