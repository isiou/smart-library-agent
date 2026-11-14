"""对话模型工厂：按 `LLM_PROVIDER` 构建对话模型。"""

from __future__ import annotations

import logging
import threading

from langchain_core.language_models.chat_models import BaseChatModel

from app.config import (
    DEEPSEEK_API_KEY,
    DEEPSEEK_BASE_URL,
    DEEPSEEK_MODEL,
    DEEPSEEK_REASONING_EFFORT,
    DEEPSEEK_THINKING,
    LLM_PROVIDER,
    LLM_RETRY_COUNT,
    LLM_TEMPERATURE,
    OLLAMA_BASE_URL,
    OLLAMA_CHAT_MODEL,
)


logger = logging.getLogger(__name__)


def thinking_available() -> bool:
    """深度思考功能是否对用户开放；只控制开关，不改变默认是否思考。"""
    return LLM_PROVIDER == "deepseek" and DEEPSEEK_THINKING == "enabled"


#: `deepseek-flash` 是当前支持 text+image 的模型；旧别名会被官方路由到它。
_VISION_MODELS = {"deepseek-flash", "deepseek-v4-flash", "deepseek-v4-flash-vision-exp"}


def vision_available() -> bool:
    """当前 provider/model 是否能读图片内容块。"""
    return LLM_PROVIDER == "deepseek" and DEEPSEEK_MODEL in _VISION_MODELS


def _build_deepseek(*, thinking: bool = False) -> BaseChatModel:
    if not DEEPSEEK_API_KEY:
        raise RuntimeError(
            "LLM_PROVIDER=deepseek but DEEPSEEK_API_KEY is not set.\n"
            "  Set it in backend/.env, e.g.:\n"
            "      DEEPSEEK_API_KEY=sk-xxxxxxxxxxxx\n"
            "  Or switch to the local model for offline development:\n"
            "      LLM_PROVIDER=ollama\n"
            "  Get a key at https://platform.deepseek.com/"
        )

    from langchain_openai import ChatOpenAI

    from app.services.deepseek_responses import install_reasoning_text_stream

    install_reasoning_text_stream()
    effort = DEEPSEEK_REASONING_EFFORT if thinking else "none"
    return ChatOpenAI(
        model=DEEPSEEK_MODEL,
        api_key=DEEPSEEK_API_KEY,
        base_url=DEEPSEEK_BASE_URL,
        temperature=LLM_TEMPERATURE,
        max_retries=LLM_RETRY_COUNT,
        # 普通请求显式关闭思考，用户打开「深度思考」时才使用配置的 effort。
        use_responses_api=True,
        reasoning_effort=effort,
    )


def _build_ollama() -> BaseChatModel:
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
        f"effort={DEEPSEEK_REASONING_EFFORT})"
    ),
    "ollama": f"Ollama ({OLLAMA_CHAT_MODEL} @ {OLLAMA_BASE_URL})",
}


def build_chat_model(*, thinking: bool = False) -> BaseChatModel:
    """为当前配置的 provider 新建一个对话模型。

    Args:
        thinking: 是否启用深度思考，仅在功能已开放时有效，Ollama 不支持。

    Raises:
        RuntimeError: 请求深度思考但功能未开放。
    """
    if LLM_PROVIDER == "ollama":
        return _build_ollama()
    if thinking and not thinking_available():
        raise RuntimeError("DeepSeek 深度思考未启用")
    return _build_deepseek(thinking=thinking)


def provider_label() -> str:
    """当前对话 provider 的可读描述，用于启动日志与初始化日志。"""
    return _PROVIDER_LABEL[LLM_PROVIDER]


class LLMService:
    """进程级单例，持有配置好的对话模型。"""

    _instance: LLMService | None = None
    _lock = threading.Lock()

    def __init__(self) -> None:
        self.llm = build_chat_model()
        logger.info("Chat provider initialised: %s", provider_label())

    @classmethod
    def get_instance(cls) -> LLMService:
        """返回共享实例，首次使用时创建。"""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance
