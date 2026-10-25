"""日期时间工具：返回当前北京时间、日期与星期。"""

from datetime import datetime, timedelta, timezone

from langchain_core.tools import tool


BEIJING_TZ = timezone(timedelta(hours=8))

WEEKDAY_NAMES = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]


@tool
def get_current_datetime() -> str:
    """用途：获取当前北京时间、日期与星期。
    适用：用户问当前时间，或问题涉及「近期 / 本周」等相对日期与以今天为基准的计算。
    不适用：历史日期或活动时间以工具与数据返回为准，不要用本工具推断。
    参数：无。
    返回：ISO 日期、星期与时间。
    边界：只读系统时钟，不提供时区换算之外的信息。
    """
    now = datetime.now(BEIJING_TZ)
    weekday = WEEKDAY_NAMES[now.weekday()]
    return f"当前北京时间: {now.strftime('%Y年%m月%d日')} {weekday} {now.strftime('%H:%M:%S')}"


get_current_datetime_tool = get_current_datetime
