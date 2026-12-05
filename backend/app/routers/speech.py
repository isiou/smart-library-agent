"""语音能力探测、ASR 整段转写与 TTS WebSocket 桥接端点"""

from __future__ import annotations

import logging

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Request,
    UploadFile,
    WebSocket,
)

from app.config import SPEECH_LIMIT
from app.database.models import User
from app.services.speech import resolve_speech_engines
from app.services.speech.asr import (
    MAX_ASR_BYTES,
    AsrError,
    AsrUnavailable,
    transcribe,
    validate_audio,
)
from app.services.speech.tts import bridge_tts
from app.utils import rate_limit
from app.utils.auth import get_optional_user


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/speech", tags=["speech"])


@router.get("/capabilities")
async def capabilities() -> dict:
    """返回当前可用的 TTS 与 ASR 引擎

    Returns:
        字典结果
    """
    return resolve_speech_engines()


@router.post("/asr")
async def asr(
    request: Request,
    file: UploadFile = File(...),
    user: User | None = Depends(get_optional_user),
) -> dict:
    """校验音频后代理 DeepSeek ASR 整段转写

    Args:
        request: 请求参数
        file: 文件参数
        user: 用户参数

    Returns:
        字典结果

    Raises:
        HTTPException: 异常情形
    """
    rate_limit.check(request, user, limit=(600, SPEECH_LIMIT), scope="speech")
    # 仅读取上限加一字节避免超大上传占用内存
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
    """桥接 TTS 流式合成 WebSocket 连接

    Args:
        websocket: 参数值
    """
    await bridge_tts(websocket)
