"""活动时间地点主办方与类型的规则抽取及证据校验"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta

from app.services.activity.common import EVIDENCE_FIELDS
from app.utils.datetimes import now_local_naive


logger = logging.getLogger(__name__)

_DATE_PATTERNS = [
    re.compile(r"(20\d{2})\s*[-/年]\s*(\d{1,2})\s*[-/月]\s*(\d{1,2})\s*日?"),
    re.compile(r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*日"),
]
# 支持的时间书写格式样例
_TIME_PATTERNS = [
    re.compile(r"(\d{1,2})\s*[:：]\s*(\d{2})"),
    re.compile(r"(上午|下午|晚上|中午|早上)?\s*(\d{1,2})\s*[点時时](?:(\d{1,2})分?|半)?"),
]
# 正则交替项按长度降序排列
_LOCATION = re.compile(r"(?:活动地点|举办地点|活动地址|地\s*点|地\s*址)\s*[:：]?\s*([^\n，,。；;]{2,40})")
_ORGANIZER = re.compile(r"(?:主办单位|承办单位|组织单位|主办方|主\s*办)\s*[:：]?\s*([^\n，,。；;]{2,40})")
_RANGE = re.compile(
    r"(20\d{2})\s*[-/年]\s*(\d{1,2})\s*[-/月]\s*(\d{1,2})\s*日?\s*[-—~至到]\s*"
    r"(?:(20\d{2})\s*[-/年]\s*(\d{1,2})\s*[-/月]\s*)?(\d{1,2})\s*日?"
)


def parse_datetime_hint(text: str, *, today: datetime | None = None) -> datetime | None:
    """抽取正文中的首个活动日期时间

    Args:
        text: 活动正文
        today: 补全年份的基准日期

    Returns:
        处理结果
    """
    if not text:
        return None
    now = today or now_local_naive()
    head = text[:2000]  # 限定日期搜索的正文前缀长度

    year, month, day = None, None, None
    m = _RANGE.search(head)
    if m:
        year = int(m.group(1))
        month = int(m.group(2))
        day = int(m.group(3))
    else:
        for pattern in _DATE_PATTERNS:
            m = pattern.search(head)
            if not m:
                continue
            groups = m.groups()
            if len(groups) == 3:
                year, month, day = int(groups[0]), int(groups[1]), int(groups[2])
            else:
                month, day = int(groups[0]), int(groups[1])
            break

    if month is None or day is None:
        return None
    if year is None:
        # 为缺省年份的日期补全年份
        year = now.year
        with_year = _safe_dt(year, month, day)
        if with_year and with_year < now - timedelta(days=1):
            year += 1

    hour, minute = 0, 0
    for pattern in _TIME_PATTERNS:
        tm = pattern.search(head)
        if not tm:
            continue
        groups = tm.groups()
        if len(groups) == 2:
            hour, minute = int(groups[0]), int(groups[1])
        else:
            marker, h, mm = groups
            hour = int(h)
            if mm == "半" or tm.group(0).endswith("半"):
                minute = 30
            elif mm:
                minute = int(mm)
            if marker in ("下午", "晚上") and hour < 12:
                hour += 12
            elif marker == "中午" and hour < 12:
                hour = 12
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            break
        hour, minute = 0, 0

    return _safe_dt(year, month, day, hour, minute)


def _safe_dt(year: int, month: int, day: int, hour: int = 0, minute: int = 0):
    """由年月日构造日期时间"""
    try:
        return datetime(year, month, day, hour, minute)
    except ValueError:
        return None


def parse_location(text: str) -> str:
    """从正文抽取活动地点

    Args:
        text: 文本结果

    Returns:
        文本结果
    """
    m = _LOCATION.search(text or "")
    return m.group(1).strip() if m else ""


def parse_organizer(text: str) -> str:
    """从正文抽取主办方

    Args:
        text: 文本结果

    Returns:
        文本结果
    """
    m = _ORGANIZER.search(text or "")
    return m.group(1).strip() if m else ""


def guess_kind(title: str, text: str = "") -> str:
    """按关键词判定活动类型

    Args:
        title: 文本结果
        text: 文本结果

    Returns:
        文本结果
    """
    blob = f"{title or ''} {text or ''}"
    for kind, words in (
        ("讲座", ("讲座", "讲坛", "报告会", "沙龙", "论坛", "分享会")),
        ("展览", ("展览", "展出", "展陈", "特展")),
        ("读书会", ("读书会", "共读", "书友", "阅读分享")),
        ("培训", ("培训", "工作坊", "讲座培训", "实操", "课堂")),
        ("竞赛", ("竞赛", "比赛", "大赛", "挑战赛")),
    ):
        if any(w in blob for w in words):
            return kind
    return "其他"


def extract_activity_fields(article: dict, *, today: datetime | None = None) -> dict:
    """将抓取文章转换为活动字段与待核对清单

    Args:
        article: 字典结果
        today: 参数值

    Returns:
        字典结果
    """
    title = (article.get("title") or "").strip() or "未命名活动"
    content = article.get("content") or ""
    blob = f"{title}\n{content}"

    start = parse_datetime_hint(blob, today=today)
    location = parse_location(blob)
    organizer = parse_organizer(blob)

    # 记录未抽取成功的字段供核对
    missing = []
    if start is None:
        missing.append("时间")
    if not location:
        missing.append("地点")
    if not organizer:
        missing.append("主办方")

    summary = re.sub(r"\s+", " ", content).strip()[:200]
    return {
        "title": title[:300],
        "summary": summary,
        "content": content,
        "start_at": start,
        "location": location[:200],
        "organizer": organizer[:200],
        "kind": guess_kind(title, content),
        "source_url": (article.get("url") or "")[:500],
        "cover_image_url": (article.get("cover_image_url") or "")[:500],
        "needs_review": missing,
    }


def _normalise_for_match(text: str) -> str:
    """移除文本中的全部空白字符"""
    return re.sub(r"\s+", "", text or "")


def verify_evidence(parsed: dict, raw_text: str) -> dict[str, bool]:
    """校验字段依据是否逐字出现在原文

    Returns:
        字段名到依据命中结果的映射

    Args:
        parsed: 字典结果
        raw_text: 文本结果
    """
    haystack = _normalise_for_match(raw_text)
    result: dict[str, bool] = {}
    for field in EVIDENCE_FIELDS:
        evidence = _normalise_for_match(str(parsed.get(f"{field}_evidence") or ""))
        value = str(parsed.get(field) or "").strip()
        if not value:
            # 跳过未抽取到的字段
            result[field] = True
            continue
        result[field] = bool(evidence) and evidence in haystack
    return result
