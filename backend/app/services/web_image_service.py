"""网页图片的安全下载与本地缓存。

网页图片是不可信输入：下载前校验协议、主机与 DNS 结果，禁止重定向与代理；
只接受常见位图格式并限制大小。缓存按内容哈希存放，由同源端点提供给聊天卡片。
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import os
import re
import socket
import time
from contextlib import suppress
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpx

from app.config import WEB_IMAGE_CACHE_DIR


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
    """网页图片无法安全下载或格式不受支持。"""


@dataclass(slots=True)
class CachedImage:
    id: str
    path: str
    mime: str
    size: int
    alt: str = ""
    source_url: str = ""


def extract_image_urls(markdown: str, page_url: str) -> list[tuple[str, str]]:
    """从 Markdown/HTML 片段中提取图片 URL，返回 (url, alt)，最多四张。"""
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
    """收集 OG/Twitter 图片与正文 img，保持页面出现顺序。"""

    def __init__(self) -> None:
        super().__init__()
        self.images: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key.lower(): value or "" for key, value in attrs}
        if tag.lower() == "meta":
            name = (values.get("property") or values.get("name") or "").lower()
            content = values.get("content", "").strip()
            if name in {"og:image", "twitter:image"} and content:
                self.images.append((content, ""))
        elif tag.lower() == "img":
            src = values.get("src", "").strip()
            if src:
                self.images.append((src, values.get("alt", "").strip()))


async def fetch_html_image_urls(page_url: str) -> list[tuple[str, str]]:
    """正文没有 Markdown 图片时，补一次受控 HTML 抓取读取 OG 与正文图片。"""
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
        if len(result) >= MAX_IMAGES_PER_PAGE:
            break
    return result


async def _assert_public_host(url: str) -> None:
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
    global _last_cleanup
    now = time.time()
    if now - _last_cleanup < 3600:
        return
    _last_cleanup = now
    try:
        for entry in os.scandir(directory):
            if entry.is_file() and now - entry.stat().st_mtime > CACHE_TTL_SECONDS:
                with suppress(OSError):
                    os.unlink(entry.path)
    except OSError:
        pass


async def cache_image(url: str, *, alt: str = "", source_url: str = "") -> CachedImage:
    """下载并缓存一张图片；失败时抛 WebImageError，由调用方跳过。"""
    data, mime = await _download(url)
    digest = hashlib.sha256(data).hexdigest()
    directory = WEB_IMAGE_CACHE_DIR
    os.makedirs(directory, exist_ok=True)
    _cleanup_cache(directory)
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
    """按图片 id 找到缓存文件与 media type；不合法或不存在时返回 None。"""
    if not _IMAGE_ID_RE.fullmatch(image_id or ""):
        return None
    directory = WEB_IMAGE_CACHE_DIR
    for mime, extension in _IMAGE_TYPES.items():
        path = os.path.join(directory, f"{image_id}{extension}")
        if os.path.isfile(path):
            return path, mime
    return None
