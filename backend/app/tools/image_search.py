"""基于百度千帆的网页图片检索与展示"""

from __future__ import annotations

import asyncio
import base64
import logging
from pathlib import Path
from urllib.parse import urlsplit

from langchain_core.tools import tool

from app.config import BAIDU_API_KEY, BAIDU_SEARCH_URL, ONLINE_DATA_ENABLED
from app.services.llm_factory import vision_available
from app.services.search.base import SearchProviderError, request_json
from app.services.web_image_service import cache_image, image_file
from app.tools.arguments import clean_text
from app.utils.context import (
    get_cards_collector,
    get_sources_collector,
    web_search_blocked,
)


logger = logging.getLogger(__name__)
MAX_IMAGE_RESULTS = 4


def _public_http_url(value: object) -> str:
    """校验图片来源地址"""
    if not isinstance(value, str):
        return ""
    value = value.strip()
    parsed = urlsplit(value)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        return ""
    return value


def _image_fields(reference: dict) -> tuple[str, str, str]:
    """提取图片地址来源页与标题"""
    image = reference.get("image")
    image = image if isinstance(image, dict) else {}
    image_url = _public_http_url(image.get("url") or reference.get("image_url"))
    source_url = _public_http_url(reference.get("url") or reference.get("source_url"))
    title = str(
        reference.get("title") or reference.get("web_anchor") or "网页图片"
    ).strip()[:160]
    return image_url, source_url, title


@tool
async def search_web_images(query: str) -> str | list[dict]:
    """
    工具作用：按主题搜索公开网页图片，缓存后以可追溯来源的图片卡片展示。
    使用条件：读者明确要求图片，或建筑、书架、校园场景图能帮助解释时调用；本轮必须允许联网。
    参数与可选：`query` 为必填主题，最多 200 个字符；搜索由百度千帆图片模态提供。
    返回值：返回可展示的同源图片 Markdown 地址、来源引用；视觉模型可用时还附少量图片内容块。
    失败与边界：只接受安全校验通过的公开图片；不替代馆藏检索，不得把网络素材称为本馆实景或确证事实；联网总开关关闭或未配置百度 Key 时如实说明。
    """
    if web_search_blocked():
        return "本轮未开启联网搜索。请在输入框开启联网搜索后再检索图片。"
    if not ONLINE_DATA_ENABLED:
        return "在线数据已由系统关闭，当前不能搜索图片。"
    query = clean_text(query, max_chars=200)
    if not query:
        return "参数错误：请提供图片主题。"
    if not BAIDU_API_KEY:
        return "图片搜索未配置：请联系管理员配置百度千帆 BAIDU_API_KEY。"

    try:
        body = await request_json(
            BAIDU_SEARCH_URL,
            json_body={
                "messages": [{"role": "user", "content": query[:72]}],
                "search_source": "baidu_search_v2",
                "edition": "standard",
                "resource_type_filter": [{"type": "image", "top_k": MAX_IMAGE_RESULTS}],
                "safe_search": True,
            },
            headers={
                "Authorization": f"Bearer {BAIDU_API_KEY}",
                "Content-Type": "application/json",
            },
        )
    except SearchProviderError as exc:
        # 上游错误文本只写入日志
        logger.warning("图片检索失败：%s", exc)
        return "图片搜索服务暂时不可用，请稍后重试。"
    except Exception:
        logger.exception("Image search failed unexpectedly")
        return "图片搜索服务暂时不可用，请稍后重试。"

    references = body.get("references") if isinstance(body, dict) else None
    if not isinstance(references, list):
        return "图片搜索服务返回了无法识别的结果。"

    candidates = []
    seen = set()
    for ref in references:
        if not isinstance(ref, dict):
            continue
        image_url, source_url, title = _image_fields(ref)
        if not image_url or image_url in seen:
            continue
        seen.add(image_url)
        candidates.append((image_url, source_url, title))
        if len(candidates) >= MAX_IMAGE_RESULTS:
            break
    if not candidates:
        return f"没有找到可展示的图片结果：{query}。可以换一个更具体的描述。"

    source_refs: dict[str, int] = {}
    sources = get_sources_collector()
    if sources is not None:
        source_items = [
            {"collection": "web", "title": title, "source_url": source}
            for _, source, title in candidates
            if source
        ]
        assigned = sources.add(source_items)
        source_refs = {
            item["source_url"]: index
            for item, index in zip(source_items, assigned, strict=False)
        }

    downloads = await asyncio.gather(
        *(
            cache_image(url, alt=title, source_url=source)
            for url, source, title in candidates
        ),
        return_exceptions=True,
    )
    cached = [item for item in downloads if not isinstance(item, Exception)]
    if not cached:
        refs = "、".join(
            f"[参考 {source_refs[url]}]"
            for _, url, _ in candidates
            if url in source_refs
        )
        return f"找到了图片结果，但图片站点拒绝了安全缓存请求。可打开搜索来源 {refs or '查看来源面板'}。"

    card_items = [
        {
            "id": item.id,
            "path": item.path,
            "alt": item.alt or "网页图片",
            "caption": item.alt or "",
            "source_url": item.source_url,
            "reference": source_refs.get(item.source_url),
        }
        for item in cached
    ]
    cards = get_cards_collector()
    if cards is not None:
        cards.append("web_images", "search", card_items, identity="id")

    # 视觉可用时附少量图片内容块
    lines = [
        f"已为「{query}」找到 {len(cached)} 张图片。图片是网络素材，不代表本馆实景。",
        "需要在回答中展示时，可使用下面已缓存的 Markdown 图片地址；请保留来源引用：",
    ]
    for item in card_items:
        suffix = f" [参考 {item['reference']}]" if item.get("reference") else ""
        lines.append(f"![{item['alt']}]({item['path']}){suffix}")
    text = "\n".join(lines)
    if not vision_available():
        return text
    blocks: list[dict] = [{"type": "text", "text": text}]
    total = 0
    for item in cached[:3]:
        found = image_file(item.id)
        if (
            found is None
            or item.size > 1024 * 1024
            or total + item.size > 2.5 * 1024 * 1024
        ):
            continue
        try:
            data = await asyncio.to_thread(Path(found[0]).read_bytes)
        except OSError:
            continue
        total += len(data)
        encoded = base64.b64encode(data).decode("ascii")
        blocks.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:{item.mime};base64,{encoded}"},
            }
        )
    return blocks if len(blocks) > 1 else text
