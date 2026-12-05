"""DeepSeek Files API 上传与删除"""

from __future__ import annotations

import logging

import httpx

from app.config import DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL
from app.services.deepseek.endpoints import FILES_PATH, api_base


logger = logging.getLogger(__name__)

# 上传与服务端解析的总超时秒数
UPLOAD_TIMEOUT_SECONDS = 180.0
DELETE_TIMEOUT_SECONDS = 15.0
# 远端文件有效期天数
FILE_TTL_SECONDS = 2592000
# 将畸形基址异常并入文件 API 错误
_OUTBOUND_ERRORS = (httpx.HTTPError, httpx.InvalidURL)


class FileApiError(RuntimeError):
    """Files API 调用失败"""


async def upload_file(data: bytes, filename: str, purpose: str) -> dict:
    """上传文件并等待解析完成

    Args:
        data: 文件字节
        filename: 文件名
        purpose: 文件用途

    Raises:
        FileApiError: 未配置、上游失败或响应畸形

    Returns:
        字典结果
    """
    if not DEEPSEEK_API_KEY:
        raise FileApiError("文件解析服务未配置")
    url = f"{api_base(DEEPSEEK_BASE_URL)}{FILES_PATH}"
    # 有序元组保证 purpose 字段先于 file 字段
    fields = [
        ("purpose", (None, purpose)),
        ("expires_after[anchor]", (None, "created_at")),
        ("expires_after[seconds]", (None, str(FILE_TTL_SECONDS))),
        ("file", (filename, data, "application/octet-stream")),
    ]
    try:
        async with httpx.AsyncClient(timeout=UPLOAD_TIMEOUT_SECONDS) as client:
            response = await client.post(
                url,
                headers={"Authorization": f"Bearer {DEEPSEEK_API_KEY}"},
                files=fields,
            )
    except _OUTBOUND_ERRORS as e:
        logger.warning("文件上传失败：%s", e)
        raise FileApiError("文件解析暂时不可用，请稍后重试") from e
    if response.status_code != 200:
        logger.warning("文件上传返回 HTTP %d", response.status_code)
        # 4xx 错误不重试上传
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
    """尽力删除远端文件并记录失败日志

    Args:
        file_id: 文本结果

    Returns:
        布尔结果
    """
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
        logger.warning("文件 %s 删除失败", file_id)
        return False
