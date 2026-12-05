"""网页图片安全下载与本地缓存"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import os
import re
import socket
import sqlite3
import time
from contextlib import suppress
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

from app.config import WEB_IMAGE_CACHE_DIR, sqlite_file_path


MAX_IMAGE_BYTES = 3 * 1024 * 1024
MAX_IMAGES_PER_PAGE = 4
CACHE_TTL_SECONDS = 7 * 24 * 60 * 60
_IMAGE_ID_RE = re.compile(r"^[a-f0-9]{64}$")
_IMAGE_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}
_MARKDOWN_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(\s*(<[^>]+>|[^\s)]+)(?:\s+[\"'].*?[\"'])?\s*\)")
_HTML_IMAGE_RE = re.compile(r"<img\b[^>]*\bsrc=[\"']([^\"']+)[\"']", re.IGNORECASE)
_last_cleanup = 0.0


class WebImageError(RuntimeError):
    """网页图片下载或格式处理失败"""


@dataclass(slots=True)
class CachedImage:
    """已缓存的网页图片"""

    id: str
    path: str
    mime: str
    size: int
    alt: str = ""
    source_url: str = ""


def extract_image_urls(markdown: str, page_url: str) -> list[tuple[str, str]]:
    """提取文本中的图片地址与说明

    Args:
        markdown: 文本结果
        page_url: 文本结果

    Returns:
        处理结果
    """
    candidates: list[tuple[str, str]] = []
    for match in _MARKDOWN_IMAGE_RE.finditer(markdown or ""):
        alt = (match.group(1) or "").strip()
        url = match.group(2).strip().strip("<>")
        candidates.append((url, alt))
    for match in _HTML_IMAGE_RE.finditer(markdown or ""):
        candidates.append((match.group(1).strip(), ""))

    result: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw_url, alt in candidates:
        if not raw_url or raw_url.startswith(("data:", "blob:", "javascript:")):
            continue
        url = urljoin(page_url, raw_url)
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https"):
            continue
        if url in seen:
            continue
        seen.add(url)
        result.append((url, alt))
        if len(result) >= MAX_IMAGES_PER_PAGE:
            break
    return result


class _ImageHtmlParser(HTMLParser):
    """收集页面语义图片"""

    def __init__(self) -> None:
        """初始化信息"""
        super().__init__()
        self.images: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """从页面标签收集图片地址

        Args:
            tag: 文本结果
            attrs: 参数值
        """
        values = {key.lower(): value or "" for key, value in attrs}
        if tag.lower() == "meta":
            name = (values.get("property") or values.get("name") or "").lower()
            content = values.get("content", "").strip()
            if name in {"og:image", "twitter:image"} and content:
                self.images.append((content, ""))
        elif tag.lower() in {"img", "source"}:
            # 懒加载地址常在 data-src 等属性中
            for key in (
                "data-original",
                "data-src",
                "data-lazy-src",
                "data-echo",
                "data-url",
                "src",
            ):
                value = values.get(key, "").strip()
                if value:
                    self.images.append((value, values.get("alt", "").strip()))
            srcset = values.get("data-srcset") or values.get("srcset") or ""
            for candidate in srcset.split(","):
                value = candidate.strip().split()
                if value:
                    self.images.append((value[0], values.get("alt", "").strip()))


async def fetch_html_image_urls(page_url: str) -> list[tuple[str, str]]:
    """受控抓取页面以补充正文图片

    Args:
        page_url: 文本结果

    Returns:
        处理结果
    """
    await _assert_public_host(page_url)
    timeout = httpx.Timeout(8.0, connect=5.0)
    try:
        async with (
            httpx.AsyncClient(timeout=timeout, follow_redirects=False, trust_env=False) as client,
            client.stream("GET", page_url) as response,
        ):
            if response.status_code >= 300:
                return []
            content_type = (response.headers.get("content-type") or "").lower()
            if content_type and "html" not in content_type:
                return []
            buffer = bytearray()
            async for chunk in response.aiter_bytes():
                buffer.extend(chunk)
                if len(buffer) > 1024 * 1024:
                    break
    except httpx.HTTPError:
        return []
    parser = _ImageHtmlParser()
    try:
        parser.feed(bytes(buffer).decode("utf-8", errors="ignore"))
    except Exception:
        return []
    result: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw_url, alt in parser.images:
        if not raw_url or raw_url.startswith(("data:", "blob:", "javascript:")):
            continue
        url = urljoin(page_url, raw_url)
        if urlsplit(url).scheme not in ("http", "https") or url in seen:
            continue
        seen.add(url)
        result.append((url, alt))
    # 保持结果顺序与页面 DOM 一致
    result = result[:MAX_IMAGES_PER_PAGE]
    return result


async def _assert_public_host(url: str) -> None:
    """校验图片地址协议主机与解析结果"""
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise WebImageError("图片地址不合法")
    if parsed.username or parsed.password:
        raise WebImageError("图片地址不能包含凭据")
    host = parsed.hostname.lower()
    if host in {"localhost", "localhost.localdomain"}:
        raise WebImageError("图片地址不可访问")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        infos = await asyncio.to_thread(socket.getaddrinfo, host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise WebImageError("图片地址无法解析") from exc
    for info in infos:
        address = info[4][0]
        try:
            ip = ipaddress.ip_address(address)
        except ValueError as exc:
            raise WebImageError("图片地址不合法") from exc
        if not ip.is_global or ip.is_multicast or ip.is_reserved:
            raise WebImageError("图片地址不可访问")


def _sniff_mime(data: bytes, declared: str) -> str | None:
    """按文件头识别图片格式"""
    declared = (declared or "").split(";", 1)[0].strip().lower()
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    return declared if declared in _IMAGE_TYPES else None


async def _download(url: str) -> tuple[bytes, str]:
    """受控下载并校验单张图片"""
    await _assert_public_host(url)
    timeout = httpx.Timeout(10.0, connect=5.0)
    try:
        async with (
            httpx.AsyncClient(timeout=timeout, follow_redirects=False, trust_env=False) as client,
            client.stream("GET", url) as response,
        ):
            if response.status_code >= 300:
                raise WebImageError("图片下载失败")
            content_type = (response.headers.get("content-type") or "").lower()
            if not content_type.startswith("image/"):
                raise WebImageError("不是图片资源")
            buffer = bytearray()
            async for chunk in response.aiter_bytes():
                buffer.extend(chunk)
                if len(buffer) > MAX_IMAGE_BYTES:
                    raise WebImageError("图片太大")
    except httpx.HTTPError as exc:
        raise WebImageError("图片下载失败") from exc
    data = bytes(buffer)
    mime = _sniff_mime(data, content_type)
    if mime not in _IMAGE_TYPES:
        raise WebImageError("图片格式不受支持")
    return data, mime


def _cleanup_cache(directory: str) -> None:
    """节流清理过期未引用的缓存图片"""
    global _last_cleanup
    now = time.time()
    if now - _last_cleanup < 3600:
        return
    _last_cleanup = now
    referenced = _referenced_image_ids()
    # 数据库读取失败时保留全部缓存
    if referenced is None:
        return
    try:
        for entry in os.scandir(directory):
            if (
                entry.is_file()
                and entry.name.rsplit(".", 1)[0] not in referenced
                and now - entry.stat().st_mtime > CACHE_TTL_SECONDS
            ):
                with suppress(OSError):
                    os.unlink(entry.path)
    except OSError:
        pass


def _referenced_image_ids() -> set[str] | None:
    """查找已持久化卡片引用的缓存图片"""
    db_path = sqlite_file_path()
    if not os.path.isfile(db_path):
        return set()
    try:
        connection = sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True, timeout=0.2)
        try:
            rows = connection.execute("SELECT cards FROM chat_messages WHERE cards IS NOT NULL")
            referenced: set[str] = set()
            for (raw_cards,) in rows:
                try:
                    cards = json.loads(raw_cards) if isinstance(raw_cards, str) else raw_cards
                except (TypeError, ValueError):
                    continue
                if not isinstance(cards, list):
                    continue
                for card in cards:
                    if not isinstance(card, dict) or card.get("kind") != "web_images":
                        continue
                    items = card.get("items")
                    if not isinstance(items, list):
                        continue
                    for item in items:
                        image_id = item.get("id") if isinstance(item, dict) else None
                        if isinstance(image_id, str) and _IMAGE_ID_RE.fullmatch(image_id):
                            referenced.add(image_id)
            return referenced
        finally:
            connection.close()
    except sqlite3.Error:
        return None


async def cache_image(url: str, *, alt: str = "", source_url: str = "") -> CachedImage:
    """下载并缓存单张图片

    Args:
        url: 文本结果
        alt: 文本结果
        source_url: 文本结果

    Returns:
        处理结果
    """
    data, mime = await _download(url)
    digest = hashlib.sha256(data).hexdigest()
    directory = WEB_IMAGE_CACHE_DIR
    os.makedirs(directory, exist_ok=True)
    await asyncio.to_thread(_cleanup_cache, directory)
    extension = _IMAGE_TYPES[mime]
    filename = f"{digest}{extension}"
    file_path = os.path.join(directory, filename)
    if not os.path.exists(file_path):
        with open(file_path, "wb") as file:
            file.write(data)
    return CachedImage(
        id=digest,
        path=f"/api/v1/chat/web-images/{digest}",
        mime=mime,
        size=len(data),
        alt=alt,
        source_url=source_url,
    )


def image_file(image_id: str) -> tuple[str, str] | None:
    """按标识查找缓存图片文件

    Args:
        image_id: 文本结果

    Returns:
        处理结果
    """
    if not _IMAGE_ID_RE.fullmatch(image_id or ""):
        return None
    directory = WEB_IMAGE_CACHE_DIR
    for mime, extension in _IMAGE_TYPES.items():
        path = os.path.join(directory, f"{image_id}{extension}")
        if os.path.isfile(path):
            return path, mime
    return None
