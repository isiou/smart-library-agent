"""健康检查端点：轻量存活与依赖就绪。"""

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
from app.utils.context import request_id
from app.utils.datetimes import now_local_iso


logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])

_CORE_KEYS = ("database", "chroma")
# 嵌入模型与外部 API 失败归 degraded：Ollama 未就绪时只读浏览、登录与本地检索
# 仍然可用，把 embedding 算进核心会让整站探活 503，误导编排层重启一个健康进程。
# `embedding_status` 字段语义保留，消费方仍能看到嵌入是否就绪。
_AUX_KEYS = ("embedding", "deepseek", "opac")
_EXTERNAL_CACHE_SECONDS = 60.0
_external_cache: tuple[float, dict] | None = None
_external_lock = asyncio.Lock()


def _base_payload() -> dict:
    return {"service": "AI Library System", "version": "0.1.0"}


def _check(status: str, latency_ms: float, detail: str = "") -> dict:
    return {"status": status, "latency_ms": round(latency_ms, 1), "detail": detail}


def _log_failure(name: str, exc: BaseException | None = None) -> None:
    """把内部异常写进日志；响应只保留固定类别文案。"""
    logger.warning("health check %s failed (request_id=%s)", name, request_id.get(""), exc_info=exc)


async def _check_database() -> dict:
    started = time.perf_counter()
    try:

        async def _ping() -> None:
            async with async_session() as session:
                await session.execute(text("SELECT 1"))

        await asyncio.wait_for(_ping(), timeout=1.0)
        return _check("ok", (time.perf_counter() - started) * 1000)
    except Exception as exc:
        _log_failure("database", exc)
        return _check("error", (time.perf_counter() - started) * 1000, "数据库不可用")


async def _check_chroma() -> dict:
    started = time.perf_counter()
    try:

        def _heartbeat() -> None:
            from app.database.chroma import get_chroma_client

            get_chroma_client().heartbeat()

        await asyncio.wait_for(asyncio.to_thread(_heartbeat), timeout=1.0)
        return _check("ok", (time.perf_counter() - started) * 1000)
    except Exception as exc:
        _log_failure("chroma", exc)
        return _check("error", (time.perf_counter() - started) * 1000, "向量库不可用")


def _check_embedding() -> dict:
    from app.utils.runtime_status import embedding_status

    ready, error = embedding_status()
    if ready:
        return _check("ok", 0.0)
    if error:
        _log_failure("embedding", RuntimeError(error))
    return _check("error", 0.0, "嵌入模型未就绪")


async def _check_deepseek() -> dict:
    if LLM_PROVIDER != "deepseek":
        return _check("disabled", 0.0, "LLM_PROVIDER 不是 deepseek")
    if not DEEPSEEK_API_KEY:
        return _check("disabled", 0.0, "未配置 DEEPSEEK_API_KEY")
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            response = await client.get(
                f"{DEEPSEEK_BASE_URL.rstrip('/')}/models",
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
    """轻量存活检查；保持原有响应，兼容启动脚本与探活。"""
    return {"status": "ok", **_base_payload()}


@router.get("/api/v1/health/live")
async def health_live():
    """进程存活检查，不触依赖。"""
    return {"status": "ok", **_base_payload()}


@router.get("/api/v1/health/ready")
async def health_ready():
    """依赖就绪检查：核心依赖（数据库/向量库）失败返回 503；嵌入模型与外部
    依赖失败只标记 degraded —— 只读浏览与检索在此情形下仍然可用。"""
    database, chroma = await asyncio.gather(_check_database(), _check_chroma())
    embedding = _check_embedding()
    external = await _external_checks()

    checks = {"database": database, "chroma": chroma, "embedding": embedding, **external}
    core_ok = all(checks[key]["status"] == "ok" for key in _CORE_KEYS)
    aux_ok = all(checks[key]["status"] in ("ok", "disabled") for key in _AUX_KEYS)
    if not core_ok:
        status = "unavailable"
    elif not aux_ok:
        status = "degraded"
    else:
        status = "ok"

    # 「探活失败但 HTTP 仍 200」的唯一路径（degraded 依赖失败仍返回 200，让编排层
    # 不会误重启一个健康的进程）。只看状态码的探针方会把这种状态当成一切正常，
    # 所以必须在日志里留下可判定的记录。失败的详细异常已由各 check 的
    # `_log_failure` 记录，这里只记结论与涉及项，避免同一轮探活重复打堆栈。
    if core_ok and not aux_ok:
        degraded = sorted(key for key in _AUX_KEYS if checks[key]["status"] not in ("ok", "disabled"))
        logger.error("health degraded but returning 200: %s", ", ".join(degraded))

    payload = {
        "status": status,
        **_base_payload(),
        "checked_at": now_local_iso(),
        "checks": checks,
    }
    return JSONResponse(status_code=200 if core_ok else 503, content=payload)
