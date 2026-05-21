import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import CORS_ORIGINS, ensure_directories
from app.database.chroma import close_chromadb, init_chromadb
from app.database.session import close_database, init_database
from app.routers import (
    admin,
    auth,
    books,
    borrowing,
    chat,
    health,
    knowledge,
    memory,
    regulations,
)

_background_tasks: set[asyncio.Task] = set()


def track_background_task(coro) -> None:
    """Register a background coroutine that will be cancelled on shutdown."""
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_directories()
    await init_database()
    await asyncio.to_thread(init_chromadb)

    from app.config import SECRET_KEY

    if SECRET_KEY == "b7663695c2b4f20f3ea4ce3a70a9a43d2bf1661062cdeb3cb0c6639ddaa387a4":
        import logging

        logging.getLogger("app.main").critical(
            "SECRET_KEY env var is not set! Using hardcoded default — "
            "anyone with access to the source code can forge valid JWTs. "
            "Set the SECRET_KEY environment variable in production."
        )
    from app.services.reranker_service import RerankerService
    from app.tools.registry import ToolRegistry

    ToolRegistry.initialize_defaults()
    import threading

    threading.Thread(target=RerankerService._ensure_model, daemon=True).start()
    yield
    # Cancel pending background tasks
    for task in list(_background_tasks):
        task.cancel()
    if _background_tasks:
        await asyncio.gather(*_background_tasks, return_exceptions=True)
    close_chromadb()
    await close_database()


app = FastAPI(title="AI Library System", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in CORS_ORIGINS.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(chat.router)
app.include_router(knowledge.router)
app.include_router(books.router)
app.include_router(borrowing.router)
app.include_router(regulations.router)
app.include_router(admin.router)
app.include_router(memory.router)


@app.get("/")
async def root():
    return {"service": "AI Library System", "version": "0.1.0"}
