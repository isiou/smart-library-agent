from datetime import datetime, timedelta, timezone

from langchain_core.tools import tool


BEIJING_TZ = timezone(timedelta(hours=8))

WEEKDAY_NAMES = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]


@tool
def get_current_datetime() -> str:
    """
    获取当前系统环境下的标准日期、时间和星期，以北京时间为基准。
    当用户询问类似「今天几号」、「现在几点」、「今天星期几」、「最近...」，或需要以此为基准，如查询最近新闻、新书、推算“借阅期限应还日期”等任何与时间有关的操作时，无条件调用此工具以获取真实时间保障准确性。
    """
    now = datetime.now(BEIJING_TZ)
    weekday = WEEKDAY_NAMES[now.weekday()]
    return f"当前北京时间: {now.strftime('%Y年%m月%d日')} {weekday} {now.strftime('%H:%M:%S')}"


get_current_datetime_tool = get_current_datetime
