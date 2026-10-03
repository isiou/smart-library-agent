"""Chat-model factory.

Selects the chat provider from ``LLM_PROVIDER``:

* ``deepseek`` (default) — DeepSeek online API via ``ChatDeepSeek``.
* ``ollama``             — local Ollama via ``ChatOllama``.

Why ``ChatDeepSeek`` instead of a plain OpenAI-compatible client: DeepSeek
requires ``reasoning_content`` to be round-tripped on every turn of a
tool-calling conversation, and returns HTTP 400 if it is not. ``ChatDeepSeek``
implements that contract; a bare OpenAI client does not.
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


def _build_deepseek() -> BaseChatModel:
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

    # `thinking` has no dedicated field on ChatDeepSeek, so it goes via extra_body.
    # See app/config.py for why it defaults to "disabled".
    return ChatDeepSeek(
        model=DEEPSEEK_MODEL,
        api_key=DEEPSEEK_API_KEY,
        api_base=DEEPSEEK_BASE_URL,
        temperature=LLM_TEMPERATURE,
        max_retries=LLM_RETRY_COUNT,
        extra_body={"thinking": {"type": DEEPSEEK_THINKING}},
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


def build_chat_model() -> BaseChatModel:
    """Build a fresh chat model for the configured provider."""
    if LLM_PROVIDER == "ollama":
        return _build_ollama()
    return _build_deepseek()


def provider_label() -> str:
    """Human-readable description of the active chat provider (for /health)."""
    return _PROVIDER_LABEL[LLM_PROVIDER]


class LLMService:
    """Process-wide singleton holder for the configured chat model."""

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
