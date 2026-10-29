"""特藏检索工具（Tier 2.5）。

让 Agent 能在特藏范围内检索（闽南地方文献 / 红树学人档案 / 语言文化资料），
并与通用知识库、规章制度分开——特藏检索结果应当明确标注来源，因为读者需要知道
自己看到的是馆藏原件还是通用说明。
"""

from __future__ import annotations

import logging

from langchain_core.tools import tool
from sqlalchemy import select

from app.database.models import Exhibition, SpecialCollectionItem
from app.database.session import async_session
from app.services import special_collection_service as scs
from app.tools.arguments import clamp_int, clean_text, tool_guard
from app.utils.context import get_sources_collector
from app.utils.datetimes import as_local_aware
from app.utils.executors import run_rag


logger = logging.getLogger(__name__)


@tool
async def search_special_collections(query: str, collection_type: str = "", top_k: int = 5) -> str:
    """
    工具作用：检索图书馆特藏，包括闽南地方文献、学人档案与语言文化资料。
    使用条件：读者询问地方文献、校史人物、闽南文化、特藏手稿、古籍或档案时调用。通用服务问答与规章改用 `search_knowledge_base`。
    参数与可选：`query` 为必填检索词；`collection_type` 可选 `minnan`、`hongshu`、`language` 或 `other`，留空表示不限类型；`top_k` 为返回条数，范围 1–10，默认 5。
    返回值：返回特藏条目摘要、出处与 `[参考 N]` 编号；回答必须说明信息来自特藏。
    失败与边界：特藏持续数字化，未命中时说明并建议到特藏阅览室查阅，不用通用知识补全；检索服务不可用时如实说明。
    """
    query = clean_text(query, max_chars=200)
    if not query:
        return "参数错误：请提供检索词。"

    top_k = clamp_int(top_k, default=5, minimum=1, maximum=10)

    requested_label = clean_text(collection_type, max_chars=40)
    requested_type = requested_label.lower()
    if requested_label and requested_type not in scs.COLLECTION_TYPES:
        requested_type = next(
            (code for code, label in scs.COLLECTION_TYPES.items() if label == requested_label),
            "",
        )
        if not requested_type:
            return "参数错误：`collection_type` 可选 `minnan`、`hongshu`、`language` 或 `other`。"
    try:
        hits = await run_rag(
            scs.retrieve_special,
            query,
            top_k=top_k,
            collection_type=requested_type or None,
        )
        # 向量库不保存归档/索引状态，必须回到 SQLite 过滤。
        async with async_session() as session:
            hits = await scs.filter_active_hits(session, hits)
    except Exception:
        logger.exception("special collection search failed")
        return "特藏检索暂时不可用，请稍后重试。"

    if not hits:
        return (
            f"特藏库中未找到与「{query}」相关的内容。\n"
            "可提示读者：特藏资源仍在持续数字化中，可到特藏阅览室现场查阅，"
            "或换用更具体的人物名、地名、文献名检索。"
        )

    # 发布到请求作用域的引用收集器，答案旁才能显示参考来源
    # （与 `search_knowledge_base` 同一套机制）。
    collector = get_sources_collector()
    refs: list[int] = []
    if collector is not None:
        refs = collector.add(
            [
                {
                    "title": hit.get("title") or "特藏资料",
                    "score": hit.get("score"),
                    "source": "特藏",
                    "category": hit.get("collection_type") or "特藏",
                    "entry_id": hit.get("item_id"),
                    "collection": "special_collections",
                }
                for hit in hits
            ]
        )

    lines = [f"特藏检索「{query}」共 {len(hits)} 条：", ""]
    for position, hit in enumerate(hits):
        ref = f" [参考 {refs[position]}]" if position < len(refs) else ""
        lines.append(f"{position + 1}. 《{hit.get('title')}》（{hit.get('collection_type') or '特藏'}）{ref}")
        snippet = (hit.get("snippet") or "").replace("\n", " ").strip()
        if snippet:
            lines.append(f"   摘要：{snippet[:220]}")
        lines.append("")
    lines.append("以上均来自馆藏特藏资源，请在回答中说明信息来自特藏。")
    return "\n".join(lines)


def _source_ref(title: str, category: str, entry_id: int) -> int | None:
    collector = get_sources_collector()
    if collector is None:
        return None
    assigned = collector.add(
        [
            {
                "collection": "special_collections",
                "entry_id": entry_id,
                "source": "特藏",
                "category": category,
                "title": title,
            }
        ]
    )
    return assigned[0] if assigned else None


@tool
@tool_guard("特藏详情查询暂时不可用，请稍后重试。")
async def get_special_collection_detail(item_id: int) -> str:
    """
    工具作用：读取一条未归档特藏条目的完整著录信息与正文。
    使用条件：读者从特藏检索结果中选定一条，追问正文、年代、创作者、载体或来源时调用。只需要目录时改用 `search_special_collections`；学人论文档案改用 `get_scholar_profile`。
    参数与可选：`item_id` 为必填特藏条目编号。
    返回值：返回题名、类别、创作者、年代、语种、载体、提要、正文、关键词、公开来源与 `[参考 N]` 编号。
    失败与边界：只返回未归档条目；归档条目不参与公开读取；正文过长时截断；不补充馆藏之外的外部资料。
    """
    value = clamp_int(item_id, default=0, minimum=1, maximum=2_000_000_000)
    if not value:
        return "参数错误：请提供有效的特藏条目编号。"

    async with async_session() as session:
        item = await session.get(SpecialCollectionItem, value)
    if item is None or item.status == scs.ARCHIVED_STATUS:
        return "未找到该特藏条目。"

    category = scs.COLLECTION_TYPES.get(item.collection_type, "特藏")
    ref = _source_ref(item.title, category, item.id)
    lines = [
        f"特藏条目：{item.title}",
        f"类别：{category}",
    ]
    for label, field in (
        ("创作者", item.creator),
        ("年代", item.era),
        ("语种", item.language),
        ("载体", item.carrier),
    ):
        if field:
            lines.append(f"{label}：{field}")
    if item.description:
        lines.append(f"提要：{item.description}")
    if item.content:
        content = item.content.strip()
        if len(content) > 3000:
            content = content[:3000].rstrip() + "……"
        lines.extend(["", "正文：", content])
    keywords = item.keywords if isinstance(item.keywords, list) else []
    if keywords:
        lines.append("关键词：" + "、".join(str(word) for word in keywords[:12]))
    source = scs.public_source_url(item.source_url)
    if source:
        lines.append(f"来源：{source}")
    if ref is not None:
        lines.append(f"参考编号：[参考 {ref}]")
    if scs.is_scholar_source(item.source_url):
        lines.append("该条目为学人档案；论文与合作关系可用 `get_scholar_profile` 查看。")
    lines.append("")
    lines.append("以上内容来自馆藏特藏资源，引用时请说明信息来自特藏。")
    return "\n".join(lines)


@tool
@tool_guard("学人档案查询暂时不可用，请稍后重试。")
async def get_scholar_profile(item_id: int) -> str:
    """
    工具作用：读取红树学人档案的论文列表、期刊分布、机构与同机构学人。
    使用条件：读者询问某位学人的论文、研究方向、任职机构或同机构学者时调用。普通特藏正文改用 `get_special_collection_detail`。
    参数与可选：`item_id` 为必填学人特藏条目编号。
    返回值：返回学人姓名、论文数量、年份范围、主要期刊、主要机构、近期论文与同机构学人，并附 `[参考 N]` 编号。
    失败与边界：只返回未归档条目；非学人档案或不存在时明确说明；论文与机构均来自已导入档案，不补充外部资料。
    """
    value = clamp_int(item_id, default=0, minimum=1, maximum=2_000_000_000)
    if not value:
        return "参数错误：请提供有效的学人档案编号。"

    async with async_session() as session:
        item = await session.get(SpecialCollectionItem, value)
        if item is None or item.status == scs.ARCHIVED_STATUS:
            return "未找到该特藏条目。"
        profile = await scs.scholar_profile(session, item.id)
    if profile is None:
        return "该条目不是学人档案。普通特藏详情请使用 `get_special_collection_detail`。"

    ref = _source_ref(profile["title"], "学人档案", profile["item_id"])
    lines = [
        f"学人档案：{profile['title']}",
        f"论文数量：{profile['paper_count']}",
    ]
    if profile["year_min"] or profile["year_max"]:
        lines.append(f"年份范围：{profile['year_min'] or '未注明'} 至 {profile['year_max'] or '未注明'}")
    if profile["venues"]:
        lines.append("主要期刊：" + "、".join(row["name"] for row in profile["venues"][:6]))
    if profile["orgs"]:
        lines.append("主要机构：" + "、".join(row["name"] for row in profile["orgs"][:6]))
    if profile["papers"]:
        lines.extend(["", "近期论文："])
        for paper in profile["papers"][:8]:
            year = f"（{paper['year']}）" if paper["year"] else ""
            venue = f"；{paper['venue']}" if paper["venue"] else ""
            lines.append(f"- {paper['title']}{year}{venue}")
    if profile["peers"]:
        lines.append("")
        lines.append("同机构学人：" + "、".join(row["name"] for row in profile["peers"][:5]))
    if ref is not None:
        lines.append(f"参考编号：[参考 {ref}]")
    lines.append("")
    lines.append("论文与机构关系来自已导入的学人档案，引用时请说明信息来自特藏。")
    return "\n".join(lines)


@tool
@tool_guard("特藏展览查询暂时不可用，请稍后重试。")
async def list_special_exhibitions(limit: int = 8) -> str:
    """
    工具作用：列出已发布的特藏数字展览与策展主题。
    使用条件：读者询问“有哪些特藏展览”“最近有什么展览”“想看闽南文化展线”时调用。
    参数与可选：`limit` 为返回数量，范围 1–20，默认 8。
    返回值：返回展览题名、副标题、时间范围、主题、标签、展项数量与简要叙事；只包含已发布展览。
    失败与边界：草稿与归档展览按不存在处理；没有已发布展览时明确说明；不编造展览时间或展品。
    """
    limit = clamp_int(limit, default=8, minimum=1, maximum=20)
    async with async_session() as session:
        rows = (
            (
                await session.execute(
                    select(Exhibition)
                    .where(Exhibition.status == "published")
                    .order_by(Exhibition.updated_at.desc(), Exhibition.id.desc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
    if not rows:
        return "当前没有已发布的特藏展览。"

    lines = ["已发布的特藏展览："]
    for row in rows:
        lines.append(f"- {row.title}" + (f"：{row.subtitle}" if row.subtitle else ""))
        meta = []
        if row.period:
            meta.append(f"时间范围 {row.period}")
        if row.theme:
            meta.append(f"主题 {row.theme}")
        tags = row.tags if isinstance(row.tags, list) else []
        if tags:
            meta.append("标签 " + "、".join(str(tag) for tag in tags[:6]))
        meta.append(f"展项 {len(row.stops or [])} 个")
        updated = as_local_aware(row.updated_at)
        if updated:
            meta.append(f"更新于 {updated.strftime('%Y-%m-%d')}")
        if meta:
            lines.append(f"  {'；'.join(meta)}。")
        if row.narrative:
            narrative = row.narrative.strip()
            if len(narrative) > 220:
                narrative = narrative[:220].rstrip() + "……"
            lines.append(f"  简介：{narrative}")
    lines.append("")
    lines.append("展览详情与展项顺序以特藏展厅页面为准。")
    return "\n".join(lines)


@tool
@tool_guard("特藏展览详情查询暂时不可用，请稍后重试。")
async def get_special_exhibition_detail(exhibition_id: int) -> str:
    """
    工具作用：读取一条已发布特藏数字展览的完整展线与展项说明。
    使用条件：读者从特藏展览列表中选定一条，追问展览叙事、章节、展项顺序或来源时调用。只需要目录时改用 `list_special_exhibitions`。
    参数与可选：`exhibition_id` 为必填展览编号。
    返回值：返回展览题名、副标题、时间范围、主题、策展人、叙事、章节、展项说明与来源链接。
    失败与边界：只返回已发布展览；草稿与归档展览按不存在处理；不编造展览时间、展品或外部来源。
    """
    value = clamp_int(exhibition_id, default=0, minimum=1, maximum=2_000_000_000)
    if not value:
        return "参数错误：请提供有效的展览编号。"

    async with async_session() as session:
        row = await session.get(Exhibition, value)
    if row is None or (row.status or "published") != "published":
        return "未找到该展览。"

    lines = [f"特藏展览：{row.title}"]
    if row.subtitle:
        lines.append(f"副标题：{row.subtitle}")
    for label, field in (("时间范围", row.period), ("主题", row.theme), ("策展人", row.curator)):
        if field:
            lines.append(f"{label}：{field}")
    if row.description:
        lines.append(f"策展说明：{row.description}")
    if row.narrative:
        narrative = row.narrative.strip()
        if len(narrative) > 3000:
            narrative = narrative[:3000].rstrip() + "……"
        lines.extend(["", "展览叙事：", narrative])

    sections = row.sections if isinstance(row.sections, list) else []
    if sections:
        lines.extend(["", "章节："])
        for section in sections:
            title = section.get("title") or "未命名章节"
            description = section.get("description") or ""
            lines.append(f"- {title}" + (f"：{description}" if description else ""))

    stops = row.stops if isinstance(row.stops, list) else []
    if stops:
        lines.extend(["", "展项："])
        for index, stop in enumerate(stops, 1):
            title = stop.get("title") or "未命名展项"
            caption = stop.get("caption") or ""
            lines.append(f"{index}. {title}" + (f"：{caption}" if caption else ""))

    sources = row.sources if isinstance(row.sources, list) else []
    links = [
        f"{source.get('label') or '来源'}：{source.get('url')}"
        for source in sources
        if isinstance(source, dict) and str(source.get("url", "")).startswith(("http://", "https://"))
    ]
    if links:
        lines.extend(["", "来源：", *[f"- {link}" for link in links]])
    lines.append("")
    lines.append("展项顺序与展览信息以特藏展厅页面为准。")
    return "\n".join(lines)


search_special_collections_tool = search_special_collections
get_special_collection_detail_tool = get_special_collection_detail
get_scholar_profile_tool = get_scholar_profile
list_special_exhibitions_tool = list_special_exhibitions
get_special_exhibition_detail_tool = get_special_exhibition_detail
