"""TTS 桥接：计费字符、鉴权、限界与上游转发"""

import asyncio
import json
import logging
import threading

import pytest

from app.services.speech.tts import billing_chars


class TestBillingChars:
    def test_chinese_counts_two(self):
        """测试chinese统计two信息"""
        assert billing_chars("你好") == 4

    def test_ascii_counts_one(self):
        """测试ascii统计one信息"""
        assert billing_chars("hi 5") == 4

    def test_mixed(self):
        """测试mixed信息"""
        assert billing_chars("a你") == 3


class _FakeUpstream:
    """假上游 WS：记录发送，按脚本回传音频与 finish；脚本耗尽即视为关闭"""

    def __init__(self, script):
        """初始化信息"""
        self.sent = []
        self._script = list(script)
        self.closed = False

    async def send(self, message):
        """send信息"""
        self.sent.append(message)

    async def recv(self):
        # 模型化任意上游异常；真实连接关闭抛 `ConnectionClosed`，不是 `ConnectionError`，故生产代码捕获 `Exception` 兜底
        """recv信息"""
        if not self._script:
            raise ConnectionError("upstream closed")
        item = self._script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    async def close(self):
        """close信息"""
        self.closed = True


class _SilentUpstream(_FakeUpstream):
    """假上游：send 之后永不回帧，用于验证转发阶段逐帧空闲超时"""

    async def recv(self):
        """recv信息"""
        await asyncio.Event().wait()


class _FakeConnect:
    def __init__(self, upstream):
        """初始化信息"""
        self.upstream = upstream
        self.url = None
        self.headers = None
        self.kwargs = None

    def __call__(self, url, **kwargs):
        """call信息"""
        self.url = url
        self.headers = kwargs.get("additional_headers")
        self.kwargs = kwargs
        return self

    async def __aenter__(self):
        """aenter信息"""
        return self.upstream

    async def __aexit__(self, *exc):
        """aexit信息"""
        await self.upstream.close()
        return False


@pytest.fixture
def fake_upstream(monkeypatch):
    """fakeupstream信息"""
    import app.services.speech.tts as tts_mod

    upstream = _FakeUpstream([b"\x00\x01", json.dumps({"event": "finish", "code": "success", "message": ""})])
    connect = _FakeConnect(upstream)
    monkeypatch.setattr(tts_mod, "websockets_connect", connect)
    monkeypatch.setattr(tts_mod, "DEEPSEEK_API_KEY", "k")
    monkeypatch.setattr(tts_mod, "DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    return upstream


class TestBridge:
    def test_streams_audio_and_finish(self, client, fake_upstream):
        """测试streamsaudiofinish信息

        Args:
            client: 客户端参数
            fake_upstream: 参数值
        """
        import app.services.speech.tts as tts_mod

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
        # 回合结束后并发占位必须释放，否则该主体再也开不了朗读
        assert tts_mod._active == set()

    def test_billing_limit_closes(self, client, fake_upstream):
        """测试billing上限closes信息

        Args:
            client: 客户端参数
            fake_upstream: 参数值
        """
        import app.services.speech.tts as tts_mod

        with client.websocket_connect("/api/v1/speech/tts") as ws:
            ws.send_json({"type": "start"})
            ws.send_json({"event": "text", "text": "你" * 5001})
            error = ws.receive_json()
            assert error["event"] == "error"
        # 超限路径同样要释放占位并关掉上游，否则该主体一直被判为“已有朗读”
        assert tts_mod._active == set()
        assert fake_upstream.closed
        assert fake_upstream.sent == []

    def test_oversized_frame_skips_billing(self, client, fake_upstream, monkeypatch):
        """测试oversizedframe跳过billing信息

        Args:
            client: 客户端参数
            fake_upstream: 参数值
            monkeypatch: 参数值

        Returns:
            处理结果
        """
        import app.services.speech.tts as tts_mod

        billed = []
        real_billing = tts_mod.billing_chars

        def spy(text):
            """spy信息"""
            billed.append(len(text))
            return real_billing(text)

        monkeypatch.setattr(tts_mod, "billing_chars", spy)
        with client.websocket_connect("/api/v1/speech/tts") as ws:
            ws.send_json({"type": "start"})
            ws.send_json({"event": "text", "text": "a" * (tts_mod.MAX_TTS_BILLING_CHARS + 1)})
            assert ws.receive_json()["event"] == "error"
            # 回归绊线：计费字符恒不少于字符数，超大帧必须在计费与编码之前就被拒
            assert billed == []
        assert fake_upstream.sent == []
        assert fake_upstream.closed

    def test_text_idle_timeout_closes_and_releases(self, client, fake_upstream, monkeypatch):
        """测试文本idletimeoutclosesreleases信息

        Args:
            client: 客户端参数
            fake_upstream: 参数值
            monkeypatch: 参数值
        """
        import app.services.speech.tts as tts_mod

        monkeypatch.setattr(tts_mod, "_TEXT_IDLE_TIMEOUT_SECONDS", 0.2)
        with client.websocket_connect("/api/v1/speech/tts") as ws:
            ws.send_json({"type": "start"})
            # 回归绊线：start 之后不发文本帧时，服务端不能无限挂起已建立的上游连接
            error = ws.receive_json()
            assert error["event"] == "error"
            assert "超时" in error["message"]
        assert tts_mod._active == set()
        assert fake_upstream.closed

    def test_client_disconnect_releases_slot_and_upstream(self, client, fake_upstream):
        """测试客户端disconnectreleasesslotupstream信息"""
        import app.services.speech.tts as tts_mod

        with client.websocket_connect("/api/v1/speech/tts") as ws:
            ws.send_json({"type": "start"})
            ws.send_json({"event": "text", "text": "你好"})
        # 不发 finish_text 直接断开：占位与上游都必须收尾
        assert tts_mod._active == set()
        assert fake_upstream.closed

    def test_bad_token_closes(self, client, fake_upstream):
        """测试bad令牌closes信息"""
        with client.websocket_connect("/api/v1/speech/tts") as ws:
            ws.send_json({"type": "start", "token": "invalid-token"})
            message = ws.receive()
            assert message["type"] == "websocket.close"

    def test_upstream_url_and_auth(self, client, fake_upstream):
        """测试upstream链接认证信息

        Args:
            client: 客户端参数
            fake_upstream: 参数值
        """
        import app.services.speech.tts as tts_mod

        with client.websocket_connect("/api/v1/speech/tts") as ws:
            ws.send_json({"type": "start"})
            ws.send_json({"event": "finish_text"})
            # 音频先于 finish 到达，必须先取二进制帧再取结束帧
            ws.receive_bytes()
            ws.receive_json()
        assert tts_mod.websockets_connect.url.startswith("wss://api.deepseek.com/v1/tools/tts")
        assert tts_mod.websockets_connect.headers["Authorization"] == "Bearer k"
        # 带 Key 的出站连接不得跟随代理环境变量
        assert "proxy" in tts_mod.websockets_connect.kwargs
        assert tts_mod.websockets_connect.kwargs["proxy"] is None

    def test_missing_key_reports_error(self, client, fake_upstream, monkeypatch):
        """测试缺失键报告错误信息

        Args:
            client: 客户端参数
            fake_upstream: 参数值
            monkeypatch: 参数值
        """
        import app.services.speech.tts as tts_mod

        monkeypatch.setattr(tts_mod, "DEEPSEEK_API_KEY", "")
        with client.websocket_connect("/api/v1/speech/tts") as ws:
            ws.send_json({"type": "start"})
            error = ws.receive_json()
            assert error["event"] == "error"
            assert "未配置" in error["message"]
        # 缺 Key 早退：没有占位、也不建立上游连接
        assert tts_mod._active == set()
        assert tts_mod.websockets_connect.url is None
        assert not fake_upstream.closed

    def test_rate_limit_closes(self, client, fake_upstream, monkeypatch):
        """测试rate上限closes信息

        Args:
            client: 客户端参数
            fake_upstream: 参数值
            monkeypatch: 参数值
        """
        import app.services.speech.tts as tts_mod

        monkeypatch.setattr(tts_mod, "SPEECH_LIMIT", 1)
        with client.websocket_connect("/api/v1/speech/tts") as ws:
            ws.send_json({"type": "start"})
            ws.send_json({"event": "finish_text"})
            ws.receive_bytes()
            ws.receive_json()
        with client.websocket_connect("/api/v1/speech/tts") as ws:
            ws.send_json({"type": "start"})
            error = ws.receive_json()
            assert error["event"] == "error"

    def test_concurrent_bridge_rejected_and_slot_released(self, client, fake_upstream):
        """测试concurrentbridgerejectedslotreleased信息

        Args:
            client: 客户端参数
            fake_upstream: 参数值
        """
        import app.services.speech.tts as tts_mod

        with client.websocket_connect("/api/v1/speech/tts") as first:
            first.send_json({"type": "start"})
            first.send_json({"event": "text", "text": "你"})
            with client.websocket_connect("/api/v1/speech/tts") as second:
                second.send_json({"type": "start"})
                error = second.receive_json()
                assert error["event"] == "error"
                assert "已有朗读" in error["message"]
            # 第二路被拒不应占用第一路的占位
            assert len(tts_mod._active) == 1
        assert tts_mod._active == set()

    def test_upstream_idle_timeout_reports_error(self, client, monkeypatch):
        """回归绊线：转发阶段没有截止时间时，沉默的上游会永久占住该主体的朗读名额"""
        import app.services.speech.tts as tts_mod

        upstream = _SilentUpstream([])
        monkeypatch.setattr(tts_mod, "websockets_connect", _FakeConnect(upstream))
        monkeypatch.setattr(tts_mod, "DEEPSEEK_API_KEY", "k")
        monkeypatch.setattr(tts_mod, "DEEPSEEK_BASE_URL", "https://api.deepseek.com")
        monkeypatch.setattr(tts_mod, "_TEXT_IDLE_TIMEOUT_SECONDS", 0.5)
        with client.websocket_connect("/api/v1/speech/tts") as ws:
            ws.send_json({"type": "start"})
            ws.send_json({"event": "text", "text": "你好"})
            ws.send_json({"event": "finish_text"})
            error = ws.receive_json()
            assert error["event"] == "error"
            assert "超时" in error["message"]
        assert tts_mod._active == set()
        assert upstream.closed

    def test_upstream_error_event_logged(self, client, monkeypatch, caplog):
        """测试upstream错误eventlogged信息

        Args:
            client: 客户端参数
            monkeypatch: 参数值
            caplog: 参数值
        """
        import app.services.speech.tts as tts_mod

        upstream = _FakeUpstream([json.dumps({"event": "error", "message": "quota exceeded"})])
        monkeypatch.setattr(tts_mod, "websockets_connect", _FakeConnect(upstream))
        monkeypatch.setattr(tts_mod, "DEEPSEEK_API_KEY", "k")
        monkeypatch.setattr(tts_mod, "DEEPSEEK_BASE_URL", "https://api.deepseek.com")
        with (
            caplog.at_level(logging.WARNING, logger="app.services.speech.tts"),
            client.websocket_connect("/api/v1/speech/tts") as ws,
        ):
            ws.send_json({"type": "start"})
            ws.send_json({"event": "finish_text"})
            assert ws.receive_json()["event"] == "error"
        assert any("quota exceeded" in record.getMessage() for record in caplog.records)

    def test_upstream_early_close_does_not_fail_turn(self, client, monkeypatch):
        """上游在 finish 之前关闭时按正常收尾：已转发的音频保留，不补发错误帧"""
        import app.services.speech.tts as tts_mod

        upstream = _FakeUpstream([b"\x01\x02"])
        monkeypatch.setattr(tts_mod, "websockets_connect", _FakeConnect(upstream))
        monkeypatch.setattr(tts_mod, "DEEPSEEK_API_KEY", "k")
        monkeypatch.setattr(tts_mod, "DEEPSEEK_BASE_URL", "https://api.deepseek.com")
        with client.websocket_connect("/api/v1/speech/tts") as ws:
            ws.send_json({"type": "start"})
            ws.send_json({"event": "finish_text"})
            assert ws.receive_bytes() == b"\x01\x02"
            assert ws.receive()["type"] == "websocket.close"
        assert tts_mod._active == set()
        assert upstream.closed

    def test_rejections_are_logged(self, client, fake_upstream, caplog):
        """并发拒绝属于异常路径，必须留痕，否则线上只剩前端一句提示"""
        import app.services.speech.tts as tts_mod

        with (
            caplog.at_level(logging.WARNING, logger="app.services.speech.tts"),
            client.websocket_connect("/api/v1/speech/tts") as first,
            client.websocket_connect("/api/v1/speech/tts") as second,
        ):
            first.send_json({"type": "start"})
            first.send_json({"event": "text", "text": "你"})
            second.send_json({"type": "start"})
            assert second.receive_json()["event"] == "error"
        assert any("并发" in record.getMessage() for record in caplog.records)
        assert tts_mod._active == set()

    def test_bad_token_not_logged_as_exception(self, client, fake_upstream, caplog):
        """坏 token 只关闭不回原因，也不留异常栈，避免成为凭据探测通道"""
        with (
            caplog.at_level(logging.WARNING, logger="app.services.speech.tts"),
            client.websocket_connect("/api/v1/speech/tts") as ws,
        ):
            ws.send_json({"type": "start", "token": "invalid-token"})
            assert ws.receive()["type"] == "websocket.close"
        assert not [record for record in caplog.records if record.levelno >= logging.ERROR]


@pytest.fixture
def local_upstream(monkeypatch):
    """起一个 127.0.0.1 上的真实 websockets 上游，把真实连接的收发语义纳入测试"""
    from websockets.asyncio.client import connect as ws_connect
    from websockets.asyncio.server import serve

    import app.services.speech.tts as tts_mod

    loop = asyncio.new_event_loop()
    stop = asyncio.Event()
    ready = threading.Event()
    state = {"port": None, "payloads": [], "close_without_finish": False}

    async def handler(connection):
        """处理器信息

        Args:
            connection: 参数值
        """
        async for raw in connection:
            message = json.loads(raw)
            state["payloads"].append(message)
            event = message.get("event")
            if state["close_without_finish"]:
                # 真实关闭语义：不回音频与 finish 事件，收到全部文本后直接断开
                if event == "finish_text":
                    await connection.close()
                    return
                continue
            if event != "text":
                continue
            await connection.send(b"\x01\x02")
            await connection.send(json.dumps({"event": "finish", "code": "success", "message": ""}))

    async def serve_forever():
        """serveforever信息"""
        async with serve(handler, "127.0.0.1", 0) as server:
            state["port"] = server.sockets[0].getsockname()[1]
            ready.set()
            await stop.wait()

    def run():
        """运行信息"""
        asyncio.set_event_loop(loop)
        loop.run_until_complete(serve_forever())

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert ready.wait(5.0), "本地上游未能启动"

    def connect_local(url, **kwargs):
        # 忽略真实上游地址，只换成回环端口；其余参数（鉴权头、proxy）原样透传
        """connect本地信息"""
        return ws_connect(f"ws://127.0.0.1:{state['port']}", **kwargs)

    monkeypatch.setattr(tts_mod, "websockets_connect", connect_local)
    monkeypatch.setattr(tts_mod, "DEEPSEEK_API_KEY", "k")
    monkeypatch.setattr(tts_mod, "DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    try:
        yield state
    finally:
        loop.call_soon_threadsafe(stop.set)
        thread.join(5.0)
        loop.close()


class TestRealUpstream:
    def test_forwards_audio_and_finish_over_real_connection(self, client, local_upstream):
        """回归绊线：真实 ClientConnection 只能 recv，按异步迭代器取帧会让转发阶段直接失败"""
        import app.services.speech.tts as tts_mod

        with client.websocket_connect("/api/v1/speech/tts") as ws:
            ws.send_json({"type": "start"})
            ws.send_json({"event": "text", "text": "你好"})
            ws.send_json({"event": "finish_text"})
            assert ws.receive_bytes() == b"\x01\x02"
            finish = ws.receive_json()
            assert finish["event"] == "finish"
            assert finish["code"] == "success"
        assert tts_mod._active == set()
        assert local_upstream["payloads"] == [
            {"event": "text", "text": "你好"},
            {"event": "finish_text"},
        ]

    def test_real_upstream_close_is_not_reported_as_error(self, client, local_upstream):
        """回归绊线：真实关闭抛 ConnectionClosed 而非 ConnectionError，收窄 except 会让桥接补发错误帧"""
        import app.services.speech.tts as tts_mod

        local_upstream["close_without_finish"] = True
        with client.websocket_connect("/api/v1/speech/tts") as ws:
            ws.send_json({"type": "start"})
            ws.send_json({"event": "text", "text": "你好"})
            ws.send_json({"event": "finish_text"})
            # 没有音频也没有 error 帧：上游关闭按正常收尾，客户端直接看到关闭
            assert ws.receive()["type"] == "websocket.close"
        assert tts_mod._active == set()
        assert local_upstream["payloads"] == [
            {"event": "text", "text": "你好"},
            {"event": "finish_text"},
        ]
