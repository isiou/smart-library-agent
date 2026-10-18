"""特藏检索工具（Tier 2.5）。

让 Agent 能在**特藏范围内**检索（闽南地方文献 / 红树学人档案 / 语言文化资料），
并与通用知识库、规章制度分开——特藏检索结果应当明确标注来源，因为读者需要知道
自己看到的是馆藏原件还是通用说明。
"""

from __future__ import annotations

import asyncio
import logging

from langchain_core.tools import tool

from app.services import special_collection_service as scs
from app.utils.context import get_sources_collector


logger = logging.getLogger(__name__)


@tool
async def special_collection_search(query: str, collection_type: str = "", top_k: int = 5) -> str:
    """用途：检索图书馆特藏，包括闽南地方文献、学人档案和语言文化资料。
    适用场景：用户询问地方文献、校史人物、闽南文化或特藏手稿、古籍、档案时调用。
    参数：query 为检索词；collection_type 可限定类别（minnan / hongshu / language / other）；top_k 为返回条数，默认 5。
    边界：本工具不检索通用服务问答或规章；回答应标明信息来自特藏。
    """
    query = (query or "").strip()
    if not query:
        return "请提供检索词。"

    top_k = max(1, min(int(top_k or 5), 10))

    try:
        hits = await asyncio.to_thread(scs.retrieve_special, query, top_k=top_k)
    except Exception as exc:
        logger.exception("special collection search failed")
        return f"特藏检索失败：{exc}"

    if collection_type:
        wanted = scs.COLLECTION_TYPES.get(collection_type.strip().lower())
        if wanted:
            hits = [h for h in hits if h.get("collection_type") == wanted]

    if not hits:
        return (
            f"特藏库中未找到与「{query}」相关的内容。\n"
            "可提示读者：特藏资源仍在持续数字化中，可到特藏阅览室现场查阅，"
            "或换用更具体的人物名、地名、文献名检索。"
        )

    # Publish to the request-scoped citation collector so the UI can show sources
    # alongside the answer (same mechanism search_knowledge_base uses).
    collector = get_sources_collector()
    if collector is not None:
        collector.add(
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
    for i, hit in enumerate(hits, 1):
        lines.append(f"{i}. 《{hit.get('title')}》（{hit.get('collection_type') or '特藏'}）")
        snippet = (hit.get("snippet") or "").replace("\n", " ").strip()
        if snippet:
            lines.append(f"   摘要：{snippet[:220]}")
        lines.append("")
    lines.append("以上均来自馆藏特藏资源，请在回答中说明信息来自特藏。")
    return "\n".join(lines)


special_collection_search_tool = special_collection_search
