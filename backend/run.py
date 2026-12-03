"""后端 API 服务 uvicorn 启动入口"""

import asyncio
import contextlib
import copy
import logging
import logging.config
import os
import signal
import sys
from collections.abc import Awaitable, Callable

import uvicorn
from uvicorn.config import LOGGING_CONFIG

from app.config import ALLOW_INSECURE_DEPLOYMENT, HOST, PORT, RELOAD
from app.utils.deployment import assert_safe_bind, is_loopback_host
from app.utils.executors import shutdown_executors


_startup_logger = logging.getLogger("app.startup")

_DEMO_ADMIN_USERNAME = "admin"
_DEMO_ADMIN_PASSWORD = "123456"


def get_log_config():
    """构建带时间戳且文件输出无颜色码的日志配置"""
    log_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "log")
    os.makedirs(log_dir, exist_ok=True)
    log_file = os.path.join(log_dir, "backend.log")

    custom_log_config = copy.deepcopy(LOGGING_CONFIG)
    time_fmt = "%Y-%m-%d %H:%M:%S"

    # 控制台格式：保留 uvicorn 的 levelprefix 颜色，附加时间戳
    custom_log_config["formatters"]["default"][
        "fmt"
    ] = "%(asctime)s %(levelprefix)s [%(request_id)s] %(message)s"
    custom_log_config["formatters"]["default"]["datefmt"] = time_fmt
    custom_log_config["formatters"]["access"][
        "fmt"
    ] = '%(asctime)s %(levelprefix)s [%(request_id)s] %(client_addr)s - "%(request_line)s" %(status_code)s'
    custom_log_config["formatters"]["access"]["datefmt"] = time_fmt

    # 文件格式：禁用颜色码，使用纯文本级别名
    custom_log_config["formatters"]["file"] = {
        "()": "uvicorn.logging.DefaultFormatter",
        "fmt": "%(asctime)s %(levelname)s [%(request_id)s] %(message)s",
        "datefmt": time_fmt,
        "use_colors": False,
    }
    custom_log_config["formatters"]["file_access"] = {
        "()": "uvicorn.logging.AccessFormatter",
        "fmt": '%(asctime)s %(levelname)s [%(request_id)s] %(client_addr)s - "%(request_line)s" %(status_code)s',
        "datefmt": time_fmt,
        "use_colors": False,
    }

    custom_log_config["handlers"]["file_handler"] = {
        "class": "logging.handlers.RotatingFileHandler",
        "filename": log_file,
        "maxBytes": 10485760,
        "backupCount": 5,
        "encoding": "utf-8",
        "formatter": "file",
    }
    custom_log_config["handlers"]["access_file_handler"] = {
        "class": "logging.handlers.RotatingFileHandler",
        "filename": log_file,
        "maxBytes": 10485760,
        "backupCount": 5,
        "encoding": "utf-8",
        "formatter": "file_access",
    }
    custom_log_config["loggers"]["uvicorn"]["handlers"].append("file_handler")
    custom_log_config["loggers"]["uvicorn.access"]["handlers"] = [
        "access",
        "access_file_handler",
    ]

    custom_log_config.setdefault("filters", {})["request_id"] = {
        "()": "app.logging_utils.RequestIDFilter"
    }
    for handler in custom_log_config["handlers"].values():
        handler.setdefault("filters", []).append("request_id")

    # 访问日志过滤查询串避免记录检索词与参数值
    custom_log_config["filters"]["strip_query"] = {
        "()": "app.logging_utils.StripQueryFilter"
    }
    custom_log_config["loggers"]["uvicorn.access"].setdefault("filters", []).append(
        "strip_query"
    )

    # 配置根日志记录器承接应用日志
    custom_log_config["loggers"][""] = {
        "handlers": ["default", "file_handler"],
        "level": "INFO",
    }

    # 抑制第三方库日志噪声
    for _noisy in ("chromadb", "httpx", "httpcore", "urllib3", "PIL"):
        custom_log_config["loggers"][_noisy] = {"level": "WARNING"}
    return custom_log_config


async def _run_server(server: uvicorn.Server, stop_event: asyncio.Event) -> int:
    """等待服务启动或停止信号并返回退出码"""
    serve_task = asyncio.create_task(server.serve())
    stop_task = asyncio.create_task(stop_event.wait())
    done, _ = await asyncio.wait(
        {serve_task, stop_task}, return_when=asyncio.FIRST_COMPLETED
    )

    if stop_event.is_set():
        # 收到中断或终止信号时取消服务并按正常退出处理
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

    if serve_task in done and not getattr(server, "started", False):
        return 1
    return 0


async def _admin_password_hash(username: str = _DEMO_ADMIN_USERNAME) -> str | None:
    """查询管理员口令哈希

    Returns:
        账号不存在或数据库未就绪时返回 None
    """
    from sqlalchemy import select

    from app.database.models import User
    from app.database.session import async_session

    async with async_session() as session:
        row = await session.scalar(select(User).where(User.username == username))
    return row.password_hash if row is not None else None


async def warn_if_demo_admin_password(
    *,
    lookup: Callable[[], Awaitable[str | None]] | None = None,
    log: logging.Logger | None = None,
) -> None:
    """在非 loopback 绑定下检测管理员默认口令并告警

    Args:
        lookup: 口令哈希查询函数
        log: 告警日志记录器
    """
    if lookup is None:
        lookup = _admin_password_hash
    stored = await lookup()
    if stored is None:
        return
    from app.utils.auth import verify_password

    if await asyncio.to_thread(verify_password, _DEMO_ADMIN_PASSWORD, stored):
        (log or _startup_logger).warning(
            "演示口令告警：管理员账号 %s 仍在使用默认口令 %s；"
            "当前已允许非 loopback 绑定，任何同网段主机都能尝试登录，请立即修改密码",
            _DEMO_ADMIN_USERNAME,
            _DEMO_ADMIN_PASSWORD,
        )


async def main():
    """启动 uvicorn 并响应中断与终止信号"""
    log_config = get_log_config()
    logging.config.dictConfig(log_config)
    assert_safe_bind(HOST, ALLOW_INSECURE_DEPLOYMENT)
    _startup_logger.warning(
        "演示安全边界：默认管理员口令仅限本机内网访问，当前未启用 TLS，绑定地址 %s",
        HOST,
    )
    if not is_loopback_host(HOST):
        _startup_logger.warning(
            "已显式允许非 loopback 绑定：ALLOW_INSECURE_DEPLOYMENT=true"
        )
        try:
            await warn_if_demo_admin_password()
        except Exception:
            _startup_logger.warning("演示口令检查未完成", exc_info=True)

    config = uvicorn.Config(
        "app.main:app", host=HOST, port=PORT, reload=RELOAD, log_config=log_config
    )
    server = uvicorn.Server(config)

    loop = asyncio.get_running_loop()
    stop_event = asyncio.Event()

    def _handle_sigint():
        stop_event.set()

    if sys.platform == "win32":
        signal.signal(signal.SIGINT, lambda sig, frame: _handle_sigint())
    else:
        # 将 SIGINT 与 SIGTERM 统一映射到停止事件
        loop.add_signal_handler(signal.SIGINT, _handle_sigint)
        loop.add_signal_handler(signal.SIGTERM, _handle_sigint)

    try:
        exit_code = await _run_server(server, stop_event)
    finally:
        shutdown_executors()
    if exit_code:
        _startup_logger.error("服务在正常关闭前退出，退出码 %s", exit_code)
        sys.exit(exit_code)


if __name__ == "__main__":
    loop_factory = None
    if sys.platform == "win32":
        loop_factory = asyncio.SelectorEventLoop
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main(), loop_factory=loop_factory)
