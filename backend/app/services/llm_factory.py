"""对话模型工厂：按 ``LLM_PROVIDER`` 构建对话模型。

* ``deepseek``（默认）—— 走 ``ChatDeepSeek`` 调用 DeepSeek 在线 API。
* ``ollama``          —— 走 ``ChatOllama`` 调用本地 Ollama。

为什么用 ``ChatDeepSeek`` 而不是通用 OpenAI 兼容客户端：带 tools 的对话每一轮都必须
回传 ``reasoning_content``，否则 DeepSeek 返回 HTTP 400。``ChatDeepSeek`` 实现了这个
契约，裸 OpenAI 客户端没有。
"""

from __future__ import annotations

import logging
import threading

from langchain_core.language_models.chat_models import BaseChatModel

from app.config import (
    CHAT_MODEL,
    DEEPSEEK_API_KEY,
    DEEPSEEK_BASE_URL,
    DEEPSEEK_MODEL,
    DEEPSEEK_THINKING,
    LLM_PROVIDER,
    LLM_RETRY_COUNT,
    LLM_TEMPERATURE,
    OLLAMA_BASE_URL,
)


logger = logging.getLogger(__name__)


def _build_deepseek(*, thinking: bool | None = None) -> BaseChatModel:
    if not DEEPSEEK_API_KEY:
        raise RuntimeError(
            "LLM_PROVIDER=deepseek but DEEPSEEK_API_KEY is not set.\n"
            "  Set it in backend/.env, e.g.:\n"
            "      DEEPSEEK_API_KEY=sk-xxxxxxxxxxxx\n"
            "  Or switch to the local model for offline development:\n"
            "      LLM_PROVIDER=ollama\n"
            "  Get a key at https://platform.deepseek.com/"
        )

    from langchain_deepseek import ChatDeepSeek

    # `thinking` 在 ChatDeepSeek 上没有独立字段，只能通过 extra_body 传。
    # 为什么默认 "disabled"，见 app/config.py。
    # `thinking` 参数用于**按请求覆盖**（对话页的「深度思考」开关）：
    # None 表示用配置默认值。
    mode = DEEPSEEK_THINKING if thinking is None else ("enabled" if thinking else "disabled")
    return ChatDeepSeek(
        model=DEEPSEEK_MODEL,
        api_key=DEEPSEEK_API_KEY,
        api_base=DEEPSEEK_BASE_URL,
        temperature=LLM_TEMPERATURE,
        max_retries=LLM_RETRY_COUNT,
        extra_body={"thinking": {"type": mode}},
    )


def _build_ollama() -> BaseChatModel:
    from langchain_ollama import ChatOllama

    return ChatOllama(
        model=CHAT_MODEL,
        base_url=OLLAMA_BASE_URL,
        temperature=LLM_TEMPERATURE,
    )


_PROVIDER_LABEL = {
    "deepseek": f"DeepSeek ({DEEPSEEK_MODEL}, thinking={DEEPSEEK_THINKING})",
    "ollama": f"Ollama ({CHAT_MODEL} @ {OLLAMA_BASE_URL})",
}


def build_chat_model(*, thinking: bool | None = None) -> BaseChatModel:
    """为当前配置的 provider 新建一个对话模型。

    `thinking` 显式覆盖思考模式（None = 用 `DEEPSEEK_THINKING` 配置值）。
    Ollama 没有对应的开关，该参数被忽略。
    """
    if LLM_PROVIDER == "ollama":
        return _build_ollama()
    return _build_deepseek(thinking=thinking)


def provider_label() -> str:
    """当前对话 provider 的可读描述（供 /health 使用）。"""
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
