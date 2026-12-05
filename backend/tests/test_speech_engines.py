"""语音引擎解析：配置与凭据决定 TTS/ASR 走 DeepSeek 还是浏览器"""

import app.services.speech.engines as engines_mod
from app.services.speech.engines import resolve_speech_engines


class TestResolve:
    def test_auto_with_key_uses_deepseek(self, monkeypatch):
        """测试auto键使用DeepSeek信息"""
        monkeypatch.setattr(engines_mod, "SPEECH_PROVIDER", "auto")
        monkeypatch.setattr(engines_mod, "DEEPSEEK_API_KEY", "k")
        assert resolve_speech_engines() == {"tts": "deepseek", "asr": "deepseek"}

    def test_auto_without_key_falls_back_to_browser(self, monkeypatch):
        """测试auto键fallsbrowser信息"""
        monkeypatch.setattr(engines_mod, "SPEECH_PROVIDER", "auto")
        monkeypatch.setattr(engines_mod, "DEEPSEEK_API_KEY", "")
        assert resolve_speech_engines() == {"tts": "browser", "asr": "browser"}

    def test_browser_forces_browser_even_with_key(self, monkeypatch):
        """测试browserforcesbrowsereven键信息"""
        monkeypatch.setattr(engines_mod, "SPEECH_PROVIDER", "browser")
        monkeypatch.setattr(engines_mod, "DEEPSEEK_API_KEY", "k")
        assert resolve_speech_engines() == {"tts": "browser", "asr": "browser"}

    def test_deepseek_without_key_is_none(self, monkeypatch):
        """测试DeepSeek键判断空信息"""
        monkeypatch.setattr(engines_mod, "SPEECH_PROVIDER", "deepseek")
        monkeypatch.setattr(engines_mod, "DEEPSEEK_API_KEY", "")
        assert resolve_speech_engines() == {"tts": "none", "asr": "none"}
