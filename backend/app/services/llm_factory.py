"""对话模型工厂：按 `LLM_PROVIDER` 构建对话模型。"""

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
    """深度思考功能是否对用户开放；只控制开关，不改变默认是否思考。"""
    return LLM_PROVIDER == "deepseek" and DEEPSEEK_THINKING == "enabled"


#: `deepseek-flash` 是当前支持 text+image 的模型；旧别名会被官方路由到它。
_VISION_MODELS = {"deepseek-flash", "deepseek-v4-flash", "deepseek-v4-flash-vision-exp"}


def vision_available() -> bool:
    """当前 provider/model 是否能读图片内容块。"""
    return LLM_PROVIDER == "deepseek" and DEEPSEEK_MODEL in _VISION_MODELS


def _deepseek_extra_body() -> dict[str, Any] | None:
    """DeepSeek 扩展参数；未开启内容安全审核时不传，保持请求最小。"""
    if DEEPSEEK_SAFETY_CHECK == "off":
        return None
    return {"safety_check": {"level": DEEPSEEK_SAFETY_CHECK}}


def _build_deepseek(*, thinking: bool = False, web_search: bool = False) -> BaseChatModel:
    """构建 DeepSeek Responses 模型。

    Args:
        thinking: 是否启用深度思考。
        web_search: 本轮是否允许联网；仅在服务端联网模式下影响工具声明。

    Raises:
        RuntimeError: 未配置 API Key。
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
        # 文档：思考模式不支持 temperature（传入不报错但不生效），因此思考时省略该参数。
        temperature=None if thinking else LLM_TEMPERATURE,
        max_retries=LLM_RETRY_COUNT,
        # 普通请求用 reasoning.effort="none" 显式关闭思考；用户打开「深度思考」时才用配置值。
        use_responses_api=True,
        reasoning_effort=DEEPSEEK_REASONING_EFFORT if thinking else "none",
        server_tools=server_tools,
        extra_body=_deepseek_extra_body(),
        model_kwargs=model_kwargs,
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
        f"effort={DEEPSEEK_REASONING_EFFORT}, "
        f"web={'server' if DEEPSEEK_SERVER_WEB_TOOLS else 'api'}, "
        f"safety={DEEPSEEK_SAFETY_CHECK})"
    ),
    "ollama": f"Ollama ({OLLAMA_CHAT_MODEL} @ {OLLAMA_BASE_URL})",
}


def build_chat_model(*, thinking: bool = False, web_search: bool = False) -> BaseChatModel:
    """为当前配置的 provider 新建一个对话模型。

    Args:
        thinking: 是否启用深度思考，仅在功能已开放时有效，Ollama 不支持。
        web_search: 本轮是否允许联网；服务端联网模式下据此声明联网工具。

    Raises:
        RuntimeError: 请求深度思考但功能未开放。
    """
    if LLM_PROVIDER == "ollama":
        return _build_ollama()
    if thinking and not thinking_available():
        raise RuntimeError("DeepSeek 深度思考未启用")
    return _build_deepseek(thinking=thinking, web_search=web_search)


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
