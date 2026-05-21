import asyncio
import copy
import os
import signal
import sys

import uvicorn
from uvicorn.config import LOGGING_CONFIG

from app.config import HOST, PORT, RELOAD


def get_log_config():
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

    # Let uvicorn format and send to file
    custom_log_config["loggers"]["uvicorn"]["handlers"].append("file_handler")
    custom_log_config["loggers"]["uvicorn.access"]["handlers"].append("file_handler")

    # Root logger for all other app logs
    custom_log_config["loggers"][""] = {
        "handlers": ["default", "file_handler"],
        "level": "INFO",
    }
    return custom_log_config


async def main():
    log_config = get_log_config()
    config = uvicorn.Config(
        "app.main:app", host=HOST, port=PORT, reload=RELOAD, log_config=log_config
    )
    server = uvicorn.Server(config)

    # Graceful shutdown on Ctrl+C — suppress the CancelledError → KeyboardInterrupt
    # chain that asyncio.run() produces on Python 3.14+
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
