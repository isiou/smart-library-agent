"""日期时间工具：返回当前北京时间、日期与星期。"""

from datetime import datetime, timedelta, timezone

from langchain_core.tools import tool


BEIJING_TZ = timezone(timedelta(hours=8))

WEEKDAY_NAMES = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]


@tool
def get_current_datetime() -> str:
    """
    工具作用：获取当前北京时间、日期与星期。
    使用条件：读者询问当前时间，或问题涉及“最近、近期、本周、现在”等相对日期与以今天为基准的计算时调用；笼统询问活动、讲座或通知时也要先取当前北京时间，再判断哪些内容属于近期。历史日期与活动时间以工具或数据返回为准，不要用本工具推断。
    参数与可选：无参数。
    返回值：返回一行中文文本，包含北京时间的年月日、星期与时分秒。
    失败与边界：只读系统时钟，不提供时区换算、历史时间或未来时间。
    """
    now = datetime.now(BEIJING_TZ)
    weekday = WEEKDAY_NAMES[now.weekday()]
    return f"当前北京时间：{now.strftime('%Y年%m月%d日')} {weekday} {now.strftime('%H:%M:%S')}"


get_current_datetime_tool = get_current_datetime
