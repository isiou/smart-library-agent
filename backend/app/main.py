import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import CORS_ORIGINS, ensure_directories
from app.database.chroma import close_chromadb, init_chromadb
from app.database.session import async_session, close_database, init_database
from app.routers import (
    activities,
    admin,
    analysis,
    auth,
    books,
    borrowing,
    chat,
    community,
    health,
    insights,
    latest_news,
    knowledge,
    memory,
    persona,
    regulations,
    space,
    special_collection,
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

    from app.services.agent_service import AgentService
    from app.services.llm_factory import provider_label
    from app.services.reranker_service import RerankerService
    from app.tools.registry import ToolRegistry

    ToolRegistry.initialize_defaults()

    import logging

    logging.getLogger("app.main").info("Chat provider: %s", provider_label())

    # Kick off the reranker download/load in the background. Reranking degrades to
    # simple score ordering until it is ready; it never blocks a request.
    RerankerService.warm_up_async()

    from app.services.latest_news_service import hourly_sync_loop

    track_background_task(hourly_sync_loop(async_session))

    yield

    # Cancel pending background tasks
    for task in list(_background_tasks):
        task.cancel()
    if _background_tasks:
        await asyncio.gather(*_background_tasks, return_exceptions=True)

    # Close the agent's checkpoint connection too. AgentService.shutdown() existed
    # but had no caller, so the aiosqlite handle (and its WAL) stayed open until
    # process exit.
    await AgentService.shutdown()
    # ChromaDB is synchronous, so closing it must not run on the event loop.
    await asyncio.to_thread(close_chromadb)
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
app.include_router(community.router)
app.include_router(special_collection.router)
app.include_router(insights.router)
app.include_router(persona.router)
app.include_router(space.router)
app.include_router(analysis.router)
app.include_router(activities.router)
app.include_router(latest_news.router)


@app.get("/")
async def root():
    return {"service": "AI Library System", "version": "0.1.0"}
