from datetime import datetime, timezone, timedelta

from langchain_core.tools import tool

BEIJING_TZ = timezone(timedelta(hours=8))

WEEKDAY_NAMES = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]


@tool
def get_current_datetime() -> str:
    """获取当前日期、时间和星期。当用户询问'今天几号'、'现在几点'、'今天星期几'、
    '现在是几月'、或需要基于当前时间计算借阅期限时使用。"""
    now = datetime.now(BEIJING_TZ)
    weekday = WEEKDAY_NAMES[now.weekday()]
    return (
        f"当前北京时间: {now.strftime('%Y年%m月%d日')} {weekday} "
        f"{now.strftime('%H:%M:%S')}"
    )


get_current_datetime_tool = get_current_datetime
