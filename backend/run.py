"""后端 API 服务入口：按 `app.config` 的配置启动 uvicorn。"""

import asyncio
import contextlib
import copy
import logging
import os
import signal
import sys

import uvicorn
from uvicorn.config import LOGGING_CONFIG

from app.config import ALLOW_INSECURE_DEPLOYMENT, HOST, PORT, RELOAD
from app.utils.deployment import assert_safe_bind, is_loopback_host
from app.utils.executors import shutdown_executors


def get_log_config():
    """在 uvicorn 默认日志配置上追加轮转文件 handler，日志目录为 `log/backend.log`。"""
    log_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "log")
    os.makedirs(log_dir, exist_ok=True)
    log_file = os.path.join(log_dir, "backend.log")

    custom_log_config = copy.deepcopy(LOGGING_CONFIG)
    custom_log_config["handlers"]["file_handler"] = {
        "class": "logging.handlers.RotatingFileHandler",
        "filename": log_file,
        "maxBytes": 10485760,
        "backupCount": 5,
        "encoding": "utf-8",
        "formatter": "default",
    }

    # 格式化交给 uvicorn，日志同时写文件；所有 handler 都注入 request_id。
    custom_log_config["formatters"]["default"]["fmt"] = "%(levelprefix)s [%(request_id)s] %(message)s"
    custom_log_config["formatters"]["access"]["fmt"] = (
        '%(levelprefix)s [%(request_id)s] %(client_addr)s - "%(request_line)s" %(status_code)s'
    )
    custom_log_config["loggers"]["uvicorn"]["handlers"].append("file_handler")
    custom_log_config["loggers"]["uvicorn.access"]["handlers"].append("file_handler")

    custom_log_config.setdefault("filters", {})["request_id"] = {
        "()": "app.logging_utils.RequestIDFilter"
    }
    for handler in custom_log_config["handlers"].values():
        handler.setdefault("filters", []).append("request_id")

    # access log 只保留 path，不落查询串（检索词、参数值）。
    custom_log_config["filters"]["strip_query"] = {"()": "app.logging_utils.StripQueryFilter"}
    custom_log_config["loggers"]["uvicorn.access"].setdefault("filters", []).append("strip_query")

    # 根 logger 承接其余应用日志。
    custom_log_config["loggers"][""] = {
        "handlers": ["default", "file_handler"],
        "level": "INFO",
    }
    return custom_log_config


async def _run_server(server: uvicorn.Server, stop_event: asyncio.Event) -> int:
    """等待 serve 或 Ctrl+C 中先发生的一个，返回进程退出码。

    只等 `stop_event` 时，uvicorn 因端口占用/lifespan 失败提前返回，进程会
    永远活着却不再监听；`serve_task` 必须先完成也必须被检查。
    """
    serve_task = asyncio.create_task(server.serve())
    stop_task = asyncio.create_task(stop_event.wait())
    done, _ = await asyncio.wait({serve_task, stop_task}, return_when=asyncio.FIRST_COMPLETED)

    if stop_event.is_set():
        # Ctrl+C / SIGTERM：取消 serve，按正常退出处理。
        if not serve_task.done():
            serve_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await serve_task
        return 0

    stop_task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await stop_task

    try:
        exc = serve_task.exception() if serve_task.done() else None
    except asyncio.CancelledError:
        return 1
    if exc is not None:
        raise exc

    # uvicorn 在启动失败（端口占用、lifespan 异常）时可能正常返回而不抛异常；
    # `started` 为 False 说明它从未开始监听，必须非零退出。
    if serve_task in done and not getattr(server, "started", False):
        return 1
    return 0


async def main():
    """启动 uvicorn，并让它能被 Ctrl+C 收口。"""
    assert_safe_bind(HOST, ALLOW_INSECURE_DEPLOYMENT)
    startup_logger = logging.getLogger("app.startup")
    startup_logger.warning("演示安全边界：默认管理员口令仅限本机/内网；当前未启用 TLS。绑定地址=%s", HOST)
    if not is_loopback_host(HOST):
        startup_logger.warning("已显式允许非 loopback 绑定：ALLOW_INSECURE_DEPLOYMENT=true")

    log_config = get_log_config()
    config = uvicorn.Config("app.main:app", host=HOST, port=PORT, reload=RELOAD, log_config=log_config)
    server = uvicorn.Server(config)

    # Ctrl+C 优雅退出：压掉 Python 3.14+ 上 asyncio.run() 产生的
    # CancelledError → KeyboardInterrupt 链。
    loop = asyncio.get_running_loop()
    stop_event = asyncio.Event()

    def _handle_sigint():
        stop_event.set()

    if sys.platform == "win32":
        signal.signal(signal.SIGINT, lambda sig, frame: _handle_sigint())
    else:
        loop.add_signal_handler(signal.SIGINT, _handle_sigint)

    try:
        exit_code = await _run_server(server, stop_event)
    finally:
        # 进程级收尾：只取消尚未开始的排队任务；测试里会反复创建 app，不能把
        # 这个全局池放在 lifespan 里关闭。
        shutdown_executors()
    if exit_code:
        startup_logger.error("uvicorn exited before a normal shutdown (exit_code=%s)", exit_code)
        sys.exit(exit_code)


if __name__ == "__main__":
    loop_factory = None
    if sys.platform == "win32":
        loop_factory = asyncio.SelectorEventLoop
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main(), loop_factory=loop_factory)
