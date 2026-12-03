"""DeepSeek TTS 流式桥接，含计费字符限界、首帧鉴权与上游双向转发"""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import AsyncExitStack, suppress
from types import SimpleNamespace

from fastapi import HTTPException, WebSocket, WebSocketDisconnect
from websockets import connect as websockets_connect

from app.config import (
    DEEPSEEK_API_KEY,
    DEEPSEEK_BASE_URL,
    DEEPSEEK_TTS_VOICE,
    SPEECH_LIMIT,
)
from app.database.models import User
from app.services.deepseek.endpoints import tts_ws_url
from app.utils import rate_limit


logger = logging.getLogger(__name__)

# 官方按计费字符计费，汉字算 2 其余算 1，单次上限 1 万
MAX_TTS_BILLING_CHARS = 10000
# 文本帧总字节上限，避免单连接把整篇文档推入上游
MAX_TTS_TEXT_BYTES = 64 * 1024
# 首条 start 帧等待上限，防止空连接长期占用协程
_START_TIMEOUT_SECONDS = 10.0
# 文本帧空闲上限，与上游 60 秒 idle 超时一致，超时按正常断开收尾
_TEXT_IDLE_TIMEOUT_SECONDS = 60.0
_ALLOWED_VOICES = ("stella", "tide")

# 每主体限 1 路桥接，检查与占位间无 await，单事件循环内原子
_active: set[str] = set()


def billing_chars(text: str) -> int:
    """按官方口径统计计费字符，汉字算 2 其余算 1"""
    return sum(2 if "\u4e00" <= ch <= "\u9fff" else 1 for ch in text)


async def _authenticate(start: dict) -> User | None:
    """校验首条消息的 JWT，无 token 按游客返回 None，坏 token 抛出异常"""
    token = start.get("token")
    if not token:
        return None
    from app.database.session import async_session
    from app.utils.auth import _load_user_from_token

    async with async_session() as session:
        return await _load_user_from_token(token, session)


def _subject(websocket: WebSocket, user: User | None) -> str:
    """生成限流与并发键，登录按账号，游客按可信代理解析后的 IP"""
    if user is not None:
        return f"user:{user.id}"
    # WebSocket 与 Request 均带 client 和 headers，复用同一套游客 IP 解析
    shim = SimpleNamespace(client=websocket.client, headers=websocket.headers)
    return f"ip:{rate_limit.client_ip(shim)}"


async def _send_error(websocket: WebSocket, message: str) -> None:
    """尽力下发错误事件，连接断开时忽略"""
    with suppress(Exception):
        await websocket.send_json({"event": "error", "message": message})


async def _close(websocket: WebSocket, code: int = 1000) -> None:
    """关闭前端连接，重复关闭或已断开时忽略异常"""
    with suppress(Exception):
        await websocket.close(code=code)


def _log_upstream_event(item: str) -> None:
    """记录上游 error 帧与失败 finish，仅写 code 和 message，不写 Key 与用户文本"""
    try:
        message = json.loads(item)
    except ValueError:
        return
    if not isinstance(message, dict):
        return
    event = message.get("event")
    code = message.get("code")
    if event == "error" or (event == "finish" and code != "success"):
        logger.warning(
            "语音合成上游报告 %s，代码 %s，消息 %s",
            event,
            code,
            message.get("message"),
        )


async def bridge_tts(websocket: WebSocket) -> None:
    """桥接 TTS WebSocket，完成鉴权、限界与双向转发，结束路径均关闭上游并释放占位"""
    await websocket.accept()
    slot: str | None = None
    upstream_stack = AsyncExitStack()
    try:
        try:
            start = await asyncio.wait_for(
                websocket.receive_json(), timeout=_START_TIMEOUT_SECONDS
            )
        except (TimeoutError, WebSocketDisconnect, ValueError, KeyError):
            await _close(websocket, 1008)
            return
        if not isinstance(start, dict) or start.get("type") != "start":
            await _close(websocket, 1008)
            return

        try:
            user = await _authenticate(start)
        except HTTPException:
            # 坏 token 只关闭连接不回原因，避免成为凭据探测通道
            await _close(websocket, 1008)
            return
        except Exception:
            logger.exception("TTS authentication failed")
            await _close(websocket, 1011)
            return

        if not DEEPSEEK_API_KEY:
            await _send_error(websocket, "语音合成服务未配置")
            await _close(websocket, 1011)
            return

        subject = _subject(websocket, user)
        try:
            # 传入 identity 以避开 WS 上不存在的 Request 对象
            rate_limit.check(
                None, user, limit=(600, SPEECH_LIMIT), scope="speech", identity=subject
            )
        except HTTPException:
            logger.warning("语音合成触发限流")
            await _send_error(websocket, "语音请求过于频繁，请稍后再试")
            await _close(websocket, 1008)
            return

        if subject in _active:
            logger.warning("语音合成并发桥接被拒绝")
            await _send_error(websocket, "已有朗读正在进行")
            await _close(websocket, 1008)
            return
        _active.add(subject)
        # 仅在占位成功后由 finally 释放，避免被拒连接清掉持有者名额
        slot = subject

        voice = start.get("voice_id") or DEEPSEEK_TTS_VOICE
        if voice not in _ALLOWED_VOICES:
            voice = DEEPSEEK_TTS_VOICE
        url = tts_ws_url(DEEPSEEK_BASE_URL, voice)
        upstream = await upstream_stack.enter_async_context(
            websockets_connect(
                url,
                additional_headers={"Authorization": f"Bearer {DEEPSEEK_API_KEY}"},
                # 携带 Key 的出站连接不跟随代理环境变量，trust_env=False
                proxy=None,
            )
        )

        chars = 0
        text_bytes = 0
        client_done = False
        while not client_done:
            try:
                raw = await asyncio.wait_for(
                    websocket.receive_text(), timeout=_TEXT_IDLE_TIMEOUT_SECONDS
                )
            except TimeoutError:
                # 空闲超时按正常断开收尾，释放占位并关闭上游
                await _send_error(websocket, "朗读超时，请重新开始")
                return
            try:
                message = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(message, dict):
                continue
            event = message.get("event")
            if event == "text":
                text = message.get("text") or ""
                if not isinstance(text, str):
                    continue
                # 字符数少于计费字符与 UTF-8 字节数，超大帧在计费编码前拒绝
                if (
                    len(text) > MAX_TTS_BILLING_CHARS
                    or text_bytes + len(text) > MAX_TTS_TEXT_BYTES
                ):
                    logger.warning("语音合成文本帧过大：%d 字符", len(text))
                    await _send_error(websocket, "朗读文本过长")
                    return
                chars += billing_chars(text)
                text_bytes += len(text.encode("utf-8"))
                if chars > MAX_TTS_BILLING_CHARS or text_bytes > MAX_TTS_TEXT_BYTES:
                    logger.warning(
                        "语音合成文本超限：%d 字符，%d 字节", chars, text_bytes
                    )
                    await _send_error(websocket, "朗读文本过长")
                    return
                # 出站帧仅带白名单字段，避免客户端注入音色与格式参数
                await upstream.send(json.dumps({"event": "text", "text": text}))
            elif event == "finish_text":
                await upstream.send(json.dumps({"event": "finish_text"}))
                client_done = True

        # 上游 finish 或 error 帧只转发一条即结束，逐帧等待不设整段截止
        while True:
            try:
                # ClientConnection 无 `__anext__`，不能使用 `anext()`
                item = await asyncio.wait_for(
                    upstream.recv(), timeout=_TEXT_IDLE_TIMEOUT_SECONDS
                )
            except TimeoutError:
                logger.warning("语音合成上游在排空阶段空闲超时")
                await _send_error(websocket, "语音合成超时，请稍后重试")
                return
            except Exception as e:
                # 上游提前关闭按正常收尾，已收到帧有效，不补发错误
                logger.warning("语音合成上游在完成前关闭：%s", type(e).__name__)
                break
            if isinstance(item, bytes):
                await websocket.send_bytes(item)
                continue
            _log_upstream_event(item)
            await websocket.send_text(item)
            break
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception("TTS bridge failed")
        await _send_error(websocket, "语音合成暂时不可用，请稍后重试")
    finally:
        if slot is not None:
            _active.discard(slot)
        try:
            await upstream_stack.aclose()
        except Exception as e:
            logger.warning("语音合成上游连接关闭失败：%s", e)
        await _close(websocket)
