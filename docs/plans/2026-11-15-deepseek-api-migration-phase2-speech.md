# DeepSeek API 迁移 Phase 2 实现计划：语音双引擎（流式 TTS + ASR + 浏览器回退）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 接入 DeepSeek TTS（WebSocket 流式桥接）与 ASR（整段转写），配置驱动双引擎，浏览器 Web Speech 保留为回退。

**Architecture:** 后端新增 `app/services/speech/` 包与 `app/routers/speech.py`：capabilities 端点暴露引擎选择，ASR 走 multipart 代理，TTS 走 WS 桥接（首条消息 JWT 鉴权，上游 Key 不出后端）。前端新增 `audioRecord.js`（16kHz WAV 采集）、`ttsPlayer.js`（24kHz PCM 无缝播放）、`api/speech.js`，`useSpeech.js` 按 capabilities 分流，组件 API 形状不变。

**Tech Stack:** FastAPI WebSocket、websockets>=14（新增依赖，已批准）、httpx、Vue 3、Web Audio API、pytest（离线 mock）。

**Spec:** `docs/specs/2026-11-15-deepseek-api-migration-design.md`（§4，附录 A 遗留事项顺带承接）

## Global Constraints

- Python 一律 `backend/.venv/Scripts/python.exe`；测试在 backend 下跑，聚焦用 `-n 0`。
- 语音不受 `ONLINE_DATA_MODE` 闸门控制；`SPEECH_PROVIDER=auto` 有 Key 即 deepseek，无 Key 回退 browser；显式 deepseek 无 Key → none + 启动告警。
- 游客可用语音：登录按账号、游客按 IP 限流（复用可信代理解析）；新桶 `SPEECH_LIMIT` 默认 (600, 30)。
- TTS 单会话 ≤10000 计费字符（汉字 2、其余 1）且文本 ≤64KiB；每用户（游客按 IP）并发 1 路桥接。
- ASR ≤8MiB、WAV ≤120 秒；只接受 16 位 PCM WAV 与 Ogg Opus；上游错误转可读中文，不泄露配置项名。
- 上游 Key 绝不下发前端；WS 鉴权走首条消息 `{type:"start", token}`，坏 token 关闭连接，无 token 按游客。
- 注释中文、单反引号、无 Markdown 装饰；前端处理器单语句；CSS 只用已有令牌。
- 测试强制离线：httpx 用 `mock_httpx`，上游 WS 用 fake，不发起真实请求。
- 提交信息风格 `feat-261115-…`；每个任务结束跑聚焦测试，Task 6 跑全量守卫。
- 承接规格附录 A：Task 5 顺带修复 ChatBubble 图标过滤/flex 写法（A.1）；若触碰 test_chat_streaming.py 顺带删除恒真断言（A.2）。

---

### Task 1: 配置、依赖与引擎解析

**Files:**

- Modify: `backend/requirements.txt`（新增 websockets）
- Modify: `backend/app/config.py`（DEEPSEEK 段之后新增语音段）
- Modify: `backend/.env.example`（同步键、顺序、注释）
- Create: `backend/app/services/speech/__init__.py`
- Create: `backend/app/services/speech/engines.py`
- Modify: `backend/app/services/deepseek/endpoints.py`（新增路径常量与 WS 地址）
- Test: `backend/tests/test_speech_engines.py`（新建）

**Interfaces:**

- Consumes: `config._env_str/_env_num`、`endpoints.api_base`。
- Produces: `SPEECH_PROVIDER`/`DEEPSEEK_TTS_VOICE`/`SPEECH_LIMIT` 配置；`resolve_speech_engines() -> dict[str, str]`（键 tts/asr，值 deepseek/browser/none）；`endpoints.ASR_PATH`/`TTS_PATH`/`tts_ws_url(base, voice_id)`。Task 2–5 依赖。

- [ ] **Step 1: 安装依赖并写失败测试**

Run: `cd backend && .venv/Scripts/python.exe -m pip install "websockets>=14"`
`requirements.txt` 在 httpx 行附近追加：

```
websockets>=14                   # TTS WS 桥接客户端；uvicorn 服务端 WS 支持也用它
```

新建 `backend/tests/test_speech_engines.py`：

```python
"""语音引擎解析：配置与凭据决定 TTS/ASR 走 DeepSeek 还是浏览器。"""

import app.services.speech.engines as engines_mod
from app.services.speech.engines import resolve_speech_engines


class TestResolve:
    def test_auto_with_key_uses_deepseek(self, monkeypatch):
        monkeypatch.setattr(engines_mod, "SPEECH_PROVIDER", "auto")
        monkeypatch.setattr(engines_mod, "DEEPSEEK_API_KEY", "k")
        assert resolve_speech_engines() == {"tts": "deepseek", "asr": "deepseek"}

    def test_auto_without_key_falls_back_to_browser(self, monkeypatch):
        monkeypatch.setattr(engines_mod, "SPEECH_PROVIDER", "auto")
        monkeypatch.setattr(engines_mod, "DEEPSEEK_API_KEY", "")
        assert resolve_speech_engines() == {"tts": "browser", "asr": "browser"}

    def test_browser_forces_browser_even_with_key(self, monkeypatch):
        monkeypatch.setattr(engines_mod, "SPEECH_PROVIDER", "browser")
        monkeypatch.setattr(engines_mod, "DEEPSEEK_API_KEY", "k")
        assert resolve_speech_engines() == {"tts": "browser", "asr": "browser"}

    def test_deepseek_without_key_is_none(self, monkeypatch):
        monkeypatch.setattr(engines_mod, "SPEECH_PROVIDER", "deepseek")
        monkeypatch.setattr(engines_mod, "DEEPSEEK_API_KEY", "")
        assert resolve_speech_engines() == {"tts": "none", "asr": "none"}
```

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_speech_engines.py -n 0`
Expected: FAIL（模块不存在）。

- [ ] **Step 3: 实现配置与解析**

`config.py` 在 DEEPSEEK 段后追加（`DEEPSEEK_API_KEY` 已在前面定义）：

```python
# 语音双引擎：auto 有 Key 走 DeepSeek，否则浏览器 Web Speech；语音是对话模型能力，不受 ONLINE_DATA_MODE 闸门控制。
SPEECH_PROVIDER = _env_str("SPEECH_PROVIDER", "auto", allowed=("auto", "deepseek", "browser"))
DEEPSEEK_TTS_VOICE = _env_str("DEEPSEEK_TTS_VOICE", "stella", allowed=("stella", "tide"))
SPEECH_LIMIT = _env_num("SPEECH_LIMIT", int, "30", minimum=1, maximum=1000)
if SPEECH_PROVIDER == "deepseek" and not DEEPSEEK_API_KEY:
    logger.warning("SPEECH_PROVIDER=deepseek 但缺少 DEEPSEEK_API_KEY，语音功能不可用")
```

`.env.example` 在 DEEPSEEK 段后同步追加（注释与键序一致）：

```bash
# 语音双引擎：auto=有 Key 走 DeepSeek，否则浏览器；deepseek=强制官方（无 Key 不可用）；browser=强制浏览器
SPEECH_PROVIDER=auto
# TTS 音色：stella（海星，女声）/ tide（暗潮，男声）
DEEPSEEK_TTS_VOICE=stella
# 语音请求限流：10 分钟窗口内 ASR+TTS 合计次数（登录按账号、游客按 IP）
SPEECH_LIMIT=30
```

`app/services/speech/__init__.py`：

```python
"""语音双引擎：DeepSeek TTS/ASR 优先，浏览器 Web Speech 回退。"""

from app.services.speech.engines import resolve_speech_engines

__all__ = ["resolve_speech_engines"]
```

`app/services/speech/engines.py`：

```python
"""语音引擎解析：配置与凭据决定 TTS/ASR 引擎。"""

from __future__ import annotations

from app.config import DEEPSEEK_API_KEY, SPEECH_PROVIDER


def resolve_speech_engines() -> dict[str, str]:
    """返回 TTS/ASR 引擎；none 表示功能不可用，前端隐藏入口。"""
    if SPEECH_PROVIDER == "browser":
        return {"tts": "browser", "asr": "browser"}
    if not DEEPSEEK_API_KEY:
        if SPEECH_PROVIDER == "deepseek":
            return {"tts": "none", "asr": "none"}
        return {"tts": "browser", "asr": "browser"}
    return {"tts": "deepseek", "asr": "deepseek"}
```

`endpoints.py` 追加：

```python
ASR_PATH = "/v1/tools/asr"
TTS_PATH = "/v1/tools/tts"


def tts_ws_url(base: str, voice_id: str) -> str:
    """拼接 TTS WebSocket 地址：https 基址转 wss，固定 pcm 与服务端剥 Markdown。

    Args:
        base: 配置里的基址。
        voice_id: 音色 stella/tide。
    """
    root = api_base(base)
    if root.endswith("/v1"):
        root = root[: -len("/v1")]
    root = root.replace("https://", "wss://").replace("http://", "ws://")
    return f"{root}{TTS_PATH}?voice_id={voice_id}&format=pcm&filter_markdown=true"
```

- [ ] **Step 4: 运行确认通过**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_speech_engines.py tests/test_deepseek_api_alignment.py -n 0`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add backend/requirements.txt backend/app/config.py backend/.env.example backend/app/services/speech/ backend/app/services/deepseek/endpoints.py backend/tests/test_speech_engines.py
git commit -m "feat-261115-语音双引擎配置与引擎解析"
```

---

### Task 2: ASR 服务与 HTTP 端点

**Files:**

- Create: `backend/app/services/speech/asr.py`
- Create: `backend/app/routers/speech.py`（capabilities + asr）
- Modify: `backend/app/main.py`（注册路由）
- Test: `backend/tests/test_speech_asr.py`（新建）

**Interfaces:**

- Consumes: Task 1 的 `resolve_speech_engines`、`ASR_PATH`；`rate_limit.check`；`mock_httpx` fixture（conftest 已有）。
- Produces: `asr.validate_audio(data) -> str`（"wav"/"opus"，非法抛 `AsrError`）、`asr.transcribe(data, filename) -> dict`（`{text, duration_ms}`）；`GET /api/v1/speech/capabilities`、`POST /api/v1/speech/asr`。Task 4/5 依赖端点形状。

- [ ] **Step 1: 写失败测试**

新建 `backend/tests/test_speech_asr.py`：

```python
"""ASR 音频校验与代理端点：形状限界、上游转发、限流与能力端点。"""

import io
import json
import struct

import httpx
import pytest

import app.services.speech.asr as asr_mod
from app.services.speech.asr import AsrError, validate_audio


def _wav(seconds: float = 1.0, rate: int = 16000) -> bytes:
    """构造 16 位 PCM 单声道 WAV。"""
    n = int(seconds * rate)
    data = b"\x00\x00" * n
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + len(data), b"WAVE", b"fmt ", 16,
        1, 1, rate, rate * 2, 2, 16, b"data", len(data),
    )
    return header + data


class TestValidate:
    def test_accepts_wav(self):
        assert validate_audio(_wav()) == "wav"

    def test_accepts_ogg(self):
        assert validate_audio(b"OggS" + b"\x00" * 100) == "opus"

    def test_rejects_empty(self):
        with pytest.raises(AsrError):
            validate_audio(b"")

    def test_rejects_oversize(self):
        with pytest.raises(AsrError):
            validate_audio(b"\x00" * (8 * 1024 * 1024 + 1))

    def test_rejects_long_wav(self):
        with pytest.raises(AsrError):
            validate_audio(_wav(seconds=121))

    def test_rejects_unknown_format(self):
        with pytest.raises(AsrError):
            validate_audio(b"ID3" + b"\x00" * 100)


class TestTranscribe:
    @pytest.mark.asyncio
    async def test_forwards_multipart_and_maps_response(self, mock_httpx, monkeypatch):
        monkeypatch.setattr(asr_mod, "DEEPSEEK_API_KEY", "k")
        monkeypatch.setattr(asr_mod, "DEEPSEEK_BASE_URL", "https://api.deepseek.com")
        seen = {}

        def handler(request):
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
        monkeypatch.setattr(asr_mod, "DEEPSEEK_API_KEY", "k")
        monkeypatch.setattr(asr_mod, "DEEPSEEK_BASE_URL", "https://api.deepseek.com")
        mock_httpx(lambda request: httpx.Response(429, json={"error": {"message": "slow down"}}))
        with pytest.raises(AsrError) as exc:
            await asr_mod.transcribe(_wav(), "speech.wav")
        assert "DEEPSEEK" not in str(exc.value)

    @pytest.mark.asyncio
    async def test_missing_key_raises(self, monkeypatch):
        monkeypatch.setattr(asr_mod, "DEEPSEEK_API_KEY", "")
        with pytest.raises(AsrError):
            await asr_mod.transcribe(_wav(), "speech.wav")


class TestEndpoints:
    def test_capabilities_reports_engines(self, client, monkeypatch):
        import app.routers.speech as speech_router

        monkeypatch.setattr(speech_router, "resolve_speech_engines", lambda: {"tts": "deepseek", "asr": "deepseek"})
        response = client.get("/api/v1/speech/capabilities")
        assert response.status_code == 200
        assert response.json() == {"tts": "deepseek", "asr": "deepseek"}

    def test_asr_endpoint_returns_text(self, client, monkeypatch):
        import app.routers.speech as speech_router

        async def fake_transcribe(data, filename):
            return {"text": "你好", "duration_ms": 1000}

        monkeypatch.setattr(speech_router, "transcribe", fake_transcribe)
        response = client.post(
            "/api/v1/speech/asr",
            files={"file": ("speech.wav", _wav(), "audio/wav")},
        )
        assert response.status_code == 200
        assert response.json()["text"] == "你好"

    def test_asr_rejects_bad_format(self, client):
        response = client.post(
            "/api/v1/speech/asr",
            files={"file": ("speech.mp3", b"ID3" + b"\x00" * 100, "audio/mpeg")},
        )
        assert response.status_code == 422

    def test_asr_rate_limited(self, client, monkeypatch):
        import app.routers.speech as speech_router

        async def fake_transcribe(data, filename):
            return {"text": "你好", "duration_ms": 1000}

        monkeypatch.setattr(speech_router, "transcribe", fake_transcribe)
        monkeypatch.setattr(speech_router, "SPEECH_LIMIT", 2)
        for _ in range(2):
            assert client.post("/api/v1/speech/asr", files={"file": ("s.wav", _wav(), "audio/wav")}).status_code == 200
        assert client.post("/api/v1/speech/asr", files={"file": ("s.wav", _wav(), "audio/wav")}).status_code == 429
```

注意：`client` fixture 跑真实 lifespan；限流状态由 autouse fixture 重置（conftest 已有）。`SPEECH_LIMIT` 在路由模块以 `from app.config import SPEECH_LIMIT` 导入后供 monkeypatch。

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_speech_asr.py -n 0`
Expected: FAIL（模块不存在）。

- [ ] **Step 3: 实现 ASR 服务**

`app/services/speech/asr.py`：

```python
"""DeepSeek ASR 代理：校验音频形状，整段转发转写。"""

from __future__ import annotations

import logging
import struct

import httpx

from app.config import DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL
from app.services.deepseek.endpoints import ASR_PATH, api_base


logger = logging.getLogger(__name__)

MAX_ASR_BYTES = 8 * 1024 * 1024
MAX_ASR_SECONDS = 120
ASR_TIMEOUT_SECONDS = 60.0


class AsrError(RuntimeError):
    """音频不合法或上游转写失败；消息是用户可读中文。"""


def _wav_seconds(data: bytes) -> float | None:
    """解析 WAV 头时长；不是有效 16 位 PCM WAV 时返回 None。"""
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return None
    pos = 12
    byte_rate = 0
    data_size = None
    while pos + 8 <= len(data):
        chunk_id = data[pos : pos + 4]
        size = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
        if chunk_id == b"fmt " and size >= 16:
            audio_format, _channels, _rate, byte_rate, _align, bits = struct.unpack(
                "<HHIIHH", data[pos + 8 : pos + 24]
            )
            if audio_format != 1 or bits != 16:
                return None
        elif chunk_id == b"data":
            data_size = size
            break
        pos += 8 + size + (size % 2)
    if not byte_rate or data_size is None:
        return None
    return data_size / byte_rate


def validate_audio(data: bytes) -> str:
    """校验音频形状并返回类型（wav/opus）。

    Args:
        data: 完整音频字节。

    Raises:
        AsrError: 空音频、超 8MiB、WAV 超 120 秒或格式不支持。
    """
    if not data:
        raise AsrError("音频为空，请重新录音")
    if len(data) > MAX_ASR_BYTES:
        raise AsrError("音频过大，请控制在 8 MiB 以内")
    seconds = _wav_seconds(data)
    if seconds is not None:
        if seconds > MAX_ASR_SECONDS:
            raise AsrError("音频过长，请控制在 120 秒以内")
        return "wav"
    if data[:4] == b"OggS":
        return "opus"
    raise AsrError("不支持的音频格式，请使用 WAV 或 Ogg Opus")


async def transcribe(data: bytes, filename: str) -> dict:
    """调用 DeepSeek ASR 整段转写，返回 `{text, duration_ms}`。

    Args:
        data: 已通过校验的音频字节。
        filename: 上报给上游的文件名。

    Raises:
        AsrError: 未配置、上游失败或响应畸形。
    """
    if not DEEPSEEK_API_KEY:
        raise AsrError("语音识别服务未配置")
    url = f"{api_base(DEEPSEEK_BASE_URL)}{ASR_PATH}"
    try:
        async with httpx.AsyncClient(timeout=ASR_TIMEOUT_SECONDS) as client:
            response = await client.post(
                url,
                headers={"Authorization": f"Bearer {DEEPSEEK_API_KEY}"},
                files={"file": (filename, data, "application/octet-stream")},
            )
    except httpx.HTTPError as e:
        logger.warning("ASR upstream request failed: %s", e)
        raise AsrError("语音识别暂时不可用，请稍后重试") from e
    if response.status_code != 200:
        logger.warning("ASR upstream returned HTTP %d", response.status_code)
        raise AsrError("语音识别暂时不可用，请稍后重试")
    try:
        body = response.json()
    except ValueError as e:
        raise AsrError("语音识别返回了无法解析的内容") from e
    text = body.get("text") if isinstance(body, dict) else None
    if not isinstance(text, str):
        raise AsrError("语音识别返回了无法解析的内容")
    duration = body.get("duration_ms")
    return {"text": text.strip(), "duration_ms": duration if isinstance(duration, int) else 0}
```

- [ ] **Step 4: 实现路由**

限流窗口固定 600 秒（与其余桶一致），上限取 `config.SPEECH_LIMIT`；不在 `rate_limit.py` 新增常量，避免第二份事实源。

`app/routers/speech.py`：

```python
"""语音端点：能力探测、ASR 整段转写、TTS WebSocket 桥接。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status

from app.config import SPEECH_LIMIT
from app.database.models import User
from app.services.speech import resolve_speech_engines
from app.services.speech.asr import AsrError, transcribe, validate_audio
from app.utils import rate_limit
from app.utils.auth import get_optional_user


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/speech", tags=["speech"])


@router.get("/capabilities")
async def capabilities() -> dict:
    """返回 TTS/ASR 引擎（deepseek/browser/none），前端据此显示或隐藏入口。"""
    return resolve_speech_engines()


@router.post("/asr")
async def asr(
    request: Request,
    file: UploadFile = File(...),
    user: User | None = Depends(get_optional_user),
) -> dict:
    """整段语音转写：校验形状后代理 DeepSeek ASR；登录按账号、游客按 IP 限流。"""
    rate_limit.check(request, user, limit=(600, SPEECH_LIMIT), scope="speech")
    data = await file.read()
    try:
        validate_audio(data)
        return await transcribe(data, file.filename or "speech.wav")
    except AsrError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e
```

`main.py`：导入 `speech` 路由模块并在 `sync_admin` 之后 `app.include_router(speech.router)`。

- [ ] **Step 5: 运行确认通过**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_speech_asr.py tests/test_speech_engines.py -n 0`
Expected: PASS。

- [ ] **Step 6: 提交**

```bash
git add backend/app/services/speech/asr.py backend/app/routers/speech.py backend/app/main.py backend/tests/test_speech_asr.py
git commit -m "feat-261115-ASR 整段转写端点与语音限流"
```

---

### Task 3: TTS WebSocket 桥接

**Files:**

- Create: `backend/app/services/speech/tts.py`
- Modify: `backend/app/routers/speech.py`（WS 端点）
- Test: `backend/tests/test_speech_tts.py`（新建）

**Interfaces:**

- Consumes: Task 1 `tts_ws_url`、`DEEPSEEK_TTS_VOICE`；Task 2 路由模块与限流；`auth._load_user_from_token`、`database.session.async_session`。
- Produces: `tts.billing_chars(text) -> int`；`WS /api/v1/speech/tts`（首条 `{type:"start", token?, voice_id?}`，之后转发 `{event:"text"|"finish_text"}`，回传二进制音频与 `{event:"finish",code,message}`，错误 `{event:"error",message}`）。Task 5 前端依赖此协议。

- [ ] **Step 1: 写失败测试**

新建 `backend/tests/test_speech_tts.py`：

```python
"""TTS 桥接：计费字符、鉴权、限界与上游转发。"""

import json

import pytest

from app.services.speech.tts import billing_chars


class TestBillingChars:
    def test_chinese_counts_two(self):
        assert billing_chars("你好") == 4

    def test_ascii_counts_one(self):
        assert billing_chars("hi 5") == 4

    def test_mixed(self):
        assert billing_chars("a你") == 3


class _FakeUpstream:
    """假上游 WS：记录发送，按脚本回传音频与 finish。"""

    def __init__(self, script):
        self.sent = []
        self._script = list(script)
        self.closed = False

    async def send(self, message):
        self.sent.append(message)

    async def recv(self):
        if not self._script:
            raise ConnectionError("upstream closed")
        item = self._script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    async def close(self):
        self.closed = True

    def __aiter__(self):
        return self

    async def __anext__(self):
        try:
            return await self.recv()
        except ConnectionError:
            raise StopAsyncIteration


class _FakeConnect:
    def __init__(self, upstream):
        self.upstream = upstream
        self.url = None
        self.headers = None

    def __call__(self, url, **kwargs):
        self.url = url
        self.headers = kwargs.get("additional_headers")
        return self

    async def __aenter__(self):
        return self.upstream

    async def __aexit__(self, *exc):
        await self.upstream.close()
        return False


@pytest.fixture
def fake_upstream(monkeypatch):
    import app.services.speech.tts as tts_mod

    upstream = _FakeUpstream([b"\x00\x01", json.dumps({"event": "finish", "code": "success", "message": ""})])
    connect = _FakeConnect(upstream)
    monkeypatch.setattr(tts_mod, "websockets_connect", connect)
    monkeypatch.setattr(tts_mod, "DEEPSEEK_API_KEY", "k")
    monkeypatch.setattr(tts_mod, "DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    return upstream


class TestBridge:
    def test_streams_audio_and_finish(self, client, fake_upstream):
        with client.websocket_connect("/api/v1/speech/tts") as ws:
            ws.send_json({"type": "start"})
            ws.send_json({"event": "text", "text": "你好"})
            ws.send_json({"event": "finish_text"})
            assert ws.receive_bytes() == b"\x00\x01"
            finish = ws.receive_json()
            assert finish["event"] == "finish"
            assert finish["code"] == "success"
        assert fake_upstream.sent[0] == json.dumps({"event": "text", "text": "你好"})
        assert fake_upstream.closed

    def test_billing_limit_closes(self, client, fake_upstream):
        with client.websocket_connect("/api/v1/speech/tts") as ws:
            ws.send_json({"type": "start"})
            ws.send_json({"event": "text", "text": "你" * 5001})
            error = ws.receive_json()
            assert error["event"] == "error"

    def test_bad_token_closes(self, client, fake_upstream):
        with client.websocket_connect("/api/v1/speech/tts") as ws:
            ws.send_json({"type": "start", "token": "invalid-token"})
            message = ws.receive()
            assert message["type"] == "websocket.close"

    def test_upstream_url_and_auth(self, client, fake_upstream):
        import app.services.speech.tts as tts_mod

        with client.websocket_connect("/api/v1/speech/tts") as ws:
            ws.send_json({"type": "start"})
            ws.send_json({"event": "finish_text"})
            ws.receive_json()
        assert tts_mod.websockets_connect.url.startswith("wss://api.deepseek.com/v1/tools/tts")
        assert tts_mod.websockets_connect.headers["Authorization"] == "Bearer k"
```

注意：`websockets_connect` 是 tts 模块对 `websockets.connect` 的别名导入（`from websockets import connect as websockets_connect`），供 monkeypatch。坏 token 用例依赖真实 JWT 校验（`_load_user_from_token` 抛错）。

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_speech_tts.py -n 0`
Expected: FAIL（模块不存在）。

- [ ] **Step 3: 实现计费与桥接**

`app/services/speech/tts.py`：

```python
"""DeepSeek TTS 流式桥接：计费字符限界与上游 WebSocket 转发。"""

from __future__ import annotations

import asyncio
import json
import logging
from types import SimpleNamespace

from fastapi import WebSocket, WebSocketDisconnect
from websockets import connect as websockets_connect

from app.config import DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL, DEEPSEEK_TTS_VOICE, SPEECH_LIMIT
from app.services.deepseek.endpoints import tts_ws_url
from app.utils import rate_limit


logger = logging.getLogger(__name__)

MAX_TTS_BILLING_CHARS = 10000
MAX_TTS_TEXT_BYTES = 64 * 1024
_START_TIMEOUT_SECONDS = 10.0

# 每主体并发 1 路桥接；进程内字典，单进程前提与限流一致。
_active: set[str] = set()
_active_lock = asyncio.Lock()


def billing_chars(text: str) -> int:
    """按官方口径数计费字符：汉字算 2，其余算 1。"""
    return sum(2 if "\u4e00" <= ch <= "\u9fff" else 1 for ch in text)


async def _authenticate(websocket: WebSocket, start: dict):
    """校验首条消息的 JWT；无 token 按游客，坏 token 抛 ValueError。"""
    token = start.get("token")
    if not token:
        return None
    from app.database.session import async_session
    from app.utils.auth import _load_user_from_token

    async with async_session() as session:
        return await _load_user_from_token(token, session)


def _subject(websocket: WebSocket, user) -> str:
    """限流与并发键：登录按账号，游客按可信代理解析后的 IP。"""
    if user is not None:
        return f"user:{user.id}"
    shim = SimpleNamespace(client=websocket.client, headers=websocket.headers)
    return f"ip:{rate_limit.client_ip(shim)}"


async def bridge_tts(websocket: WebSocket) -> None:
    """TTS WS 桥接：鉴权、限界、双向转发，断开时关闭上游。"""
    await websocket.accept()
    upstream = None
    subject = None
    try:
        try:
            start = await asyncio.wait_for(websocket.receive_json(), timeout=_START_TIMEOUT_SECONDS)
        except (asyncio.TimeoutError, WebSocketDisconnect, ValueError):
            await websocket.close(code=1008)
            return
        if not isinstance(start, dict) or start.get("type") != "start":
            await websocket.close(code=1008)
            return
        try:
            user = await _authenticate(websocket, start)
        except Exception:
            await websocket.close(code=1008)
            return
        if not DEEPSEEK_API_KEY:
            await websocket.send_json({"event": "error", "message": "语音合成服务未配置"})
            await websocket.close(code=1011)
            return

        subject = _subject(websocket, user)
        try:
            rate_limit.check(None, user, limit=(600, SPEECH_LIMIT), scope="speech", identity=subject)
        except Exception:
            await websocket.send_json({"event": "error", "message": "语音请求过于频繁，请稍后再试"})
            await websocket.close(code=1008)
            return
        async with _active_lock:
            if subject in _active:
                await websocket.send_json({"event": "error", "message": "已有朗读正在进行"})
                await websocket.close(code=1008)
                return
            _active.add(subject)

        voice = start.get("voice_id") or DEEPSEEK_TTS_VOICE
        if voice not in ("stella", "tide"):
            voice = DEEPSEEK_TTS_VOICE
        url = tts_ws_url(DEEPSEEK_BASE_URL, voice)
        upstream = await websockets_connect(
            url, additional_headers={"Authorization": f"Bearer {DEEPSEEK_API_KEY}"}
        ).__aenter__()

        chars = 0
        text_bytes = 0
        client_done = False
        while not client_done:
            raw = await websocket.receive_text()
            try:
                message = json.loads(raw)
            except ValueError:
                continue
            event = message.get("event")
            if event == "text":
                text = message.get("text") or ""
                chars += billing_chars(text)
                text_bytes += len(text.encode("utf-8"))
                if chars > MAX_TTS_BILLING_CHARS or text_bytes > MAX_TTS_TEXT_BYTES:
                    await websocket.send_json({"event": "error", "message": "朗读文本过长"})
                    break
                await upstream.send(raw)
            elif event == "finish_text":
                await upstream.send(raw)
                client_done = True

        if client_done:
            async for item in upstream:
                if isinstance(item, bytes):
                    await websocket.send_bytes(item)
                else:
                    await websocket.send_text(item)
                    break
    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.warning("TTS bridge failed: %s", e)
        try:
            await websocket.send_json({"event": "error", "message": "语音合成暂时不可用，请稍后重试"})
        except Exception:
            pass
    finally:
        if subject is not None:
            async with _active_lock:
                _active.discard(subject)
        if upstream is not None:
            try:
                await upstream.close()
            except Exception:
                pass
        try:
            await websocket.close()
        except Exception:
            pass
```

注意：`websockets_connect(...)` 返回异步上下文管理器；上面用 `__aenter__` 手动进入并在 finally 关闭，测试的 `_FakeConnect` 同形。`rate_limit.check(None, user, identity=subject)` 传 identity 时不访问 request。

路由追加：

```python
from fastapi import WebSocket
from app.services.speech.tts import bridge_tts


@router.websocket("/tts")
async def tts(websocket: WebSocket) -> None:
    """TTS 流式合成桥接；协议见 `app/services/speech/tts.py`。"""
    await bridge_tts(websocket)
```

- [ ] **Step 4: 运行确认通过**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_speech_tts.py -n 0`
Expected: PASS。若 TestClient WS 与 asyncio.Lock 跨事件循环报错，把 `_active_lock` 改为在 bridge 内惰性获取（`asyncio.Lock()` 首次使用绑定循环，import 时构造在本项目是安全的——先按现状跑，失败再查）。

- [ ] **Step 5: 提交**

```bash
git add backend/app/services/speech/tts.py backend/app/routers/speech.py backend/tests/test_speech_tts.py
git commit -m "feat-261115-TTS WebSocket 流式桥接"
```

---

### Task 4: 前端音频工具与 API 模块

**Files:**

- Create: `frontend/src/utils/audioRecord.js`
- Create: `frontend/src/utils/ttsPlayer.js`
- Create: `frontend/src/api/speech.js`
- Create: `frontend/scripts/verify_audio.mjs`
- Modify: `frontend/package.json`（verify 链追加）

**Interfaces:**

- Consumes: Task 2/3 端点协议；`config.apiBaseUrl`、`utils/session.getToken`。
- Produces: `encodeWav(samples, sampleRate) -> Blob`、`createRecorder({maxSeconds}) -> {start, stop, cancel, recording}`、`createTtsPlayer() -> {speak, stop, active}`、`fetchSpeechCapabilities()`、`transcribeAudio(blob)`、`ttsWebSocketUrl()`。Task 5 依赖。

- [ ] **Step 1: 写守卫脚本（先失败）**

新建 `frontend/scripts/verify_audio.mjs`（纯函数守卫，node 直接跑）：

```js
#!/usr/bin/env node
/** WAV 编码与计费字符纯函数守卫：头字段、采样换算、汉字计数。 */
import { encodeWav, billingChars } from '../src/utils/audioRecord.js'

let failures = 0
function check(name, ok) {
  if (!ok) {
    failures += 1
    console.error(`[XX] ${name}`)
  } else {
    console.log(`[OK] ${name}`)
  }
}

const samples = new Float32Array([0, 0.5, -0.5, 1, -1])
const blob = encodeWav(samples, 16000)
const view = new DataView(await blob.arrayBuffer())
const tag = (offset) =>
  String.fromCharCode(
    view.getUint8(offset),
    view.getUint8(offset + 1),
    view.getUint8(offset + 2),
    view.getUint8(offset + 3),
  )
check('RIFF/WAVE 头', tag(0) === 'RIFF' && tag(8) === 'WAVE')
check(
  'fmt  PCM 单声道 16 位',
  view.getUint16(20, true) === 1 && view.getUint16(22, true) === 1 && view.getUint16(34, true) === 16,
)
check('采样率与字节率', view.getUint32(24, true) === 16000 && view.getUint32(28, true) === 32000)
check('data 长度', view.getUint32(40, true) === samples.length * 2)
check('峰值截断', view.getInt16(44 + 6, true) === 32767 && view.getInt16(44 + 8, true) === -32768)
check('计费字符：汉字 2 其余 1', billingChars('a你') === 3 && billingChars('hi 5') === 4)

if (failures > 0) process.exit(1)
console.log('audio guards passed')
```

`audioRecord.js` 同时导出 `billingChars`（与后端同口径，前端预检用）。`package.json` 的 `verify` 脚本末尾追加 `&& node scripts/verify_audio.mjs`（先读现有 verify 链再追加）。

Run: `cd frontend && node scripts/verify_audio.mjs`
Expected: FAIL（模块不存在）。

- [ ] **Step 2: 实现 audioRecord.js**

```js
/** 麦克风采集：AudioContext 重采样 16kHz 单声道，编码 16 位 PCM WAV。 */

/** 按官方口径数计费字符：汉字算 2，其余算 1。 */
export function billingChars(text) {
  let total = 0
  for (const ch of String(text)) {
    total += ch >= '\u4e00' && ch <= '\u9fff' ? 2 : 1
  }
  return total
}

/** 把 Float32 采样编码为 16 位 PCM WAV Blob。 */
export function encodeWav(samples, sampleRate) {
  const buffer = new ArrayBuffer(44 + samples.length * 2)
  const view = new DataView(buffer)
  const writeString = (offset, text) => {
    for (let i = 0; i < text.length; i += 1) view.setUint8(offset + i, text.charCodeAt(i))
  }
  writeString(0, 'RIFF')
  view.setUint32(4, 36 + samples.length * 2, true)
  writeString(8, 'WAVE')
  writeString(12, 'fmt ')
  view.setUint32(16, 16, true)
  view.setUint16(20, 1, true)
  view.setUint16(22, 1, true)
  view.setUint32(24, sampleRate, true)
  view.setUint32(28, sampleRate * 2, true)
  view.setUint16(32, 2, true)
  view.setUint16(34, 16, true)
  writeString(36, 'data')
  view.setUint32(40, samples.length * 2, true)
  let offset = 44
  for (let i = 0; i < samples.length; i += 1) {
    const s = Math.max(-1, Math.min(1, samples[i]))
    view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true)
    offset += 2
  }
  return new Blob([buffer], { type: 'audio/wav' })
}

/** 创建录音控制器；stop() 返回 WAV Blob，cancel() 丢弃。 */
export function createRecorder({ maxSeconds = 120 } = {}) {
  let ctx = null
  let stream = null
  let processor = null
  let source = null
  let chunks = []
  let recording = false
  let timer = null

  async function start() {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    ctx = new AudioContext({ sampleRate: 16000 })
    source = ctx.createMediaStreamSource(stream)
    processor = ctx.createScriptProcessor(4096, 1, 1)
    chunks = []
    processor.onaudioprocess = (event) => {
      chunks.push(new Float32Array(event.inputBuffer.getChannelData(0)))
    }
    source.connect(processor)
    processor.connect(ctx.destination)
    recording = true
    timer = setTimeout(() => {
      if (recording) stop()
    }, maxSeconds * 1000)
  }

  function teardown() {
    recording = false
    if (timer) clearTimeout(timer)
    timer = null
    if (processor) processor.disconnect()
    if (source) source.disconnect()
    if (stream) stream.getTracks().forEach((track) => track.stop())
    if (ctx) ctx.close()
    processor = null
    source = null
    stream = null
    ctx = null
  }

  async function stop() {
    if (!recording) return null
    const rate = ctx.sampleRate
    const total = chunks.reduce((sum, chunk) => sum + chunk.length, 0)
    const samples = new Float32Array(total)
    let offset = 0
    for (const chunk of chunks) {
      samples.set(chunk, offset)
      offset += chunk.length
    }
    teardown()
    return encodeWav(samples, rate)
  }

  function cancel() {
    teardown()
    chunks = []
  }

  return {
    start,
    stop,
    cancel,
    get recording() {
      return recording
    },
  }
}
```

- [ ] **Step 3: 实现 api/speech.js 与 ttsPlayer.js**

`frontend/src/api/speech.js`：

```js
/** 语音能力探测、ASR 上传与 TTS WebSocket 地址。 */
import client from './client'
import config from '../config'

let capabilitiesPromise = null

/** 取一次语音引擎（tts/asr：deepseek|browser|none），失败回退浏览器。 */
export function fetchSpeechCapabilities() {
  if (!capabilitiesPromise) {
    capabilitiesPromise = client
      .get('/speech/capabilities')
      .then((res) => res.data)
      .catch(() => ({ tts: 'browser', asr: 'browser' }))
  }
  return capabilitiesPromise
}

/** 上传录音整段转写，返回 {text, duration_ms}。 */
export function transcribeAudio(blob, filename = 'speech.wav') {
  const form = new FormData()
  form.append('file', blob, filename)
  return client.post('/speech/asr', form, { timeout: 60000 }).then((res) => res.data)
}

/** 构造同源 TTS WebSocket 地址；JWT 经首条消息发送。 */
export function ttsWebSocketUrl() {
  const base = config.apiBaseUrl.startsWith('http')
    ? config.apiBaseUrl
    : `${window.location.origin}${config.apiBaseUrl}`
  return `${base.replace(/^http/, 'ws')}/speech/tts`
}
```

`frontend/src/utils/ttsPlayer.js`：

````js
/** DeepSeek TTS 流式播放：WS 文本事件 + 24kHz PCM 无缝调度。 */
import { ttsWebSocketUrl } from '../api/speech'
import { getToken } from './session'
import { billingChars } from './audioRecord'

const SAMPLE_RATE = 24000
const MAX_BILLING_CHARS = 10000

/** 朗读前剥掉引用角标与代码块；其余 Markdown 由服务端 filter_markdown 处理。 */
function spokenText(text) {
  return String(text)
    .replace(/```[\s\S]*?```/g, '（代码块已省略）')
    .replace(/\[\s*参考\s*\d+\s*\]/g, '')
    .trim()
}

/** 创建流式 TTS 播放器；speak 返回是否受理，stop 立即静音并断开。 */
export function createTtsPlayer() {
  let ws = null
  let ctx = null
  let nextTime = 0
  let active = false
  let endTimer = null
  let callbacks = {}

  function cleanup() {
    active = false
    if (endTimer) clearTimeout(endTimer)
    endTimer = null
    if (ws) {
      ws.onopen = null
      ws.onmessage = null
      ws.onerror = null
      ws.onclose = null
      try {
        ws.close()
      } catch {
        /* 已关闭 */
      }
    }
    ws = null
    if (ctx) ctx.close()
    ctx = null
    nextTime = 0
  }

  function playFrame(buffer) {
    const pcm = new Int16Array(buffer)
    const floats = new Float32Array(pcm.length)
    for (let i = 0; i < pcm.length; i += 1) floats[i] = pcm[i] / 32768
    const audio = ctx.createBuffer(1, floats.length, SAMPLE_RATE)
    audio.copyToChannel(floats, 0)
    const source = ctx.createBufferSource()
    source.buffer = audio
    source.connect(ctx.destination)
    const startAt = Math.max(nextTime, ctx.currentTime)
    source.start(startAt)
    nextTime = startAt + audio.duration
  }

  function speak(text, { onEnd, onError } = {}) {
    const plain = spokenText(text)
    if (!plain || active) return false
    if (billingChars(plain) > MAX_BILLING_CHARS) {
      onError?.('朗读文本过长')
      return false
    }
    callbacks = { onEnd, onError }
    ctx = new AudioContext()
    nextTime = 0
    active = true
    ws = new WebSocket(ttsWebSocketUrl())
    ws.binaryType = 'arraybuffer'
    ws.onopen = () => {
      ws.send(JSON.stringify({ type: 'start', token: getToken() || undefined }))
      ws.send(JSON.stringify({ event: 'text', text: plain }))
      ws.send(JSON.stringify({ event: 'finish_text' }))
    }
    ws.onmessage = (event) => {
      if (event.data instanceof ArrayBuffer) {
        playFrame(event.data)
        return
      }
      let message = null
      try {
        message = JSON.parse(event.data)
      } catch {
        return
      }
      if (message.event === 'finish') {
        const wait = Math.max(0, (nextTime - ctx.currentTime) * 1000)
        endTimer = setTimeout(() => {
          cleanup()
          callbacks.onEnd?.()
        }, wait + 100)
      } else if (message.event === 'error') {
        cleanup()
        callbacks.onError?.(message.message || '语音合成失败')
      }
    }
    ws.onerror = () => {
      cleanup()
      callbacks.onError?.('语音合成连接失败')
    }
    ws.onclose = () => {
      if (active) {
        cleanup()
        callbacks.onEnd?.()
      }
    }
    return true
  }

  function stop() {
    cleanup()
  }

  return {
    speak,
    stop,
    get active() {
      return active
    },
  }
}
````

- [ ] **Step 4: 运行守卫与构建**

Run: `cd frontend && node scripts/verify_audio.mjs && npm run build`
Expected: 守卫全 OK，构建通过。

- [ ] **Step 5: 提交**

```bash
git add frontend/src/utils/audioRecord.js frontend/src/utils/ttsPlayer.js frontend/src/api/speech.js frontend/scripts/verify_audio.mjs frontend/package.json
git commit -m "feat-261115-前端录音编码与流式 TTS 播放工具"
```

---

### Task 5: useSpeech 双引擎分流与组件适配

**Files:**

- Modify: `frontend/src/composables/useSpeech.js`
- Modify: `frontend/src/components/chat/ChatInput.vue`（转写中状态）
- Modify: `frontend/src/components/chat/ChatBubble.vue`（顺带规格附录 A.1 图标修复）
- Test: 前端守卫 `npm run verify` + 构建；浏览器人工实测清单写进报告

**Interfaces:**

- Consumes: Task 4 全部导出；现有 `useSpeech` 导出形状（`asrSupported`/`ttsSupported`/`listening`/`speaking`/`error`/`startListening`/`stopListening`/`speak`/`stopSpeaking`）。
- Produces: 新增 `transcribing` ref；组件 API 不变。

- [ ] **Step 1: 重写 useSpeech.js 分流**

保留浏览器路径全部现有实现（含类数组遍历、版本号丢弃迟到回调、utterance 引用保持），外层包引擎选择：

```js
import { computed, onBeforeUnmount, ref } from 'vue'
import { fetchSpeechCapabilities, transcribeAudio } from '../api/speech'
import { createRecorder } from '../utils/audioRecord'
import { createTtsPlayer } from '../utils/ttsPlayer'

// 引擎能力只取一次；未返回前按浏览器处理，避免入口闪烁。
const engines = ref({ tts: 'browser', asr: 'browser' })
let enginesLoaded = false
function loadEngines() {
  if (enginesLoaded) return
  enginesLoaded = true
  fetchSpeechCapabilities().then((value) => {
    engines.value = value
  })
}
```

`useSpeech()` 内：`loadEngines()`；`asrSupported` = deepseek 时 `isSecureSpeechContext() && !!navigator.mediaDevices?.getUserMedia`，browser 时原检测，none 时 false；`ttsSupported` 同理（deepseek 不要求安全上下文）。新增 `transcribing = ref(false)`。

deepseek ASR：`startListening(onResult)` 启动 `createRecorder()`，`listening=true`；`stopListening()` 调 `recorder.stop()` → `transcribing=true` → `transcribeAudio(blob)` → `onResult(text, true)` → `transcribing=false`；失败写 `error`。录音器实例与取消逻辑放闭包，卸载时 cancel。

deepseek TTS：`speak(text)` 用模块级单例 `createTtsPlayer()`（多个气泡共享一个播放器，切换朗读先 stop）；`speaking` 由 onEnd/onError 复位；`stopSpeaking()` 调 player.stop()。

browser 路径：原代码不动。导出追加 `transcribing`。

- [ ] **Step 2: ChatInput 适配**

`useSpeech()` 解构追加 `transcribing`；麦克风按钮在 `transcribing` 时禁用并显示“转写中”提示（沿用现有按钮样式与 title 属性，不新增布局）；`toggleVoice` 逻辑不变（deepseek 下 stopListening 触发转写回调）。更新语音注释为双引擎口径。

- [ ] **Step 3: ChatBubble 顺带修复（规格附录 A.1）**

图标过滤：script 增加

```js
/** 站点图标只放行 http(s) 外链，与相邻来源链接同一套过滤。 */
function iconUrl(source) {
  return safeExternalUrl(source?.site_icon)
}
```

（`safeExternalUrl` 从 `../../utils/url` 导入，先核对现有导入。）模板图标改为 `v-if="iconUrl(src)"` `:src="iconUrl(src)"`；`hideSourceIcon` 改为维护失败 URL 集合：

```js
const failedIcons = ref(new Set())
function hideSourceIcon(event) {
  failedIcons.value.add(event.target.src)
}
```

`v-if` 追加 `&& !failedIcons.has(iconUrl(src))`（模板里写单个表达式）。`.source-icon` 的 `flex-shrink: 0` 改 `flex: 0 0 auto`。

- [ ] **Step 4: 守卫与构建**

Run: `cd frontend && npm run verify && npm run build && npm run format:check`
Expected: 全过（format:check 只针对受版本控制文件；pytest 产物已被守卫跳过）。

- [ ] **Step 5: 浏览器人工实测（写进报告的清单）**

启动前后端（`python start.py`），在浏览器验证：

1. capabilities 返回 deepseek（有 Key）时，麦克风录音→停止→转写→回填→发送；
2. 朗读按钮播放/停止，音频无缝；
3. `SPEECH_PROVIDER=browser` 重启后回退 Web Speech；
4. 无 Key 时入口按 browser/none 正确显隐；
5. 来源图标正常显示、坏图隐藏。
   无法在本环境实测的项目如实标注“待人工验证”，不得宣称通过。

- [ ] **Step 6: 提交**

```bash
git add frontend/src/composables/useSpeech.js frontend/src/components/chat/ChatInput.vue frontend/src/components/chat/ChatBubble.vue
git commit -m "feat-261115-语音双引擎分流与组件适配"
```

---

### Task 6: P2 文档同步与全量守卫

**Files:**

- Modify: `AGENTS.md`（新增语音契约小节或并入 §8.6）
- Modify: `DEPLOY.md`（env、计费、排障）
- Modify: `backend/README.md`、`frontend/README.md`（结构与服务说明）

**Interfaces:**

- Consumes: Task 1–5 全部改动。
- Produces: 文档与代码一致，`python start.py --check` 全绿。

- [ ] **Step 1: 同步文档**

AGENTS.md §8.6 多模态段更新：语音双引擎（`SPEECH_PROVIDER`）、TTS WS 桥接协议与限界（10000 计费字符/64KiB/并发 1）、ASR 形状校验（WAV/Opus、8MiB、120 秒）、游客按 IP 限流、上游 Key 不下发前端、浏览器回退保留；记录“MediaRecorder 的 webm/opus 不被 ASR 接受，必须 WAV 采集”绊线。DEPLOY.md 补三个新 env、TTS/ASR 计费（3 元/万字符、0.78 元/小时，限时 5 折）、429/503 排障。backend/README 补 speech 服务包与端点；frontend/README 补 audioRecord/ttsPlayer/api/speech。计数一律 `check_docs.py --fix`，不手写。

- [ ] **Step 2: 格式化与全量守卫**

Run: `cd frontend && npx prettier --config .prettierrc --write ../AGENTS.md ../DEPLOY.md ../backend/README.md ../frontend/README.md`
Run: `python start.py --check`
Expected: 全绿。

- [ ] **Step 3: 提交**

```bash
git add AGENTS.md DEPLOY.md backend/README.md frontend/README.md README.md
git commit -m "docs-261115-同步语音双引擎契约与部署说明"
```
