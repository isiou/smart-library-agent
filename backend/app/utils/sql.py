"""SQL 辅助函数。"""

from sqlalchemy import case


def escape_like(value: str) -> str:
    """转义用户输入里的 SQL LIKE 通配符 % 与 _。

    Args:
        value: 用户输入原文。
    """
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def like_pattern(value: str) -> str:
    """构造已转义的 `%value%` LIKE 模式。

    Args:
        value: 用户输入原文。
    """
    return f"%{escape_like(value)}%"


def severity_rank(column):
    """给 severity 字符串列生成级别排序表达式（high、medium、info、其它），避免字典序错排。

    Args:
        column: severity 字符串列。
    """
    return case(
        (column == "high", 0),
        (column == "medium", 1),
        (column == "info", 2),
        else_=3,
    )
