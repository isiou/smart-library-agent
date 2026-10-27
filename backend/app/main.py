"""FastAPI 应用装配：lifespan 初始化与关闭、后台任务登记、路由与 CORS 注册。"""

import asyncio
import logging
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
    catalog,
    chat,
    community,
    health,
    insights,
    knowledge,
    latest_news,
    memory,
    persona,
    reading,
    regulations,
    space,
    special_collection,
    sync_admin,
)


_background_tasks: set[asyncio.Task] = set()

logger = logging.getLogger(__name__)


def _cors_policy(raw: str) -> dict:
    """由 `CORS_ORIGINS` 推出中间件参数。

    通配来源与 `allow_credentials` 不能并存：浏览器会直接拒绝「`*` + 允许凭据」的
    响应，跨域请求全部失败，而报错只出现在浏览器控制台里。本项目的认证是
    Authorization 头里的 Bearer 令牌，不依赖 Cookie，所以通配时关掉凭据
    不损失任何功能，也不会把带凭据的跨域请求变成可被任意站点发起的。
    """
    origins = [item.strip() for item in raw.split(",") if item.strip()]
    wildcard = "*" in origins
    if wildcard:
        logger.warning("CORS_ORIGINS 含 * —— 已关闭 allow_credentials")
    return {
        "allow_origins": origins,
        "allow_credentials": not wildcard,
        "allow_methods": ["*"],
        "allow_headers": ["*"],
        # 429 的 Retry-After 要让跨域前端读得到，否则只能看到「请求失败」。
        "expose_headers": ["Retry-After"],
    }


def track_background_task(coro) -> asyncio.Task:
    """登记一个后台协程，进程关闭时会被取消；返回任务便于调用方挂完成回调。"""
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_directories()
    await init_database()
    await asyncio.to_thread(init_chromadb)

    from app.services.sync_admin_service import mark_interrupted_runs

    async with async_session() as session:
        await mark_interrupted_runs(session)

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

    from app.config import ONLINE_DATA_ENABLED

    # 三个循环在 online 模式下都启动；是否真正执行由每轮读取的落库配置决定。
    # 这样管理面板启用一个先前关闭的任务时，不必重启进程。
    if ONLINE_DATA_ENABLED:
        from app.services.catalog_highlight_service import sync_loop as catalog_sync_loop
        from app.services.latest_news_service import hourly_sync_loop
        from app.services.official_content_service import sync_loop as official_sync_loop

        track_background_task(hourly_sync_loop(async_session))
        track_background_task(catalog_sync_loop(async_session))
        track_background_task(official_sync_loop(async_session))

    yield

    # 取消尚未结束的后台任务
    for task in list(_background_tasks):
        task.cancel()
    if _background_tasks:
        await asyncio.gather(*_background_tasks, return_exceptions=True)

    # Agent 的 checkpoint 连接必须在这里关掉：否则 aiosqlite 句柄（连同它的 WAL）
    # 会一直开到进程退出。
    await AgentService.shutdown()
    # ChromaDB 是同步 API，关闭动作不能跑在事件循环上。
    await asyncio.to_thread(close_chromadb)
    await close_database()


app = FastAPI(title="AI Library System", version="0.1.0", lifespan=lifespan)

app.add_middleware(CORSMiddleware, **_cors_policy(CORS_ORIGINS))

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(chat.router)
app.include_router(knowledge.router)
app.include_router(books.router)
app.include_router(catalog.router)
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
app.include_router(reading.router)
app.include_router(sync_admin.router)


@app.get("/")
async def root():
    return {"service": "AI Library System", "version": "0.1.0"}
