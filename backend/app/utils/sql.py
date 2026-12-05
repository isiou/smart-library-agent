"""SQL 查询表达式构造辅助函数"""

from sqlalchemy import case


def escape_like(value: str) -> str:
    """转义 SQL LIKE 通配符字符

    Args:
        value: 原始查询字符串

    Returns:
        文本结果
    """
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def like_pattern(value: str) -> str:
    """构造包含两端通配符的安全 LIKE 匹配模式

    Args:
        value: 原始查询字符串

    Returns:
        文本结果
    """
    return f"%{escape_like(value)}%"


def severity_rank(column):
    """构造告警级别枚举排序 SQL CASE 表达式

    Args:
        column: 告警级别列对象

    Returns:
        处理结果
    """
    return case(
        (column == "high", 0),
        (column == "medium", 1),
        (column == "info", 2),
        else_=3,
    )
