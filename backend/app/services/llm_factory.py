"""对话模型工厂"""

from __future__ import annotations

import logging
import threading
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel

from app.config import (
    DEEPSEEK_API_KEY,
    DEEPSEEK_BASE_URL,
    DEEPSEEK_MAX_OUTPUT_TOKENS,
    DEEPSEEK_MODEL,
    DEEPSEEK_REASONING_EFFORT,
    DEEPSEEK_SAFETY_CHECK,
    DEEPSEEK_SERVER_WEB_TOOLS,
    DEEPSEEK_THINKING,
    LLM_PROVIDER,
    LLM_RETRY_COUNT,
    LLM_TEMPERATURE,
    OLLAMA_BASE_URL,
    OLLAMA_CHAT_MODEL,
)
from app.services.deepseek import (
    SERVER_WEB_TOOLS,
    DeepSeekChatOpenAI,
    api_base,
    install_reasoning_text_stream,
    server_web_tools_available,
)


logger = logging.getLogger(__name__)


def thinking_available() -> bool:
    """判断深度思考功能是否对用户开放

    Returns:
        布尔结果
    """
    return LLM_PROVIDER == "deepseek" and DEEPSEEK_THINKING == "enabled"


# 当前支持图文输入的对话模型
_VISION_MODELS = {"deepseek-flash"}


def vision_available() -> bool:
    """判断当前模型是否支持图片输入

    Returns:
        布尔结果
    """
    return LLM_PROVIDER == "deepseek" and DEEPSEEK_MODEL in _VISION_MODELS


def _deepseek_extra_body() -> dict[str, Any] | None:
    """生成 DeepSeek 内容安全扩展参数"""
    if DEEPSEEK_SAFETY_CHECK == "off":
        return None
    return {"safety_check": {"level": DEEPSEEK_SAFETY_CHECK}}


def _build_deepseek(*, thinking: bool = False, web_search: bool = False) -> BaseChatModel:
    """构建 DeepSeek Responses 对话模型

    Args:
        thinking: 是否启用深度思考
        web_search: 是否允许联网

    Raises:
        RuntimeError: 未配置 API Key
    """
    if not DEEPSEEK_API_KEY:
        raise RuntimeError(
            "LLM_PROVIDER=deepseek but DEEPSEEK_API_KEY is not set.\n"
            "  Set it in backend/.env, e.g.:\n"
            "      DEEPSEEK_API_KEY=sk-xxxxxxxxxxxx\n"
            "  Or switch to the local model for offline development:\n"
            "      LLM_PROVIDER=ollama\n"
            "  Get a key at https://platform.deepseek.com/"
        )

    install_reasoning_text_stream()

    server_tools = SERVER_WEB_TOOLS if (web_search and server_web_tools_available()) else ()
    model_kwargs = {"max_output_tokens": DEEPSEEK_MAX_OUTPUT_TOKENS} if DEEPSEEK_MAX_OUTPUT_TOKENS else {}
    return DeepSeekChatOpenAI(
        model=DEEPSEEK_MODEL,
        api_key=DEEPSEEK_API_KEY,
        base_url=api_base(DEEPSEEK_BASE_URL),
        # 思考模式省略 temperature 参数
        temperature=None if thinking else LLM_TEMPERATURE,
        max_retries=LLM_RETRY_COUNT,
        # 普通请求显式关闭思考
        use_responses_api=True,
        reasoning_effort=DEEPSEEK_REASONING_EFFORT if thinking else "none",
        server_tools=server_tools,
        extra_body=_deepseek_extra_body(),
        model_kwargs=model_kwargs,
    )


def _build_ollama() -> BaseChatModel:
    """构建Ollama信息"""
    from langchain_ollama import ChatOllama

    return ChatOllama(
        model=OLLAMA_CHAT_MODEL,
        base_url=OLLAMA_BASE_URL,
        temperature=LLM_TEMPERATURE,
    )


_PROVIDER_LABEL = {
    "deepseek": (
        f"DeepSeek ({DEEPSEEK_MODEL}, Responses API, "
        f"thinking={'available' if DEEPSEEK_THINKING == 'enabled' else 'disabled'}, "
        f"effort={DEEPSEEK_REASONING_EFFORT}, "
        f"web={'server' if DEEPSEEK_SERVER_WEB_TOOLS else 'api'}, "
        f"safety={DEEPSEEK_SAFETY_CHECK})"
    ),
    "ollama": f"Ollama ({OLLAMA_CHAT_MODEL} @ {OLLAMA_BASE_URL})",
}


def build_chat_model(*, thinking: bool = False, web_search: bool = False) -> BaseChatModel:
    """按当前配置构建对话模型

    Args:
        thinking: 是否启用深度思考
        web_search: 是否允许联网

    Raises:
        RuntimeError: 请求深度思考但功能未开放

    Returns:
        处理结果
    """
    if LLM_PROVIDER == "ollama":
        return _build_ollama()
    if thinking and not thinking_available():
        raise RuntimeError("DeepSeek 深度思考未启用")
    return _build_deepseek(thinking=thinking, web_search=web_search)


def provider_label() -> str:
    """返回当前对话 provider 的可读描述

    Returns:
        文本结果
    """
    return _PROVIDER_LABEL[LLM_PROVIDER]


class LLMService:
    """对话模型进程级单例"""

    _instance: LLMService | None = None
    _lock = threading.Lock()

    def __init__(self) -> None:
        """初始化信息"""
        self.llm = build_chat_model()
        logger.info("对话模型提供方已初始化 %s", provider_label())

    @classmethod
    def get_instance(cls) -> LLMService:
        """获取共享对话模型实例

        Returns:
            处理结果
        """
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance
