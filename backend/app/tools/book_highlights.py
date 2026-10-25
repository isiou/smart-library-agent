"""热门榜单与馆员推荐工具：读取已同步的 OPAC / 官网快照。"""

from langchain_core.tools import tool

from app.database.session import async_session
from app.services.catalog_highlight_service import load_group_items


_CURATED_KINDS = (
    "borrow_ranking",
    "meet_book",
    "topic_list",
    "award",
    "seasonal",
    "scan_read",
    "new_books",
)

_KIND_ALIASES = {
    "": "borrow",
    "borrow": "borrow",
    "借阅": "borrow",
    "热门借阅": "borrow",
    "score": "score",
    "评分": "score",
    "热门评分": "score",
    "favorite": "favorite",
    "收藏": "favorite",
    "热门收藏": "favorite",
    "view": "view",
    "浏览": "view",
    "热门浏览": "view",
    "search": "search",
    "检索词": "search",
    "热门检索": "search",
    "curated": "curated",
    "recommend": "curated",
    "推荐": "curated",
    "书单": "curated",
    "borrow_ranking": "borrow_ranking",
    "嘉圖借阅榜": "borrow_ranking",
    "meet_book": "meet_book",
    "遇见book": "meet_book",
    "topic_list": "topic_list",
    "专题书单": "topic_list",
    "award": "award",
    "获奖图书": "award",
    "seasonal": "seasonal",
    "节日节气书单": "seasonal",
    "scan_read": "scan_read",
    "码上看书": "scan_read",
    "new_books": "new_books",
    "新书快报": "new_books",
}

_VALID_KINDS = (
    "borrow / score / favorite / view / search / curated，"
    "或 borrow_ranking / meet_book / topic_list / award / seasonal / scan_read / new_books"
)


def _normalize_kind(kind: str) -> str:
    return _KIND_ALIASES.get((kind or "").strip().lower(), "")


def _display_title(title: str) -> str:
    text = (title or "").strip()
    if not text:
        return "（无题名）"
    return text if text.startswith("《") else f"《{text}》"


def _format_time(value: str | None) -> str:
    if not value:
        return "未知"
    return value.replace("T", " ")[:16]


def _format_item(index: int, item, *, with_group: bool = False, group_label: str = "") -> str:
    prefix = f"{index}. "
    if with_group and group_label:
        prefix = f"{index}. [{group_label}] "
    if item.item_type == "search":
        return f"{prefix}{item.title}（检索 {item.metric_value or '0'} 次）"
    if item.item_type == "article":
        date = f"（{item.published_at}）" if item.published_at else ""
        return f"{prefix}{item.title}{date}"
    metric = f" | {item.metric_name} {item.metric_value}" if item.metric_name else ""
    call_no = f" | 索书号 {item.call_no}" if item.call_no else ""
    marc = f" | marc_no {item.marc_no}" if item.marc_no else ""
    return f"{prefix}{_display_title(item.title)} 作者: {item.author or '未知'}{call_no}{metric}{marc}"


@tool
async def get_popular_books(kind: str = "borrow", limit: int = 5) -> str:
    """用途：查询图书馆热门榜单与馆员推荐书单。
    适用：用户问最近热门、借阅榜、收藏榜、评分榜、热门检索词，或馆员推荐/专题书单。
    不适用：用户要按自己的专业与借阅历史做个性化推荐时用 recommend_books；查具体馆藏位置用 get_book_location。
    参数：kind 可选 borrow / score / favorite / view / search / curated，也可传具体书单名；limit 为 1–10，默认 5。
    返回：按榜单或书单列出的题名、作者、索书号、指标（如有）与 marc_no；文章类条目给出日期。
    边界：读取最近一次同步快照，可能滞后于 OPAC；热门不等于个性化推荐，不承诺本地可借状态。
    """
    normalized = _normalize_kind(kind)
    if not normalized:
        return f"kind 参数无效，可选 {_VALID_KINDS}"
    limit = max(1, min(int(limit or 5), 10))

    async with async_session() as session:
        if normalized == "curated":
            lines = ["馆员推荐与书单（按最近一次同步）："]
            index = 0
            latest = None
            for group_kind in _CURATED_KINDS:
                spec, items, synced_at = await load_group_items(
                    session,
                    kind=group_kind,
                    limit=2,
                )
                if not items:
                    continue
                latest = latest or synced_at
                for item in items:
                    if index >= limit:
                        break
                    index += 1
                    lines.append(_format_item(index, item, with_group=True, group_label=spec.label))
                if index >= limit:
                    break
            if index == 0:
                return "馆员推荐数据尚未同步，请稍后重试或使用 recommend_books。"
            lines.append(f"快照时间：{_format_time(latest)}")
            return "\n".join(lines)

        spec, items, synced_at = await load_group_items(session, kind=normalized, limit=limit)

    if not spec.source:
        return f"kind 参数无效，可选 {_VALID_KINDS}"
    if not items:
        return f"{spec.label}数据尚未同步，请稍后重试或使用 recommend_books。"
    lines = [f"{spec.label}（{spec.description}，快照 {_format_time(synced_at)}）："]
    lines.extend(_format_item(index, item) for index, item in enumerate(items, 1))
    return "\n".join(lines)


get_popular_books_tool = get_popular_books
