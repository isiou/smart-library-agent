import json


def sse_event(event: str, data: dict | str) -> str:
    if isinstance(data, dict):
        data = json.dumps(data, ensure_ascii=False)
    # SSE spec: split multiline data into separate data: lines
    if isinstance(data, str) and "\n" in data:
        lines = data.split("\n")
        body = "\n".join(f"data: {line}" for line in lines)
        return f"event: {event}\n{body}\n\n"
    return f"event: {event}\ndata: {data}\n\n"
