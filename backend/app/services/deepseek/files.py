"""DeepSeek Files API：上传解析与删除；purpose 字段必须先于 file。"""

from __future__ import annotations

import logging

import httpx

from app.config import DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL
from app.services.deepseek.endpoints import FILES_PATH, api_base


logger = logging.getLogger(__name__)

# 上传加服务端解析的总超时：解析最长 120 秒，留上传余量。
UPLOAD_TIMEOUT_SECONDS = 180.0
DELETE_TIMEOUT_SECONDS = 15.0
# 文件有效期 30 天，到期上游自动清理。
FILE_TTL_SECONDS = 2592000
# httpx.InvalidURL 不继承 HTTPError，畸形基址在组装请求时就抛出，必须单独并入。
_OUTBOUND_ERRORS = (httpx.HTTPError, httpx.InvalidURL)


class FileApiError(RuntimeError):
    """Files API 失败；消息是用户可读中文。"""


async def upload_file(data: bytes, filename: str, purpose: str) -> dict:
    """上传文件并等待服务端解析完成，返回文件对象（含 id 与 expires_at）。

    Args:
        data: 文件字节。
        filename: 文件名。
        purpose: text_recognition / rich_layout_recognition / user_data。

    Raises:
        FileApiError: 未配置、上游失败或响应畸形。
    """
    if not DEEPSEEK_API_KEY:
        raise FileApiError("文件解析服务未配置")
    url = f"{api_base(DEEPSEEK_BASE_URL)}{FILES_PATH}"
    # 有序元组列表保证 purpose 在 file 之前（官方硬要求，颠倒返回 400）。
    fields = [
        ("purpose", (None, purpose)),
        ("expires_after[anchor]", (None, "created_at")),
        ("expires_after[seconds]", (None, str(FILE_TTL_SECONDS))),
        ("file", (filename, data, "application/octet-stream")),
    ]
    try:
        async with httpx.AsyncClient(timeout=UPLOAD_TIMEOUT_SECONDS) as client:
            response = await client.post(
                url, headers={"Authorization": f"Bearer {DEEPSEEK_API_KEY}"}, files=fields
            )
    except _OUTBOUND_ERRORS as e:
        logger.warning("Files upload failed: %s", e)
        raise FileApiError("文件解析暂时不可用，请稍后重试") from e
    if response.status_code != 200:
        logger.warning("Files upload returned HTTP %d", response.status_code)
        # 4xx 是这份文件本身不被接受，原样重传没有意义
        if 400 <= response.status_code < 500:
            raise FileApiError("文件格式或大小不受支持，请检查后重新上传")
        raise FileApiError("文件解析暂时不可用，请稍后重试")
    try:
        body = response.json()
    except ValueError as e:
        raise FileApiError("文件解析返回了无法解析的内容") from e
    if not isinstance(body, dict) or not isinstance(body.get("id"), str):
        raise FileApiError("文件解析返回了无法解析的内容")
    return body


async def delete_file(file_id: str) -> bool:
    """best-effort 删除远端文件；失败只记日志，不阻断调用方。"""
    if not DEEPSEEK_API_KEY or not file_id:
        return False
    url = f"{api_base(DEEPSEEK_BASE_URL)}{FILES_PATH}/{file_id}"
    try:
        async with httpx.AsyncClient(timeout=DELETE_TIMEOUT_SECONDS) as client:
            response = await client.request(
                "DELETE", url, headers={"Authorization": f"Bearer {DEEPSEEK_API_KEY}"}
            )
        return response.status_code == 200
    except _OUTBOUND_ERRORS:
        logger.warning("Files delete failed for %s", file_id)
        return False
