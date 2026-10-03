"""Chat-model factory tests: provider selection and configuration errors.

These do not call any API — they only assert which client class gets built and
that a missing key fails loudly instead of silently falling back to a local model.
"""

import pytest

import app.services.llm_factory as factory


@pytest.fixture(autouse=True)
def _reset_singleton(monkeypatch):
    """Keep the module-level LLMService singleton from leaking between tests."""
    monkeypatch.setattr(factory.LLMService, "_instance", None)


class TestProviderSelection:
    def test_deepseek_provider_builds_chat_deepseek(self, monkeypatch):
        monkeypatch.setattr(factory, "LLM_PROVIDER", "deepseek")
        monkeypatch.setattr(factory, "DEEPSEEK_API_KEY", "sk-test")
        model = factory.build_chat_model()
        assert type(model).__name__ == "ChatDeepSeek"

    def test_ollama_provider_builds_chat_ollama(self, monkeypatch):
        monkeypatch.setattr(factory, "LLM_PROVIDER", "ollama")
        model = factory.build_chat_model()
        assert type(model).__name__ == "ChatOllama"


class TestDeepSeekConfig:
    def test_missing_api_key_raises_with_actionable_message(self, monkeypatch):
        monkeypatch.setattr(factory, "LLM_PROVIDER", "deepseek")
        monkeypatch.setattr(factory, "DEEPSEEK_API_KEY", "")
        with pytest.raises(RuntimeError) as exc:
            factory.build_chat_model()
        message = str(exc.value)
        assert "DEEPSEEK_API_KEY" in message
        # Must tell the user how to keep working offline.
        assert "LLM_PROVIDER=ollama" in message

    def test_thinking_flag_is_sent_via_extra_body(self, monkeypatch):
        monkeypatch.setattr(factory, "LLM_PROVIDER", "deepseek")
        monkeypatch.setattr(factory, "DEEPSEEK_API_KEY", "sk-test")
        monkeypatch.setattr(factory, "DEEPSEEK_THINKING", "disabled")
        model = factory.build_chat_model()
        assert model.extra_body == {"thinking": {"type": "disabled"}}

    def test_thinking_can_be_enabled(self, monkeypatch):
        monkeypatch.setattr(factory, "LLM_PROVIDER", "deepseek")
        monkeypatch.setattr(factory, "DEEPSEEK_API_KEY", "sk-test")
        monkeypatch.setattr(factory, "DEEPSEEK_THINKING", "enabled")
        model = factory.build_chat_model()
        assert model.extra_body == {"thinking": {"type": "enabled"}}

    def test_model_id_and_base_url_are_forwarded(self, monkeypatch):
        monkeypatch.setattr(factory, "LLM_PROVIDER", "deepseek")
        monkeypatch.setattr(factory, "DEEPSEEK_API_KEY", "sk-test")
        monkeypatch.setattr(factory, "DEEPSEEK_MODEL", "deepseek-flash")
        monkeypatch.setattr(factory, "DEEPSEEK_BASE_URL", "https://api.deepseek.com")
        model = factory.build_chat_model()
        assert model.model_name == "deepseek-flash"
        assert model.api_base == "https://api.deepseek.com"

    def test_max_retries_is_wired(self, monkeypatch):
        monkeypatch.setattr(factory, "LLM_PROVIDER", "deepseek")
        monkeypatch.setattr(factory, "DEEPSEEK_API_KEY", "sk-test")
        monkeypatch.setattr(factory, "LLM_RETRY_COUNT", 4)
        assert factory.build_chat_model().max_retries == 4


class TestOllamaConfig:
    def test_uses_configured_model_and_base_url(self, monkeypatch):
        monkeypatch.setattr(factory, "LLM_PROVIDER", "ollama")
        monkeypatch.setattr(factory, "CHAT_MODEL", "qwen3.5:4b")
        monkeypatch.setattr(factory, "OLLAMA_BASE_URL", "http://localhost:11434")
        model = factory.build_chat_model()
        assert model.model == "qwen3.5:4b"


class TestRegistryAndLabels:
    def test_provider_label_reflects_selection(self, monkeypatch):
        monkeypatch.setattr(factory, "LLM_PROVIDER", "deepseek")
        monkeypatch.setattr(factory, "DEEPSEEK_MODEL", "deepseek-flash")
        monkeypatch.setattr(factory, "DEEPSEEK_THINKING", "disabled")
        assert "deepseek-flash" in factory.provider_label()

    def test_singleton_returns_same_instance(self, monkeypatch):
        monkeypatch.setattr(factory, "LLM_PROVIDER", "ollama")
        assert factory.LLMService.get_instance() is factory.LLMService.get_instance()
