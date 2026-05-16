import asyncio
import signal
import sys

import uvicorn

from app.config import HOST, PORT, RELOAD


async def main():
    config = uvicorn.Config("app.main:app", host=HOST, port=PORT, reload=RELOAD)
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
    await stop_event.wait()
    serve_task.cancel()
    try:
        await serve_task
    except asyncio.CancelledError:
        pass


if __name__ == "__main__":
    loop_factory = None
    if sys.platform == "win32":
        loop_factory = asyncio.SelectorEventLoop
    try:
        asyncio.run(main(), loop_factory=loop_factory)
    except KeyboardInterrupt:
        pass
