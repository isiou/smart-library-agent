"""语音端点：能力探测、ASR 整段转写、TTS WebSocket 桥接。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, WebSocket

from app.config import SPEECH_LIMIT
from app.database.models import User
from app.services.speech import resolve_speech_engines
from app.services.speech.asr import MAX_ASR_BYTES, AsrError, AsrUnavailable, transcribe, validate_audio
from app.services.speech.tts import bridge_tts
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
    # 只读到上限加一字节，超大上传不必整段载入内存。
    data = await file.read(MAX_ASR_BYTES + 1)
    try:
        validate_audio(data)
        return await transcribe(data, file.filename or "speech.wav")
    except AsrUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    except AsrError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.websocket("/tts")
async def tts(websocket: WebSocket) -> None:
    """TTS 流式合成桥接；帧协议见 `app/services/speech/tts.py`。"""
    await bridge_tts(websocket)
