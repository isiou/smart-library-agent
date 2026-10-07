"""FastAPI 应用装配：lifespan 初始化与关闭、后台任务登记、路由与 CORS 注册。"""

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
    knowledge,
    latest_news,
    memory,
    persona,
    regulations,
    space,
    special_collection,
)


_background_tasks: set[asyncio.Task] = set()


def track_background_task(coro) -> None:
    """登记一个后台协程，进程关闭时会被取消。"""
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

    # 在后台启动重排模型的下载/加载。就绪之前重排降级为按分数排序，
    # 而且它永远不阻塞请求。
    RerankerService.warm_up_async()

    from app.config import LATEST_NEWS_SYNC_ENABLED

    # 最新消息的官网同步默认开启；测试与 CI 用 LATEST_NEWS_SYNC_ENABLED=0 关掉它。
    # 否则任何用到 `client` fixture 的用例一启动就会真的去抓 library.xujc.com 的
    # 三个栏目并对新条目调用 LLM 审批（`sync_news(..., trigger="scheduled")`），
    # 实测让整套测试卡住十几分钟、CPU 只走了 9 秒。
    if LATEST_NEWS_SYNC_ENABLED:
        from app.services.latest_news_service import hourly_sync_loop

        track_background_task(hourly_sync_loop(async_session))

    yield

    # 取消尚未结束的后台任务
    for task in list(_background_tasks):
        task.cancel()
    if _background_tasks:
        await asyncio.gather(*_background_tasks, return_exceptions=True)

    # 也要关掉 Agent 的 checkpoint 连接。AgentService.shutdown() 早就存在，
    # 但一直没有调用方，于是 aiosqlite 句柄（连同它的 WAL）会一直开到进程退出。
    await AgentService.shutdown()
    # ChromaDB 是同步 API，关闭动作不能跑在事件循环上。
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
