"""ASR 音频校验与代理端点：形状限界、上游转发、限流与能力端点"""

import struct

import httpx
import pytest

import app.services.speech.asr as asr_mod
from app.services.speech.asr import AsrError, AsrUnavailable, validate_audio


def _wav(seconds: float = 1.0, rate: int = 16000) -> bytes:
    """构造 16 位 PCM 单声道 WAV"""
    n = int(seconds * rate)
    data = b"\x00\x00" * n
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(data),
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        rate,
        rate * 2,
        2,
        16,
        b"data",
        len(data),
    )
    return header + data


def _truncated_fmt_wav() -> bytes:
    """构造 44 字节畸形 WAV：fmt 声明 size=16 但只剩 8 字节"""
    return (
        b"RIFF"
        + struct.pack("<I", 36)
        + b"WAVE"
        + b"JUNK"
        + struct.pack("<I", 8)
        + b"\x00" * 8
        + b"fmt "
        + struct.pack("<I", 16)
        + b"\x00" * 8
    )


def _junk_chunks(count: int) -> bytes:
    """构造 `count` 个零长未知 chunk"""
    return (b"JUNK" + struct.pack("<I", 0)) * count


def _ogg_page(granule: int, payload: bytes = b"\x00" * 16) -> bytes:
    """构造单段 Ogg 页：27 字节固定头 + 1 字节段表 + 载荷"""
    header = (
        b"OggS"
        + bytes([0, 0])
        + struct.pack("<q", granule)
        + struct.pack("<I", 1)
        + struct.pack("<I", 0)
        + struct.pack("<I", 0)
        + bytes([1, len(payload)])
    )
    return header + payload


class TestValidate:
    def test_accepts_wav(self):
        """测试接受wav信息"""
        assert validate_audio(_wav()) == "wav"

    def test_accepts_ogg(self):
        """测试接受ogg信息"""
        assert validate_audio(b"OggS" + b"\x00" * 100) == "opus"

    def test_accepts_ogg_within_duration(self):
        """granule 换算 60 秒的 Ogg 在 120 秒上限内"""
        assert validate_audio(_ogg_page(60 * 48000)) == "opus"

    def test_rejects_long_ogg(self):
        """回归绊线：Ogg 曾完全绕过时长上限，长音频可以无限占用游客端点的上游成本"""
        with pytest.raises(AsrError) as exc:
            validate_audio(_ogg_page(121 * 48000))
        assert "过长" in str(exc.value)

    def test_ogg_uses_last_valid_granule(self):
        """末页 granule=-1 时取前一个有效页，不能因末页缺值就跳过时长检查"""
        assert validate_audio(_ogg_page(60 * 48000) + _ogg_page(-1)) == "opus"
        with pytest.raises(AsrError):
            validate_audio(_ogg_page(121 * 48000) + _ogg_page(-1))

    def test_ogg_without_granule_falls_back_to_size(self):
        """整段解析不出有效 granule 时按体积放行，交给上游兜底"""
        assert validate_audio(_ogg_page(-1)) == "opus"

    def test_ogg_header_flood_falls_back(self):
        """伪造大量 `OggS` 时解析不出有效页，走体积兜底而不是抛错"""
        assert validate_audio(b"OggS" * 3000) == "opus"

    def test_rejects_empty(self):
        """测试拒绝空值信息"""
        with pytest.raises(AsrError):
            validate_audio(b"")

    def test_rejects_oversize(self):
        """测试拒绝oversize信息"""
        with pytest.raises(AsrError):
            validate_audio(b"\x00" * (8 * 1024 * 1024 + 1))

    def test_rejects_long_wav(self):
        """测试拒绝longwav信息"""
        with pytest.raises(AsrError):
            validate_audio(_wav(seconds=121))

    def test_rejects_unknown_format(self):
        """测试拒绝未知格式信息"""
        with pytest.raises(AsrError):
            validate_audio(b"ID3" + b"\x00" * 100)

    def test_rejects_truncated_fmt_chunk(self):
        """fmt 声明 16 字节但缓冲区不足时不能抛 struct.error"""
        payload = _truncated_fmt_wav()
        assert len(payload) == 44
        with pytest.raises(AsrError):
            validate_audio(payload)

    def test_rejects_chunk_flood_before_audio(self):
        """零长 chunk 超过遍历上限后，即使后面有合法 fmt/data 也判为无效"""
        samples = b"\x00\x00" * 1600
        fmt = struct.pack("<4sIHHIIHH", b"fmt ", 16, 1, 1, 16000, 32000, 2, 16)
        body = _junk_chunks(17) + fmt + b"data" + struct.pack("<I", len(samples)) + samples
        payload = b"RIFF" + struct.pack("<I", 4 + len(body)) + b"WAVE" + body
        with pytest.raises(AsrError):
            validate_audio(payload)

    def test_rejects_zero_length_chunk_loop(self):
        """整段零长 chunk 不进入逐块空转"""
        payload = b"RIFF" + struct.pack("<I", 36) + b"WAVE" + _junk_chunks(64)
        with pytest.raises(AsrError):
            validate_audio(payload)


class TestTranscribe:
    @pytest.mark.asyncio
    async def test_forwards_multipart_and_maps_response(self, mock_httpx, monkeypatch):
        """测试forwardsmultipartmaps响应信息

        Args:
            mock_httpx: 参数值
            monkeypatch: 参数值

        Returns:
            处理结果
        """
        monkeypatch.setattr(asr_mod, "DEEPSEEK_API_KEY", "k")
        monkeypatch.setattr(asr_mod, "DEEPSEEK_BASE_URL", "https://api.deepseek.com")
        seen = {}

        def handler(request):
            """处理器信息"""
            seen["url"] = str(request.url)
            seen["auth"] = request.headers["Authorization"]
            seen["content_type"] = request.headers["Content-Type"]
            return httpx.Response(200, json={"request_id": "r", "text": " 你好 ", "duration_ms": 1200})

        mock_httpx(handler)
        result = await asr_mod.transcribe(_wav(), "speech.wav")
        assert seen["url"] == "https://api.deepseek.com/v1/tools/asr"
        assert seen["auth"] == "Bearer k"
        assert seen["content_type"].startswith("multipart/form-data")
        assert result == {"text": "你好", "duration_ms": 1200}

    @pytest.mark.asyncio
    async def test_upstream_error_is_readable(self, mock_httpx, monkeypatch):
        """测试upstream错误判断readable信息"""
        monkeypatch.setattr(asr_mod, "DEEPSEEK_API_KEY", "k")
        monkeypatch.setattr(asr_mod, "DEEPSEEK_BASE_URL", "https://api.deepseek.com")
        mock_httpx(lambda request: httpx.Response(429, json={"error": {"message": "slow down"}}))
        with pytest.raises(AsrUnavailable) as exc:
            await asr_mod.transcribe(_wav(), "speech.wav")
        assert "DEEPSEEK" not in str(exc.value)

    @pytest.mark.asyncio
    async def test_missing_key_raises(self, monkeypatch):
        """测试缺失键抛出信息"""
        monkeypatch.setattr(asr_mod, "DEEPSEEK_API_KEY", "")
        with pytest.raises(AsrUnavailable):
            await asr_mod.transcribe(_wav(), "speech.wav")

    @pytest.mark.asyncio
    async def test_malformed_body_raises_unavailable(self, mock_httpx, monkeypatch):
        """测试malformedbody抛出unavailable信息"""
        monkeypatch.setattr(asr_mod, "DEEPSEEK_API_KEY", "k")
        monkeypatch.setattr(asr_mod, "DEEPSEEK_BASE_URL", "https://api.deepseek.com")
        mock_httpx(lambda request: httpx.Response(200, text="not json"))
        with pytest.raises(AsrUnavailable):
            await asr_mod.transcribe(_wav(), "speech.wav")


class TestEndpoints:
    def test_capabilities_reports_engines(self, client, monkeypatch):
        """测试capabilities报告engines信息"""
        import app.routers.speech as speech_router

        monkeypatch.setattr(
            speech_router,
            "resolve_speech_engines",
            lambda: {"tts": "deepseek", "asr": "deepseek"},
        )
        response = client.get("/api/v1/speech/capabilities")
        assert response.status_code == 200
        assert response.json() == {"tts": "deepseek", "asr": "deepseek"}

    def test_asr_endpoint_returns_text(self, client, monkeypatch):
        """测试asr端点返回文本信息

        Args:
            client: 客户端参数
            monkeypatch: 参数值

        Returns:
            处理结果
        """
        import app.routers.speech as speech_router

        async def fake_transcribe(data, filename):
            """faketranscribe信息"""
            return {"text": "你好", "duration_ms": 1000}

        monkeypatch.setattr(speech_router, "transcribe", fake_transcribe)
        response = client.post(
            "/api/v1/speech/asr",
            files={"file": ("speech.wav", _wav(), "audio/wav")},
        )
        assert response.status_code == 200
        assert response.json()["text"] == "你好"

    def test_asr_rejects_bad_format(self, client):
        """测试asr拒绝bad格式信息"""
        response = client.post(
            "/api/v1/speech/asr",
            files={"file": ("speech.mp3", b"ID3" + b"\x00" * 100, "audio/mpeg")},
        )
        assert response.status_code == 422

    def test_asr_rejects_malformed_wav(self, client):
        """畸形 WAV 走校验失败通道，返回 422 而不是 500"""
        response = client.post(
            "/api/v1/speech/asr",
            files={"file": ("bad.wav", _truncated_fmt_wav(), "audio/wav")},
        )
        assert response.status_code == 422

    def test_asr_upstream_failure_returns_503(self, client, mock_httpx, monkeypatch):
        """测试asrupstream失败返回503信息"""
        monkeypatch.setattr(asr_mod, "DEEPSEEK_API_KEY", "k")
        monkeypatch.setattr(asr_mod, "DEEPSEEK_BASE_URL", "https://api.deepseek.com")
        mock_httpx(lambda request: httpx.Response(429, json={"error": {"message": "slow down"}}))
        response = client.post(
            "/api/v1/speech/asr",
            files={"file": ("s.wav", _wav(), "audio/wav")},
        )
        assert response.status_code == 503
        assert "DEEPSEEK" not in response.json()["detail"]

    def test_asr_rate_limited(self, client, monkeypatch):
        """测试asrratelimited信息

        Args:
            client: 客户端参数
            monkeypatch: 参数值

        Returns:
            处理结果
        """
        import app.routers.speech as speech_router

        async def fake_transcribe(data, filename):
            """faketranscribe信息"""
            return {"text": "你好", "duration_ms": 1000}

        monkeypatch.setattr(speech_router, "transcribe", fake_transcribe)
        monkeypatch.setattr(speech_router, "SPEECH_LIMIT", 2)
        for _ in range(2):
            response = client.post("/api/v1/speech/asr", files={"file": ("s.wav", _wav(), "audio/wav")})
            assert response.status_code == 200
        assert (
            client.post("/api/v1/speech/asr", files={"file": ("s.wav", _wav(), "audio/wav")}).status_code
            == 429
        )
