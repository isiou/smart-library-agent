"""FastAPI 应用装配：lifespan 初始化与关闭、后台任务登记、路由与 CORS 注册。"""

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import (
    ALLOW_INSECURE_DEPLOYMENT,
    CORS_ORIGINS,
    ENABLE_API_DOCS,
    HOST,
    ensure_directories,
)
from app.database.chroma import close_chromadb, init_chromadb
from app.database.session import async_session, close_database, init_database
from app.middleware import RequestIDMiddleware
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
    layout,
    memory,
    persona,
    reading,
    regulations,
    space,
    special_collection,
    sync_admin,
)
from app.utils.deployment import assert_safe_bind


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


async def _warm_books_fts() -> None:
    """启动后后台重建馆藏 FTS 索引；失败时搜索自动回退两段扫描。"""
    from app.services.book_search_service import rebuild_fts_index

    ready = await asyncio.to_thread(rebuild_fts_index)
    logger.info("Books FTS ready=%s", ready)


async def _warm_runtime() -> None:
    """在后台预热嵌入模型、对话运行时与 checkpoint。

    这些操作都会触发重量级 import 或模型加载。放在启动完成之后执行，
    不阻塞健康检查与静态页面；失败只记日志，离线机器仍可正常浏览。
    """
    try:
        from app.services.embedding_service import EmbeddingService

        await asyncio.to_thread(EmbeddingService.warm_up)
    except Exception:
        logger.warning("嵌入模型预热未完成；首次检索会承担加载耗时", exc_info=True)

    try:

        def _import_chat_runtime() -> None:
            # 这些 import 在首次对话时本来会阻塞事件循环约 1.5 秒，放到线程里预热。
            from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver  # noqa: F401

            from app.services.llm_factory import LLMService

            LLMService.get_instance()

        await asyncio.to_thread(_import_chat_runtime)
        from app.services.agent_service import AgentService

        await AgentService.initialize()
    except Exception:
        logger.warning("对话运行时预热未完成；首条消息仍会按需初始化", exc_info=True)


def track_background_task(coro) -> asyncio.Task:
    """登记一个后台协程，进程关闭时会被取消；返回任务便于调用方挂完成回调。"""
    task = asyncio.create_task(coro)

    def _log_task_result(done: asyncio.Task) -> None:
        _background_tasks.discard(done)
        # 各协程内部通常已自捕异常；这里是兜底，防止新增协程忘了 try
        # 时异常只在 GC 时打一句 "Task exception was never retrieved"。
        if done.cancelled():
            return
        exc = done.exception()
        if exc is not None:
            logger.error("background task failed: %r", exc, exc_info=exc)

    _background_tasks.add(task)
    task.add_done_callback(_log_task_result)
    return task


@asynccontextmanager
async def lifespan(app: FastAPI):
    assert_safe_bind(HOST, ALLOW_INSECURE_DEPLOYMENT)
    if not ENABLE_API_DOCS:
        logger.info("API docs disabled; set ENABLE_API_DOCS=true for local demo")
    logger.warning("演示安全边界：默认管理员口令仅限本机/内网；当前未启用 TLS")

    ensure_directories()
    # 长任务注册表只有内存状态，上一次进程留下的 pending/running 都已经是死的：
    # 启动时统一标成 interrupted，否则面板永远显示“运行中”，同一 key 的下一次
    # 触发会一直 409。
    from app.services.task_service import mark_interrupted as mark_tasks_interrupted

    await asyncio.to_thread(mark_tasks_interrupted)
    # 数据库迁移与 Chroma 初始化互不依赖，并行执行以缩短健康检查前的等待。
    await asyncio.gather(init_database(), asyncio.to_thread(init_chromadb))

    # 上一进程遗留的 PDF `processing` 行不会再有后台任务推进，启动时收尾。
    recovered_pdfs = await knowledge.recover_stale_pdf_entries()
    if recovered_pdfs:
        logger.info("Marked %d stale PDF entries as failed", recovered_pdfs)

    from app.services.sync_admin_service import mark_interrupted_runs

    async with async_session() as session:
        await mark_interrupted_runs(session)

    from app.services.agent_service import AgentService
    from app.services.llm_factory import provider_label
    from app.services.reranker_service import RerankerService
    from app.tools.registry import ToolRegistry

    ToolRegistry.initialize_defaults()

    logger.info("Chat provider: %s", provider_label())

    # 在后台启动重排模型的下载/加载。就绪之前重排降级为按分数排序，
    # 而且它永远不阻塞请求。
    RerankerService.warm_up_async()
    # 嵌入模型与对话运行时的 import 会拉起 torch / LangChain。
    # 放到后台线程里预热，避免首条检索或首条对话承担冷导入；不阻塞启动。
    track_background_task(_warm_runtime())

    from app.config import BOOK_SEARCH_FTS_ENABLED, ONLINE_DATA_ENABLED

    if BOOK_SEARCH_FTS_ENABLED:
        track_background_task(_warm_books_fts())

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


app = FastAPI(
    title="AI Library System",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs" if ENABLE_API_DOCS else None,
    redoc_url="/redoc" if ENABLE_API_DOCS else None,
    openapi_url="/openapi.json" if ENABLE_API_DOCS else None,
)

app.add_middleware(RequestIDMiddleware)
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
app.include_router(layout.router)
app.include_router(analysis.router)
app.include_router(activities.router)
app.include_router(latest_news.router)
app.include_router(reading.router)
app.include_router(sync_admin.router)


@app.get("/")
async def root():
    return {"service": "AI Library System", "version": "0.1.0"}
