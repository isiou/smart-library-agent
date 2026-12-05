"""存活探测与依赖就绪健康检查端点"""

from __future__ import annotations

import asyncio
import logging
import time

import httpx
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.config import (
    BOOK_DATA_SOURCE,
    DEEPSEEK_API_KEY,
    DEEPSEEK_BASE_URL,
    LLM_PROVIDER,
    ONLINE_DATA_ENABLED,
    OPAC_BASE_URL,
)
from app.database.session import async_session
from app.services.deepseek.endpoints import MODELS_PATH, api_url
from app.utils.context import request_id
from app.utils.datetimes import now_local_iso


logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])

_CORE_KEYS = ("database", "chroma")
_AUX_KEYS = ("embedding", "deepseek", "opac")
_EXTERNAL_CACHE_SECONDS = 60.0
_external_cache: tuple[float, dict] | None = None
_external_lock = asyncio.Lock()


def _base_payload() -> dict:
    """构造健康检查基础响应字段"""
    return {"service": "AI Library System", "version": "0.1.0"}


def _check(status: str, latency_ms: float, detail: str = "") -> dict:
    """构造单项依赖检查结果"""
    return {"status": status, "latency_ms": round(latency_ms, 1), "detail": detail}


def _log_failure(name: str, exc: BaseException | None = None) -> None:
    """将内部异常写入日志，响应仅保留固定文案"""
    logger.warning("依赖检查 %s 失败，request_id=%s", name, request_id.get(""), exc_info=exc)


async def _check_database() -> dict:
    """探测 SQLite 数据库连通性"""
    started = time.perf_counter()
    try:

        async def _ping() -> None:
            """ping信息"""
            async with async_session() as session:
                await session.execute(text("SELECT 1"))

        await asyncio.wait_for(_ping(), timeout=1.0)
        return _check("ok", (time.perf_counter() - started) * 1000)
    except Exception as exc:
        _log_failure("database", exc)
        return _check("error", (time.perf_counter() - started) * 1000, "数据库不可用")


async def _check_chroma() -> dict:
    """探测 ChromaDB 向量库连通性"""
    started = time.perf_counter()
    try:

        def _heartbeat() -> None:
            """heartbeat信息"""
            from app.database.chroma import get_chroma_client

            get_chroma_client().heartbeat()

        await asyncio.wait_for(asyncio.to_thread(_heartbeat), timeout=1.0)
        return _check("ok", (time.perf_counter() - started) * 1000)
    except Exception as exc:
        _log_failure("chroma", exc)
        return _check("error", (time.perf_counter() - started) * 1000, "向量库不可用")


def _check_embedding() -> dict:
    """读取嵌入模型就绪状态"""
    from app.utils.runtime_status import embedding_status

    ready, error = embedding_status()
    if ready:
        return _check("ok", 0.0)
    if error:
        _log_failure("embedding", RuntimeError(error))
    return _check("error", 0.0, "嵌入模型未就绪")


async def _check_deepseek() -> dict:
    """探测 DeepSeek API 连通性"""
    if LLM_PROVIDER != "deepseek":
        return _check("disabled", 0.0, "LLM_PROVIDER 不是 deepseek")
    if not DEEPSEEK_API_KEY:
        return _check("disabled", 0.0, "未配置 DEEPSEEK_API_KEY")
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            response = await client.get(
                api_url(DEEPSEEK_BASE_URL, MODELS_PATH),
                headers={"Authorization": f"Bearer {DEEPSEEK_API_KEY}"},
            )
        if response.status_code >= 400:
            return _check(
                "error",
                (time.perf_counter() - started) * 1000,
                f"DeepSeek 返回 HTTP {response.status_code}",
            )
        return _check("ok", (time.perf_counter() - started) * 1000)
    except Exception as exc:
        _log_failure("deepseek", exc)
        return _check("error", (time.perf_counter() - started) * 1000, "DeepSeek 连接失败")


async def _check_opac() -> dict:
    """探测在线 OPAC 连通性"""
    if not ONLINE_DATA_ENABLED or BOOK_DATA_SOURCE != "online":
        return _check("disabled", 0.0, "当前未启用在线 OPAC")
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=2.0, follow_redirects=False) as client:
            response = await client.head(OPAC_BASE_URL.rstrip("/") + "/")
        if response.status_code >= 400:
            return _check(
                "error",
                (time.perf_counter() - started) * 1000,
                f"OPAC 返回 HTTP {response.status_code}",
            )
        return _check("ok", (time.perf_counter() - started) * 1000)
    except Exception as exc:
        _log_failure("opac", exc)
        return _check("error", (time.perf_counter() - started) * 1000, "OPAC 连接失败")


async def _external_checks() -> dict:
    """执行带缓存与锁保护的外部依赖检查"""
    global _external_cache
    now = time.monotonic()
    if _external_cache is not None and now - _external_cache[0] < _EXTERNAL_CACHE_SECONDS:
        return _external_cache[1]
    async with _external_lock:
        now = time.monotonic()
        if _external_cache is not None and now - _external_cache[0] < _EXTERNAL_CACHE_SECONDS:
            return _external_cache[1]
        deepseek, opac = await asyncio.gather(_check_deepseek(), _check_opac())
        checks = {"deepseek": deepseek, "opac": opac}
        _external_cache = (now, checks)
        return checks


@router.get("/api/v1/health")
async def health_check():
    """返回轻量存活状态供启动脚本与探活使用

    Returns:
        处理结果
    """
    return {"status": "ok", **_base_payload()}


@router.get("/api/v1/health/live")
async def health_live():
    """返回进程存活状态，不探测任何依赖

    Returns:
        处理结果
    """
    return {"status": "ok", **_base_payload()}


@router.get("/api/v1/health/ready")
async def health_ready():
    """检查依赖就绪状态，核心失败返回 503 且辅助失败标记 degraded

    Returns:
        处理结果
    """
    database, chroma = await asyncio.gather(_check_database(), _check_chroma())
    embedding = _check_embedding()
    external = await _external_checks()

    checks = {
        "database": database,
        "chroma": chroma,
        "embedding": embedding,
        **external,
    }
    core_ok = all(checks[key]["status"] == "ok" for key in _CORE_KEYS)
    aux_ok = all(checks[key]["status"] in ("ok", "disabled") for key in _AUX_KEYS)
    if not core_ok:
        status = "unavailable"
    elif not aux_ok:
        status = "degraded"
    else:
        status = "ok"

    if core_ok and not aux_ok:
        degraded = sorted(key for key in _AUX_KEYS if checks[key]["status"] not in ("ok", "disabled"))
        logger.error("健康状态降级但返回 200：%s", ", ".join(degraded))

    payload = {
        "status": status,
        **_base_payload(),
        "checked_at": now_local_iso(),
        "checks": checks,
    }
    return JSONResponse(status_code=200 if core_ok else 503, content=payload)
