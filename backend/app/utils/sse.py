"""SSE 帧构造。"""

import json


def sse_event(event: str, data: dict | str) -> str:
    """构造一帧 SSE 文本。

    Args:
        event: 事件名。
        data: 载荷，`dict` 会先序列化成 JSON。
    """
    if isinstance(data, dict):
        data = json.dumps(data, ensure_ascii=False)
    # SSE 规范：多行 data 要拆成多个 data: 行，否则载荷里的换行会被当成帧边界。
    if isinstance(data, str) and "\n" in data:
        lines = data.split("\n")
        body = "\n".join(f"data: {line}" for line in lines)
        return f"event: {event}\n{body}\n\n"
    return f"event: {event}\ndata: {data}\n\n"
