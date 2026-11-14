"""工具入参的通用清理、边界处理与异常兜底。"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from functools import wraps


logger = logging.getLogger(__name__)


def tool_guard(message: str) -> Callable[[Callable[..., Awaitable[str]]], Callable[..., Awaitable[str]]]:
    """为工具增加统一异常边界，未捕获异常写日志并返回固定提示。

    Args:
        message: 异常时返回给模型的固定提示。
    """

    def decorator(func: Callable[..., Awaitable[str]]) -> Callable[..., Awaitable[str]]:
        @wraps(func)
        async def wrapper(*args, **kwargs) -> str:
            try:
                return await func(*args, **kwargs)
            except Exception:
                logger.exception("tool %s failed", func.__name__)
                return message

        return wrapper

    return decorator


def clean_text(value: object, *, max_chars: int = 200) -> str:
    """把入参转为去空白、限长的字符串。

    Args:
        value: 原始入参。
        max_chars: 截断上限。
    """
    return str(value or "").strip()[:max_chars]


def clamp_int(value: object, *, default: int, minimum: int, maximum: int) -> int:
    """把入参转为闭区间内的整数，非法值使用默认值。

    Args:
        value: 原始入参。
        default: 非法值时的默认值。
        minimum: 下界。
        maximum: 上界。
    """
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(minimum, min(number, maximum))
