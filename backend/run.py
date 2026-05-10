import asyncio
import sys

import uvicorn

from app.config import HOST, PORT, RELOAD


async def main():
    config = uvicorn.Config("app.main:app", host=HOST, port=PORT, reload=RELOAD)
    server = uvicorn.Server(config)
    await server.serve()


if __name__ == "__main__":
    loop_factory = None
    if sys.platform == "win32":
        loop_factory = asyncio.SelectorEventLoop
    asyncio.run(main(), loop_factory=loop_factory)
