"""DeepSeek 官方端点路径与认证头定义"""

from __future__ import annotations


DEFAULT_BASE_URL = "https://api.deepseek.com"

RESPONSES_PATH = "/responses"
CHAT_COMPLETIONS_PATH = "/chat/completions"
MODELS_PATH = "/models"
FILES_PATH = "/files"
TOOLS_PREFIX = "/v1/tools"


def api_base(base: str) -> str:
    """规范化接口基址

    Args:
        base: 配置的基址

    Returns:
        文本结果
    """
    value = (base or "").strip().rstrip("/")
    return value or DEFAULT_BASE_URL


def api_url(base: str, path: str) -> str:
    """拼接基址与端点路径

    Args:
        base: 配置的基址
        path: 以斜杠开头的端点路径

    Returns:
        文本结果
    """
    return f"{api_base(base)}{path}"


def tools_endpoint(base: str, name: str) -> str:
    """拼接工具端点地址

    Args:
        base: 配置的基址
        name: 工具名称

    Returns:
        文本结果
    """
    root = api_base(base)
    if root.endswith("/v1"):
        root = root[: -len("/v1")]
    return f"{root}{TOOLS_PREFIX}/{name}"


def auth_headers(api_key: str) -> dict[str, str]:
    """生成接口认证头

    Args:
        api_key: 接口认证密钥

    Returns:
        处理结果
    """
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }


TTS_PATH = "/v1/tools/tts"


def tts_ws_url(base: str, voice_id: str) -> str:
    """拼接语音合成 WebSocket 地址

    Args:
        base: 配置的基址
        voice_id: 音色标识

    Returns:
        文本结果
    """
    root = api_base(base)
    if root.endswith("/v1"):
        root = root[: -len("/v1")]
    root = root.replace("https://", "wss://").replace("http://", "ws://")
    return f"{root}{TTS_PATH}?voice_id={voice_id}&format=pcm&filter_markdown=true"
