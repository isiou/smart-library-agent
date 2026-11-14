"""模型服务异常归类：判断异常是否属于模型服务不可用一类。"""

from __future__ import annotations

import httpx
from ollama import ResponseError


def is_model_unavailable_error(exc: BaseException) -> bool:
    """判断异常是否为模型 API 连不上、超时或返回错误响应。

    Args:
        exc: 待判断的异常。
    """
    return isinstance(exc, (httpx.HTTPError, TimeoutError, ConnectionError, ResponseError))
