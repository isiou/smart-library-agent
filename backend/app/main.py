"""FastAPI 应用装配与生命周期管理"""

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
    speech,
    sync_admin,
)
from app.services.task_tracker import shutdown_background_tasks, track_background_task
from app.utils.deployment import assert_safe_bind


logger = logging.getLogger(__name__)


def _cors_policy(raw: str) -> dict:
    """根据 `CORS_ORIGINS` 生成 CORS 中间件配置"""
    origins = [item.strip() for item in raw.split(",") if item.strip()]
    wildcard = "*" in origins
    if wildcard:
        logger.warning("CORS_ORIGINS 含 * —— 已关闭 allow_credentials")
    return {
        "allow_origins": origins,
        "allow_credentials": not wildcard,
        "allow_methods": ["*"],
        "allow_headers": ["*"],
        # 暴露 Retry-After 响应头以供跨域读取限流等待时间
        "expose_headers": ["Retry-After"],
    }


async def _warm_books_fts() -> None:
    """异步重建馆藏 FTS 全文索引"""
    from app.services.book_search_service import rebuild_fts_index

    ready = await asyncio.to_thread(rebuild_fts_index)
    logger.info("馆藏全文索引就绪状态 %s", ready)


async def _warm_runtime() -> None:
    """后台预热嵌入模型与对话运行时依赖"""
    try:
        from app.services.embedding_service import EmbeddingService

        await asyncio.to_thread(EmbeddingService.warm_up)
    except Exception:
        logger.warning("嵌入模型预热未完成；首次检索会承担加载耗时", exc_info=True)

    try:

        def _import_chat_runtime() -> None:
            # 预导入重量级运行时依赖以减少首次请求阻塞
            """导入chatruntime信息"""
            from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver  # noqa: F401

            from app.services.llm_factory import LLMService

            LLMService.get_instance()

        await asyncio.to_thread(_import_chat_runtime)
        from app.services.agent_service import AgentService

        await AgentService.initialize()
    except Exception:
        logger.warning("对话运行时预热未完成；首条消息仍会按需初始化", exc_info=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期初始化与资源清理

    Args:
        app: FastAPI 应用实例
    """
    assert_safe_bind(HOST, ALLOW_INSECURE_DEPLOYMENT)
    if not ENABLE_API_DOCS:
        logger.info("API 文档已关闭，本地演示可设置 ENABLE_API_DOCS=true")
    logger.warning("演示安全边界：默认管理员口令仅限本机/内网；当前未启用 TLS")

    ensure_directories()
    # 标记遗留未完成的后台长任务为中断状态
    from app.services.task_service import mark_interrupted as mark_tasks_interrupted

    await asyncio.to_thread(mark_tasks_interrupted)
    # 并行初始化关系数据库迁移与向量库集合
    await asyncio.gather(init_database(), asyncio.to_thread(init_chromadb))

    # 清理遗留处于 processing 状态的 PDF 条目
    recovered_pdfs = await knowledge.recover_stale_pdf_entries()
    if recovered_pdfs:
        logger.info("已将 %d 条过期 PDF 条目标记为失败", recovered_pdfs)

    from app.services.sync_admin_service import mark_interrupted_runs

    async with async_session() as session:
        await mark_interrupted_runs(session)

    from app.services.agent_service import AgentService
    from app.services.llm_factory import provider_label
    from app.services.reranker_service import RerankerService
    from app.tools.registry import ToolRegistry

    ToolRegistry.initialize_defaults()

    logger.info("对话模型提供方 %s", provider_label())

    # 异步预加载本地重排模型与对话运行时
    RerankerService.warm_up_async()
    track_background_task(_warm_runtime())

    from app.config import BOOK_SEARCH_FTS_ENABLED, ONLINE_DATA_ENABLED

    if BOOK_SEARCH_FTS_ENABLED:
        track_background_task(_warm_books_fts())

    # 联网模式下启动官网内容与书单周期同步任务
    if ONLINE_DATA_ENABLED:
        from app.services.catalog_highlight_service import (
            sync_loop as catalog_sync_loop,
        )
        from app.services.latest_news_service import hourly_sync_loop
        from app.services.official_content_service import (
            sync_loop as official_sync_loop,
        )

        track_background_task(hourly_sync_loop(async_session))
        track_background_task(catalog_sync_loop(async_session))
        track_background_task(official_sync_loop(async_session))

    yield

    # 取消运行中的后台协程
    await shutdown_background_tasks()

    # 释放检查点连接、向量库句柄与数据库连接池
    await AgentService.shutdown()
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
app.include_router(speech.router)


@app.get("/")
async def root():
    """返回服务名与版本，供探活

    Returns:
        处理结果
    """
    return {"service": "AI Library System", "version": "0.1.0"}
