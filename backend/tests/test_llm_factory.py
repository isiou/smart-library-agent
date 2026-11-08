"""
对话模型工厂的 Provider 选择与配置错误，缺密钥时必须大声失败

DeepSeek 走 ChatOpenAI 的 Responses API；思考是模型构造参数，普通请求固定
`reasoning_effort="none"`，只有深度思考模型才使用配置的 effort。
"""

import pytest

import app.services.llm_factory as factory


@pytest.fixture(autouse=True)
def _reset_singleton(monkeypatch):
    """
    把模块级的 `LLMService` 单例复位，避免状态串到下一个用例
    """
    monkeypatch.setattr(factory.LLMService, "_instance", None)


class TestProviderSelection:
    def test_deepseek_provider_builds_responses_chat_model(self, monkeypatch):
        monkeypatch.setattr(factory, "LLM_PROVIDER", "deepseek")
        monkeypatch.setattr(factory, "DEEPSEEK_API_KEY", "sk-test")
        model = factory.build_chat_model()
        assert type(model).__name__ == "ChatOpenAI"
        assert model.use_responses_api is True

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
        # 报错里要告诉用户怎么继续离线工作
        assert "LLM_PROVIDER=ollama" in message

    def test_normal_model_disables_reasoning(self, monkeypatch):
        monkeypatch.setattr(factory, "LLM_PROVIDER", "deepseek")
        monkeypatch.setattr(factory, "DEEPSEEK_API_KEY", "sk-test")
        monkeypatch.setattr(factory, "DEEPSEEK_THINKING", "enabled")
        assert factory.build_chat_model().reasoning_effort == "none"

    def test_thinking_model_uses_configured_effort(self, monkeypatch):
        monkeypatch.setattr(factory, "LLM_PROVIDER", "deepseek")
        monkeypatch.setattr(factory, "DEEPSEEK_API_KEY", "sk-test")
        monkeypatch.setattr(factory, "DEEPSEEK_THINKING", "enabled")
        monkeypatch.setattr(factory, "DEEPSEEK_REASONING_EFFORT", "max")
        model = factory.build_chat_model(thinking=True)
        assert model.reasoning_effort == "max"

    def test_thinking_model_rejected_when_feature_disabled(self, monkeypatch):
        monkeypatch.setattr(factory, "LLM_PROVIDER", "deepseek")
        monkeypatch.setattr(factory, "DEEPSEEK_API_KEY", "sk-test")
        monkeypatch.setattr(factory, "DEEPSEEK_THINKING", "disabled")
        with pytest.raises(RuntimeError):
            factory.build_chat_model(thinking=True)

    def test_capabilities_follow_config(self, monkeypatch):
        monkeypatch.setattr(factory, "LLM_PROVIDER", "deepseek")
        monkeypatch.setattr(factory, "DEEPSEEK_THINKING", "enabled")
        monkeypatch.setattr(factory, "DEEPSEEK_MODEL", "deepseek-flash")
        assert factory.thinking_available() is True
        assert factory.vision_available() is True

        monkeypatch.setattr(factory, "DEEPSEEK_MODEL", "deepseek-v4-pro")
        assert factory.vision_available() is False

        monkeypatch.setattr(factory, "DEEPSEEK_THINKING", "disabled")
        assert factory.thinking_available() is False

    def test_model_id_and_base_url_are_forwarded(self, monkeypatch):
        monkeypatch.setattr(factory, "LLM_PROVIDER", "deepseek")
        monkeypatch.setattr(factory, "DEEPSEEK_API_KEY", "sk-test")
        monkeypatch.setattr(factory, "DEEPSEEK_MODEL", "deepseek-flash")
        monkeypatch.setattr(factory, "DEEPSEEK_BASE_URL", "https://api.deepseek.com")
        model = factory.build_chat_model()
        assert model.model_name == "deepseek-flash"
        assert model.openai_api_base == "https://api.deepseek.com"

    def test_max_retries_is_wired(self, monkeypatch):
        monkeypatch.setattr(factory, "LLM_PROVIDER", "deepseek")
        monkeypatch.setattr(factory, "DEEPSEEK_API_KEY", "sk-test")
        monkeypatch.setattr(factory, "LLM_RETRY_COUNT", 4)
        assert factory.build_chat_model().max_retries == 4


class TestOllamaConfig:
    def test_uses_configured_model_and_base_url(self, monkeypatch):
        monkeypatch.setattr(factory, "LLM_PROVIDER", "ollama")
        monkeypatch.setattr(factory, "OLLAMA_CHAT_MODEL", "qwen3.5:4b")
        monkeypatch.setattr(factory, "OLLAMA_BASE_URL", "http://localhost:11434")
        model = factory.build_chat_model()
        assert model.model == "qwen3.5:4b"


class TestRegistryAndLabels:
    def test_provider_label_reflects_selection(self, monkeypatch):
        monkeypatch.setattr(factory, "LLM_PROVIDER", "deepseek")
        monkeypatch.setattr(factory, "DEEPSEEK_MODEL", "deepseek-flash")
        monkeypatch.setattr(factory, "DEEPSEEK_THINKING", "enabled")
        assert "deepseek-flash" in factory.provider_label()
        assert "Responses API" in factory.provider_label()

    def test_singleton_returns_same_instance(self, monkeypatch):
        monkeypatch.setattr(factory, "LLM_PROVIDER", "ollama")
        assert factory.LLMService.get_instance() is factory.LLMService.get_instance()
