"""DeepSeek ASR 代理：校验音频形状，整段转发转写。"""

from __future__ import annotations

import logging
import struct

import httpx

from app.config import DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL
from app.services.deepseek.endpoints import tools_endpoint


logger = logging.getLogger(__name__)

MAX_ASR_BYTES = 8 * 1024 * 1024
MAX_ASR_SECONDS = 120
ASR_TIMEOUT_SECONDS = 60.0

# 零长 chunk 可让遍历在上传上限内空转，超过该块数按无效音频处理。
MAX_WAV_CHUNKS = 16

# Ogg 页固定头 27 字节，granule position 在偏移 6 的 8 字节小端；Opus 按 48kHz 计数。
_OGG_HEADER_BYTES = 27
_OGG_GRANULE_OFFSET = 6
_OPUS_GRANULE_RATE = 48000
# 单页最大约 65 KiB，末页页头必然落在尾部窗口内；窗口与候选数一起把扫描成本限成常数。
_OGG_SCAN_BYTES = 96 * 1024
_OGG_SCAN_PAGES = 256


class AsrError(RuntimeError):
    """音频不合法或上游转写失败；消息是用户可读中文。"""


class AsrUnavailable(AsrError):
    """上游服务不可用；与音频校验失败区分。"""


def _wav_seconds(data: bytes) -> float | None:
    """解析 WAV 头时长；不是有效 16 位 PCM WAV 时返回 None。"""
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return None
    pos = 12
    byte_rate = 0
    data_size = None
    chunks = 0
    try:
        while pos + 8 <= len(data):
            chunks += 1
            if chunks > MAX_WAV_CHUNKS:
                return None
            chunk_id = data[pos : pos + 4]
            size = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
            if chunk_id == b"fmt " and size >= 16:
                # 块头声明的长度可能超出剩余字节，解包前先确认 fmt 载荷完整。
                if pos + 24 > len(data):
                    return None
                audio_format, _channels, _rate, byte_rate, _align, bits = struct.unpack(
                    "<HHIIHH", data[pos + 8 : pos + 24]
                )
                if audio_format != 1 or bits != 16:
                    return None
            elif chunk_id == b"data":
                data_size = size
                break
            pos += 8 + size + (size % 2)
    except struct.error:
        return None
    if not byte_rate or data_size is None:
        return None
    return data_size / byte_rate


def _ogg_page_seconds(data: bytes, pos: int) -> float | None:
    """解析从 `pos` 开始的 Ogg 页时长；页不完整或 granule 缺省时返回 None。"""
    if pos + _OGG_HEADER_BYTES > len(data):
        return None
    page_segments = data[pos + 26]
    body_start = pos + _OGG_HEADER_BYTES + page_segments
    if body_start > len(data):
        return None
    # 段表各项之和是页体长度；页没有完整落在缓冲区内就不能信它的 granule。
    if body_start + sum(data[pos + _OGG_HEADER_BYTES : body_start]) > len(data):
        return None
    granule = struct.unpack("<q", data[pos + _OGG_GRANULE_OFFSET : pos + _OGG_GRANULE_OFFSET + 8])[0]
    # -1 表示该页没有完整包，时长要退到前一个有效页。
    if granule < 0:
        return None
    return granule / _OPUS_GRANULE_RATE


def _ogg_seconds(data: bytes) -> float | None:
    """从尾部扫描 Ogg 页取最后一个有效 granule 换算秒数；解析不出时返回 None。"""
    window_start = max(0, len(data) - _OGG_SCAN_BYTES)
    pos = data.rfind(b"OggS", window_start)
    scanned = 0
    while pos >= 0 and scanned < _OGG_SCAN_PAGES:
        seconds = _ogg_page_seconds(data, pos)
        if seconds is not None:
            return seconds
        scanned += 1
        pos = data.rfind(b"OggS", window_start, pos)
    return None


def validate_audio(data: bytes) -> str:
    """校验音频形状并返回类型（wav/opus）。

    Args:
        data: 完整音频字节。

    Raises:
        AsrError: 空音频、超 8MiB、WAV 或 Ogg 超 120 秒、格式不支持。
    """
    if not data:
        raise AsrError("音频为空，请重新录音")
    if len(data) > MAX_ASR_BYTES:
        raise AsrError("音频过大，请控制在 8 MiB 以内")
    seconds = _wav_seconds(data)
    if seconds is not None:
        if seconds > MAX_ASR_SECONDS:
            raise AsrError("音频过长，请控制在 120 秒以内")
        return "wav"
    if data[:4] == b"OggS":
        if (_ogg_seconds(data) or 0) > MAX_ASR_SECONDS:
            raise AsrError("音频过长，请控制在 120 秒以内")
        return "opus"
    raise AsrError("不支持的音频格式，请使用 WAV 或 Ogg Opus")


async def transcribe(data: bytes, filename: str) -> dict:
    """调用 DeepSeek ASR 整段转写，返回 `{text, duration_ms}`。

    Args:
        data: 已通过校验的音频字节。
        filename: 上报给上游的文件名。

    Raises:
        AsrUnavailable: 未配置、上游失败或响应畸形。
    """
    if not DEEPSEEK_API_KEY:
        raise AsrUnavailable("语音识别服务未配置")
    url = tools_endpoint(DEEPSEEK_BASE_URL, "asr")
    try:
        async with httpx.AsyncClient(timeout=ASR_TIMEOUT_SECONDS) as client:
            response = await client.post(
                url,
                headers={"Authorization": f"Bearer {DEEPSEEK_API_KEY}"},
                files={"file": (filename, data, "application/octet-stream")},
            )
    except httpx.HTTPError as e:
        logger.warning("ASR upstream request failed: %s", e)
        raise AsrUnavailable("语音识别暂时不可用，请稍后重试") from e
    if response.status_code != 200:
        logger.warning("ASR upstream returned HTTP %d", response.status_code)
        raise AsrUnavailable("语音识别暂时不可用，请稍后重试")
    try:
        body = response.json()
    except ValueError as e:
        raise AsrUnavailable("语音识别返回了无法解析的内容") from e
    text = body.get("text") if isinstance(body, dict) else None
    if not isinstance(text, str):
        raise AsrUnavailable("语音识别返回了无法解析的内容")
    duration = body.get("duration_ms")
    return {"text": text.strip(), "duration_ms": duration if isinstance(duration, int) else 0}
