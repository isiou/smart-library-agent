"""DeepSeek 服务端联网工具声明与引用提取"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from app.config import DEEPSEEK_SERVER_WEB_TOOLS
from app.services.deepseek.blocks import content_blocks


WEB_SEARCH_TOOL = "deepseek_web_search"
READ_URL_TOOL = "deepseek_read_url"

# 服务端工具声明，顺序固定便于快照测试
SERVER_WEB_TOOLS: tuple[str, ...] = (WEB_SEARCH_TOOL, READ_URL_TOOL)

# 服务端模式下需摘除的本地同名能力
LOCAL_WEB_TOOLS: tuple[str, ...] = ("search_web", "fetch_web_page")


def server_web_tools_available() -> bool:
    """判断当前配置是否由服务端执行联网工具"""
    return DEEPSEEK_SERVER_WEB_TOOLS


def _hostname(url: str) -> str:
    """从链接提取主机名作为来源站点兜底"""
    try:
        return urlsplit(url).hostname or ""
    except ValueError:
        return ""


def extract_citations(message: Any) -> list[dict]:
    """提取消息中的引用注解为来源条目

    Args:
        message: 模型消息或含 content 的字典

    Returns:
        来源条目列表
    """
    sources: list[dict] = []
    seen: set[str] = set()
    for block in content_blocks(message):
        annotations = block.get("annotations")
        if not isinstance(annotations, list):
            continue
        for annotation in annotations:
            if (
                not isinstance(annotation, dict)
                or annotation.get("type") != "url_citation"
            ):
                continue
            url = annotation.get("url")
            if not isinstance(url, str) or not url or url in seen:
                continue
            seen.add(url)
            sources.append(
                {
                    "collection": "web",
                    "title": annotation.get("title") or url,
                    "source_url": url,
                    "site_name": annotation.get("site_name") or _hostname(url),
                }
            )
    return sources
