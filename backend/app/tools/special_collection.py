"""特藏检索工具（Tier 2.5）。

让 Agent 能在特藏范围内检索（闽南地方文献 / 红树学人档案 / 语言文化资料），
并与通用知识库、规章制度分开——特藏检索结果应当明确标注来源，因为读者需要知道
自己看到的是馆藏原件还是通用说明。
"""

from __future__ import annotations

import logging

from langchain_core.tools import tool

from app.services import special_collection_service as scs
from app.utils.context import get_sources_collector
from app.utils.executors import run_rag


logger = logging.getLogger(__name__)


@tool
async def special_collection_search(query: str, collection_type: str = "", top_k: int = 5) -> str:
    """用途：检索图书馆特藏：闽南地方文献、学人档案与语言文化资料。
    适用：地方文献、校史人物、闽南文化、特藏手稿 / 古籍 / 档案。
    不适用：通用服务问答与规章用 search_knowledge_base。
    参数：query 为检索词；collection_type 可选 minnan / hongshu / language / other；top_k 默认 5。
    返回：特藏条目摘要、出处与 [参考 N] 编号，回答需标明信息来自特藏。
    边界：特藏持续数字化，未命中时说明并建议线下查阅，不用通用知识补全。
    """
    query = (query or "").strip()
    if not query:
        return "请提供检索词。"

    top_k = max(1, min(int(top_k or 5), 10))

    requested_label = (collection_type or "").strip()
    requested_type = requested_label.lower()
    if requested_type not in scs.COLLECTION_TYPES:
        requested_type = next(
            (code for code, label in scs.COLLECTION_TYPES.items() if label == requested_label),
            "",
        )
    try:
        hits = await run_rag(
            scs.retrieve_special,
            query,
            top_k=top_k,
            collection_type=requested_type or None,
        )
        # 向量库不保存归档/索引状态，必须回到 SQLite 过滤。
        from app.database.session import async_session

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


special_collection_search_tool = special_collection_search
