"""DeepSeek OCR：按页识别文档文字，剥离坐标标记后拼接。"""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path

import httpx

from app.config import DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL
from app.services.deepseek.endpoints import tools_endpoint


logger = logging.getLogger(__name__)

# 上传加识别的总超时：官方总时长上限 180 秒。
OCR_TIMEOUT_SECONDS = 200.0

_BOX_RE = re.compile(r"<｜box｜>.*?<｜/box｜>", re.DOTALL)
_REF_RE = re.compile(r"<｜/?ref｜>")
# httpx.InvalidURL 不继承 HTTPError，畸形基址在组装请求时就抛出，必须单独并入。
_OUTBOUND_ERRORS = (httpx.HTTPError, httpx.InvalidURL)


class OcrError(RuntimeError):
    """OCR 失败；消息是用户可读中文。"""


def _clean_page(text: str) -> str:
    """剥离坐标与引用标记，保留文字。"""
    return _REF_RE.sub("", _BOX_RE.sub("", text)).strip()


async def recognize_document(file_path: str, purpose: str = "text_recognition") -> str:
    """识别 PDF/Word/PPT/图片，返回按页拼接的纯文本。

    Args:
        file_path: 本地文件路径。
        purpose: text_recognition 或 rich_layout_recognition。

    Raises:
        OcrError: 未配置、上游失败、响应畸形或识别超时。
    """
    if not DEEPSEEK_API_KEY:
        raise OcrError("OCR 服务未配置")
    data = await asyncio.to_thread(Path(file_path).read_bytes)
    filename = Path(file_path).name
    # 有序元组列表保证 purpose 在 file 之前（官方硬要求，颠倒返回 400）。
    fields = [
        ("purpose", (None, purpose)),
        ("file", (filename, data, "application/octet-stream")),
    ]
    try:
        async with httpx.AsyncClient(timeout=OCR_TIMEOUT_SECONDS) as client:
            response = await client.post(
                tools_endpoint(DEEPSEEK_BASE_URL, "ocr"),
                headers={"Authorization": f"Bearer {DEEPSEEK_API_KEY}"},
                files=fields,
            )
    except _OUTBOUND_ERRORS as e:
        logger.warning("OCR request failed: %s", e)
        raise OcrError("文档识别暂时不可用，请稍后重试") from e
    if response.status_code != 200:
        logger.warning("OCR returned HTTP %d", response.status_code)
        raise OcrError("文档识别暂时不可用，请稍后重试")
    try:
        body = response.json()
    except ValueError as e:
        raise OcrError("文档识别返回了无法解析的内容") from e
    if not isinstance(body, dict):
        raise OcrError("文档识别返回了无法解析的内容")
    # 识别阶段失败仍可能返回 HTTP 200，错误只在 body 里。
    if isinstance(body.get("error"), dict):
        logger.warning("OCR error body: %s", body["error"].get("message"))
        raise OcrError("文档识别失败，请检查文件后重试")
    pages = body.get("pages")
    if not isinstance(pages, list) or not pages:
        raise OcrError("文档识别返回了无法解析的内容")
    parts = []
    for page in pages:
        if not isinstance(page, dict):
            continue
        if page.get("finish_reason") == "length":
            logger.warning("OCR page %s truncated", page.get("index"))
        text = _clean_page(page.get("text") or "")
        if text:
            parts.append(text)
    if not parts:
        raise OcrError("文档里没有可识别的文字")
    return "\n\n".join(parts)
