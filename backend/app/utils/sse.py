"""Server-Sent Events 响应帧格式化"""

import json


def sse_event(event: str, data: dict | str) -> str:
    """序列化并构造符合 SSE 规范的事件帧文本

    Args:
        event: 事件类型名称
        data: 事件载荷（字典自动序列化为 JSON）

    Returns:
        文本结果
    """
    if isinstance(data, dict):
        data = json.dumps(data, ensure_ascii=False)
    # 拆分多行载荷为连续 data 行以避免破坏帧边界
    if isinstance(data, str) and "\n" in data:
        lines = data.split("\n")
        body = "\n".join(f"data: {line}" for line in lines)
        return f"event: {event}\n{body}\n\n"
    return f"event: {event}\ndata: {data}\n\n"
