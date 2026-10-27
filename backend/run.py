"""后端 API 服务入口：按 `app.config` 的配置启动 uvicorn。"""

import asyncio
import copy
import logging
import os
import signal
import sys

import uvicorn
from uvicorn.config import LOGGING_CONFIG

from app.config import ALLOW_INSECURE_DEPLOYMENT, HOST, PORT, RELOAD
from app.utils.deployment import assert_safe_bind, is_loopback_host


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

    # 格式化交给 uvicorn，日志同时写文件。
    custom_log_config["loggers"]["uvicorn"]["handlers"].append("file_handler")
    custom_log_config["loggers"]["uvicorn.access"]["handlers"].append("file_handler")

    # access log 只保留 path，不落查询串（检索词、参数值）。
    custom_log_config.setdefault("filters", {})["strip_query"] = {"()": "app.logging_utils.StripQueryFilter"}
    custom_log_config["loggers"]["uvicorn.access"].setdefault("filters", []).append("strip_query")

    # 根 logger 承接其余应用日志。
    custom_log_config["loggers"][""] = {
        "handlers": ["default", "file_handler"],
        "level": "INFO",
    }
    return custom_log_config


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

    serve_task = asyncio.create_task(server.serve())
    import contextlib

    await stop_event.wait()
    serve_task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await serve_task


if __name__ == "__main__":
    import contextlib

    loop_factory = None
    if sys.platform == "win32":
        loop_factory = asyncio.SelectorEventLoop
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main(), loop_factory=loop_factory)
