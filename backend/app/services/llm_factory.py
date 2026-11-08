"""对话模型工厂：按 `LLM_PROVIDER` 构建对话模型。

- `deepseek`（默认）：走 `ChatOpenAI` 的 **Responses API** 调用 DeepSeek；
  Responses 原生支持图片、思考与流式，工具循环也不会再遇到 Chat Completions
  的 `reasoning_content` 回传陷阱。
- `ollama`：走 `ChatOllama` 调用本地 Ollama。

思考模式在构造期决定（`reasoning_effort` 是模型参数）：普通模型固定
`reasoning_effort="none"`；深度思考模型使用 `DEEPSEEK_REASONING_EFFORT`。
`DEEPSEEK_THINKING` 只决定“是否开放这个开关”，不改变普通请求的默认行为。
"""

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
        # Responses 原生支持图片内容块、语义化流式与工具调用；普通请求显式
        # 关闭思考，用户打开「深度思考」时才使用配置的 effort。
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

    `thinking=True` 只在深度思考功能已开放时有效；Ollama 不支持该开关。
    调用方（聊天路由）负责在功能未开放时拒绝 `deep_think`，不要依赖模型静默降级。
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
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance
