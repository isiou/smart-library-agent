"""模型服务可用性异常判定"""

from __future__ import annotations

import httpx
from ollama import ResponseError


def is_model_unavailable_error(exc: BaseException) -> bool:
    """判断异常是否属于模型服务连接、超时或协议响应错误

    Args:
        exc: 待判定的异常实例

    Returns:
        布尔结果
    """
    return isinstance(exc, (httpx.HTTPError, TimeoutError, ConnectionError, ResponseError))
