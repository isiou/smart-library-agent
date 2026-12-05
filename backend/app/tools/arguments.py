"""工具入参清理与异常边界"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from functools import wraps


logger = logging.getLogger(__name__)


def tool_guard(
    message: str,
) -> Callable[[Callable[..., Awaitable[str]]], Callable[..., Awaitable[str]]]:
    """为工具添加统一异常边界

    Args:
        message: 异常时的固定提示

    Returns:
        处理结果
    """

    def decorator(func: Callable[..., Awaitable[str]]) -> Callable[..., Awaitable[str]]:
        """decorator信息

        Args:
            func: 参数值

        Returns:
            处理结果
        """

        @wraps(func)
        async def wrapper(*args, **kwargs) -> str:
            """wrapper信息

            Args:
                args: 参数参数
                kwargs: 参数参数

            Returns:
                文本结果
            """
            try:
                return await func(*args, **kwargs)
            except Exception:
                logger.exception("tool %s failed", func.__name__)
                return message

        return wrapper

    return decorator


def clean_text(value: object, *, max_chars: int = 200) -> str:
    """将入参转为去空白的限长字符串

    Args:
        value: 原始入参
        max_chars: 截断上限

    Returns:
        文本结果
    """
    return str(value or "").strip()[:max_chars]


def clamp_int(value: object, *, default: int, minimum: int, maximum: int) -> int:
    """将入参转为闭区间整数

    Args:
        value: 原始入参
        default: 非法值默认值
        minimum: 下界
        maximum: 上界

    Returns:
        整数结果
    """
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(minimum, min(number, maximum))
