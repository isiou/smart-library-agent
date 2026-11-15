"""DeepSeek 服务端联网工具：声明与引用提取。

联网有两种实现，由 `DEEPSEEK_WEB_SEARCH_MODE` 切换：

- `api`：客户端直接调 `/v1/tools/search` 与 `/v1/tools/fetch`，
  实现见 `app/services/search/deepseek_search.py`。
- `server`：在 Responses 请求的 `tools` 里声明本模块的工具，由 DeepSeek
  服务端执行搜索与读链接，结果以 `url_citation` 注解随回答返回。

两种模式互斥：服务端模式下不再注册本地 `search_web` / `fetch_web_page`，
避免同一轮里重复检索。
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from app.config import DEEPSEEK_SERVER_WEB_TOOLS
from app.services.deepseek.blocks import content_blocks


WEB_SEARCH_TOOL = "deepseek_web_search"
READ_URL_TOOL = "deepseek_read_url"

#: 服务端工具声明；顺序固定，便于请求体做快照测试。
SERVER_WEB_TOOLS: tuple[str, ...] = (WEB_SEARCH_TOOL, READ_URL_TOOL)

#: 服务端模式下要摘掉的本地同名能力。
LOCAL_WEB_TOOLS: tuple[str, ...] = ("search_web", "fetch_web_page")


def server_web_tools_available() -> bool:
    """当前配置是否由服务端执行联网工具。"""
    return DEEPSEEK_SERVER_WEB_TOOLS


def _hostname(url: str) -> str:
    """从链接取主机名，用作来源站点的兜底展示。"""
    try:
        return urlsplit(url).hostname or ""
    except ValueError:
        return ""


def extract_citations(message: Any) -> list[dict]:
    """把消息里的 `url_citation` 注解提取成来源条目，按 URL 去重。

    Args:
        message: `AIMessage`、流式聚合块或含 `content` 的 dict。

    Returns:
        可直接交给 `SourcesCollector.add` 的来源列表；没有引用时为空。
    """
    sources: list[dict] = []
    seen: set[str] = set()
    for block in content_blocks(message):
        annotations = block.get("annotations")
        if not isinstance(annotations, list):
            continue
        for annotation in annotations:
            if not isinstance(annotation, dict) or annotation.get("type") != "url_citation":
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
