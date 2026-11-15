"""语音引擎解析：配置与凭据决定 TTS/ASR 引擎。"""

from __future__ import annotations

from app.config import DEEPSEEK_API_KEY, SPEECH_PROVIDER


def resolve_speech_engines() -> dict[str, str]:
    """返回 TTS/ASR 引擎；none 表示功能不可用，前端隐藏入口。"""
    if SPEECH_PROVIDER == "browser":
        return {"tts": "browser", "asr": "browser"}
    if not DEEPSEEK_API_KEY:
        if SPEECH_PROVIDER == "deepseek":
            return {"tts": "none", "asr": "none"}
        return {"tts": "browser", "asr": "browser"}
    return {"tts": "deepseek", "asr": "deepseek"}
