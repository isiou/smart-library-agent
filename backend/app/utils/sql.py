"""SQL 辅助函数。"""


def escape_like(value: str) -> str:
    """转义用户输入里的 SQL LIKE 通配符 % 与 _。"""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
