"""网页图片：URL 提取、安全缓存、同源读取与多模态工具输出"""

import asyncio
import base64

import pytest

from app.services import web_image_service as service
from app.services.web_image_service import (
    WebImageError,
    cache_image,
    extract_image_urls,
    image_file,
)


def test_extract_image_urls_resolves_relative_and_limits():
    """测试提取图片链接resolvesrelativelimits信息"""
    markdown = "\n".join(
        [
            "![封面](images/cover.png)",
            "![重复](images/cover.png)",
            "![图2](https://cdn.example.com/2.jpg)",
            "![图3](https://cdn.example.com/3.jpg)",
            "![图4](https://cdn.example.com/4.jpg)",
            "![图5](https://cdn.example.com/5.jpg)",
        ]
    )
    result = extract_image_urls(markdown, "https://example.com/article")
    assert result[0] == ("https://example.com/images/cover.png", "封面")
    assert len(result) == 4


def test_cache_image_writes_hashed_file(tmp_path, monkeypatch):
    """测试缓存图片writeshashed文件信息"""
    monkeypatch.setattr(service, "WEB_IMAGE_CACHE_DIR", str(tmp_path))

    async def fake_download(url):
        """fakedownload信息"""
        return b"\x89PNG\r\n\x1a\n" + b"image", "image/png"

    monkeypatch.setattr(service, "_download", fake_download)
    image = asyncio.run(cache_image("https://example.com/a.png", alt="封面"))
    assert image.path == f"/api/v1/chat/web-images/{image.id}"
    assert image_file(image.id) == (str(tmp_path / f"{image.id}.png"), "image/png")
    assert image_file("../../etc/passwd") is None


def test_localhost_image_is_rejected():
    """测试localhost图片判断rejected信息"""

    async def run():
        """运行信息"""
        await service._assert_public_host("http://127.0.0.1/a.png")

    with pytest.raises(WebImageError):
        asyncio.run(run())


def test_cached_image_endpoint_serves_file(client, tmp_path, monkeypatch):
    """测试cached图片端点serves文件信息"""
    monkeypatch.setattr(service, "WEB_IMAGE_CACHE_DIR", str(tmp_path))
    image_id = "b" * 64
    path = tmp_path / f"{image_id}.png"
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"image")
    response = client.get(f"/api/v1/chat/web-images/{image_id}")
    assert response.status_code == 200
    assert response.content.startswith(b"\x89PNG")
    assert response.headers["cache-control"].startswith("public")
    assert client.get("/api/v1/chat/web-images/not-a-hash").status_code == 404


def test_tool_output_summary_drops_image_payload():
    """测试工具输出摘要drops图片载荷信息"""
    from app.services.agent_service import _tool_output_text

    content = [
        {"type": "text", "text": "网页正文"},
        {"type": "image", "base64": "secret-image-data", "mime_type": "image/png"},
    ]
    assert _tool_output_text({"content": content}) == "网页正文"


def test_fetch_tool_publishes_images_and_returns_image_block(tmp_path, monkeypatch):
    """测试抓取工具publishesimages返回图片块信息

    Args:
        tmp_path: 参数值
        monkeypatch: 参数值

    Returns:
        处理结果
    """
    from app.services.search.deepseek_search import FetchedPage
    from app.tools import web_fetch as tool_mod
    from app.utils.context import (
        CardCollector,
        SourcesCollector,
        current_cards,
        current_sources,
    )

    monkeypatch.setattr(service, "WEB_IMAGE_CACHE_DIR", str(tmp_path))

    async def fake_download(url):
        """fakedownload信息"""
        return b"\x89PNG\r\n\x1a\n" + b"image", "image/png"

    monkeypatch.setattr(service, "_download", fake_download)
    monkeypatch.setattr(tool_mod, "vision_available", lambda: True)
    monkeypatch.setattr(tool_mod, "is_fetch_configured", lambda: True)
    monkeypatch.setattr(tool_mod, "ONLINE_DATA_ENABLED", True)

    async def fake_fetch(url):
        """fake抓取信息"""
        return FetchedPage(
            title="带图页面",
            content="正文\n\n![建筑外观](https://example.com/photo.png)",
        )

    monkeypatch.setattr(tool_mod, "fetch_page", fake_fetch)
    cards = CardCollector()
    sources = SourcesCollector()
    token_cards = current_cards.set(cards)
    token_sources = current_sources.set(sources)
    try:
        out = asyncio.run(tool_mod.fetch_web_page.ainvoke({"url": "https://example.com/a"}))
    finally:
        current_cards.reset(token_cards)
        current_sources.reset(token_sources)

    assert isinstance(out, list), repr(out)
    assert out[0]["type"] == "text"
    assert "页面图片" in out[0]["text"]
    # 视觉输入块走 OpenAI 风格的 image_url（见 AGENTS.md 对话附件约定）
    assert out[1]["type"] == "image_url"
    data_url = out[1]["image_url"]["url"]
    assert data_url.startswith("data:image/png;base64,")
    assert base64.b64decode(data_url.split(",", 1)[1]).startswith(b"\x89PNG")
    assert cards.items[0]["kind"] == "web_images"
    assert cards.items[0]["items"][0]["path"].startswith("/api/v1/chat/web-images/")
