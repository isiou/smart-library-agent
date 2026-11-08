"""SQL 辅助函数。"""

from sqlalchemy import case


def escape_like(value: str) -> str:
    """转义用户输入里的 SQL LIKE 通配符 % 与 _。"""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def like_pattern(value: str) -> str:
    """构造已转义的 `%value%` LIKE 模式。

    与 `escape_like` 同处一个模块：LIKE 的转义与模式拼装是一件事的两步，
    分开存放会让新代码只导入其一，退回手工 `f"%{escape_like(...)}%"` 的旧写法。
    """
    return f"%{escape_like(value)}%"


def severity_rank(column):
    """给 severity 字符串列生成级别排序表达式（high、medium、info、其它）。

    直接按字符串列排序走的是字典序：`.desc()` 得到 medium, info, high（high 垫底），
    升序得到 high, info, medium（medium 落在 info 之后）。两个洞察服务共用这一份，
    不要各写一套 `case(...)`。
    """
    return case(
        (column == "high", 0),
        (column == "medium", 1),
        (column == "info", 2),
        else_=3,
    )
