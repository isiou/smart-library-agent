"""同步配置、运行记录、任务触发与仪表盘聚合"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import config
from app.database.models import (
    Activity,
    CatalogHighlight,
    KnowledgeEntry,
    LatestNews,
    LatestNewsSyncRun,
    ReadingArticle,
    Regulation,
    SyncRun,
    SyncSetting,
)
from app.utils.datetimes import as_local_iso, normalize_local_naive, now_local_naive


logger = logging.getLogger(__name__)

TASKS = (
    {
        "key": "latest_news",
        "label": "官网最新消息",
        "description": "同步新闻、通知公告与讲座预告，并对新消息做公开性审核",
        "editable": True,
    },
    {
        "key": "catalog_highlights",
        "label": "热门榜与官网书单",
        "description": "同步 OPAC 热门借阅、评分、收藏与图书馆官网书单快照",
        "editable": True,
    },
    {
        "key": "official_content",
        "label": "官网内容",
        "description": "同步服务指南、读者规章与阅读活动档案，写入知识库、规章与阅读档案",
        "editable": True,
    },
)
TASK_BY_KEY = {item["key"]: item for item in TASKS}
TASK_KEYS = set(TASK_BY_KEY) | {"wechat"}
EDITABLE_TASKS = {item["key"] for item in TASKS}

# 关闭任务用短轮询等待面板重新启用，启用后按配置间隔执行
DISABLED_POLL_SECONDS = 60

# 两张运行记录表的保留行数上限，启动时裁剪一次防止无界增长
_MAX_SYNC_RUN_ROWS = 1000

# 触发请求先占用任务名，避免面板连点重复排程
_starting: set[str] = set()


class SyncDisabledError(RuntimeError):
    """在线数据模式关闭时触发同步的拒绝异常"""


class SyncBusyError(RuntimeError):
    """同一任务已有运行中记录时的冲突异常"""


def _duration(started_at: datetime | None, finished_at: datetime | None) -> float | None:
    """duration信息"""
    if not started_at or not finished_at:
        return None
    return round(max((finished_at - started_at).total_seconds(), 0), 1)


def _next_run_at(value: str | None, hours: float) -> str | None:
    """next运行信息"""
    if not value:
        return None
    parsed = normalize_local_naive(datetime.fromisoformat(value.replace("Z", "+00:00")))
    return as_local_iso(parsed + timedelta(hours=hours))


def _env_setting(task: str) -> dict:
    """环境setting信息

    Args:
        task: 文本结果

    Returns:
        字典结果

    Raises:
        ValueError: 异常情形
    """
    if task == "latest_news":
        return {
            "enabled": config.LATEST_NEWS_SYNC_ENABLED,
            "interval_hours": config.LATEST_NEWS_SYNC_INTERVAL_HOURS,
            "months": None,
        }
    if task == "catalog_highlights":
        return {
            "enabled": config.CATALOG_HIGHLIGHTS_SYNC_ENABLED,
            "interval_hours": config.CATALOG_HIGHLIGHTS_SYNC_INTERVAL_HOURS,
            "months": None,
        }
    if task == "official_content":
        return {
            "enabled": config.OFFICIAL_CONTENT_SYNC_ENABLED,
            "interval_hours": config.OFFICIAL_CONTENT_SYNC_INTERVAL_HOURS,
            "months": config.OFFICIAL_CONTENT_MONTHS,
        }
    if task == "wechat":
        return {
            "enabled": config.WECHAT_SYNC_PROVIDER not in {"none", "off", "disabled"},
            "interval_hours": 0.0,
            "months": None,
        }
    raise ValueError(f"unknown sync task: {task}")


async def get_task_setting(session: AsyncSession, task: str) -> dict:
    """返回数据库覆盖值；没有覆盖时回退环境变量

    Args:
        session: 会话参数
        task: 文本结果

    Returns:
        字典结果

    Raises:
        ValueError: 异常情形
    """
    meta = TASK_BY_KEY.get(task) or (
        {
            "key": "wechat",
            "label": "公众号活动同步",
            "description": "",
            "editable": False,
        }
        if task == "wechat"
        else None
    )
    if meta is None:
        raise ValueError(f"unknown sync task: {task}")
    default = _env_setting(task)
    row = await session.scalar(select(SyncSetting).where(SyncSetting.task == task))
    if row is None:
        return {
            **meta,
            **default,
            "config_source": "env",
            "active": bool(default["enabled"] and config.ONLINE_DATA_ENABLED),
        }
    return {
        **meta,
        "enabled": bool(row.enabled),
        "interval_hours": float(row.interval_hours),
        "months": row.months if task == "official_content" else None,
        "config_source": "database",
        "active": bool(row.enabled and config.ONLINE_DATA_ENABLED),
    }


async def get_loop_setting(session_factory, task: str) -> dict:
    """后台循环用：数据库异常时退回环境变量，避免一轮读取失败停掉同步

    Args:
        session_factory: 参数值
        task: 文本结果

    Returns:
        字典结果
    """
    try:
        async with session_factory() as session:
            return await get_task_setting(session, task)
    except Exception:
        logger.exception("读取同步配置失败，任务 %s 回退环境变量", task)
        default = _env_setting(task)
        return {
            **TASK_BY_KEY.get(task, {"key": task}),
            **default,
            "config_source": "env",
        }


async def save_settings(session: AsyncSession, updates: list[dict], username: str) -> None:
    """把面板提交的配置写入数据库；只允许三个可编辑任务

    Args:
        session: 会话参数
        updates: 参数值
        username: 文本结果

    Raises:
        ValueError: 异常情形
    """
    for item in updates:
        task = item["task"]
        if task not in EDITABLE_TASKS:
            raise ValueError(f"task {task} is not editable")
        months = item.get("months")
        if task != "official_content":
            months = None
        elif months is None:
            months = (await get_task_setting(session, task))["months"] or config.OFFICIAL_CONTENT_MONTHS
        row = await session.scalar(select(SyncSetting).where(SyncSetting.task == task))
        if row is None:
            row = SyncSetting(task=task)
            session.add(row)
        row.enabled = bool(item["enabled"])
        row.interval_hours = float(item["interval_hours"])
        row.months = months
        row.updated_by = username[:100]
    await session.commit()


async def record_run_start(session_factory, task: str, trigger: str) -> int:
    """创建一条 running 运行记录并返回其 id

    Args:
        session_factory: 会话工厂
        task: 任务名
        trigger: 触发方式

    Returns:
        整数结果
    """
    async with session_factory() as session:
        run = SyncRun(
            task=task,
            trigger=trigger,
            status="running",
            started_at=now_local_naive(),
        )
        session.add(run)
        await session.commit()
        await session.refresh(run)
        return run.id


async def record_run_finish(
    session_factory,
    run_id: int,
    status: str,
    summary: dict,
    error: str | None = None,
) -> None:
    """回写运行记录的终态、摘要与错误

    Args:
        session_factory: 会话工厂
        run_id: 运行记录 ID
        status: 状态值
        summary: 摘要字典
        error: 错误信息
    """
    async with session_factory() as session:
        run = await session.get(SyncRun, run_id)
        if run is None:
            return
        run.status = status
        run.summary = summary or {}
        run.error = (error or "")[:2000] or None
        run.finished_at = now_local_naive()
        await session.commit()


async def execute_recorded(session_factory, task: str, trigger: str, work) -> int | None:
    """执行一次同步并记录结果，工作函数返回 `(status, summary)`

    Args:
        session_factory: 会话工厂
        task: 任务名
        trigger: 触发方式
        work: 同步工作函数

    Returns:
        处理结果
    """
    try:
        run_id = await record_run_start(session_factory, task, trigger)
    except Exception:
        logger.exception("无法创建同步运行记录：%s", task)
        run_id = None
    try:
        status, summary = await work()
    except asyncio.CancelledError:
        if run_id is not None:
            await record_run_finish(session_factory, run_id, "failed", {}, "任务已取消")
        raise
    except Exception as exc:
        if run_id is not None:
            await record_run_finish(session_factory, run_id, "failed", {}, str(exc))
        raise
    if run_id is not None:
        await record_run_finish(session_factory, run_id, status, summary)
    return run_id


async def configurable_sync_loop(
    session_factory,
    task: str,
    work: Callable[[dict], Awaitable[object]],
    *,
    record: bool = True,
    log: logging.Logger | None = None,
) -> None:
    """后台同步循环统一壳，读配置、按需执行、记异常并按配置睡眠

    Args:
        session_factory: 会话工厂
        task: 同步任务 key
        work: 执行回调，接收本轮配置
        record: 为 True 时壳写 sync_runs 且 work 返回 (status, summary)，为 False 时 work 自行落记录
        log: 日志器，缺省使用本模块 logger

    Raises:
        ValueError: 异常情形
    """
    if task not in TASK_KEYS:
        raise ValueError(f"unknown sync task: {task}")
    loop_logger = log or logger
    while True:
        setting = await get_loop_setting(session_factory, task)
        try:
            if setting["enabled"]:
                if record:
                    # 用默认参数绑定本轮 setting，避免闭包按引用捕获
                    await execute_recorded(session_factory, task, "scheduled", lambda s=setting: work(s))
                else:
                    await work(setting)
        except asyncio.CancelledError:
            raise
        except Exception:
            loop_logger.exception("Scheduled %s sync failed", task)
        seconds = setting["interval_hours"] * 3600 if setting["enabled"] else DISABLED_POLL_SECONDS
        await asyncio.sleep(max(seconds, DISABLED_POLL_SECONDS))


async def prune_run_history(session: AsyncSession, keep: int | None = None) -> int:
    """裁剪两张运行记录表，各保留最新 keep 条并返回删除行数

    Args:
        session: 会话参数
        keep: 参数值

    Returns:
        整数结果
    """
    if keep is None:
        keep = _MAX_SYNC_RUN_ROWS
    removed = 0
    for table in (SyncRun.__table__, LatestNewsSyncRun.__table__):
        newest = select(table.c.id).order_by(table.c.id.desc()).limit(keep)
        result = await session.execute(delete(table).where(table.c.id.not_in(newest)))
        removed += result.rowcount or 0
    await session.commit()
    return removed


async def mark_interrupted_runs(session: AsyncSession) -> int:
    """将进程重启遗留的 running 记录标为失败并裁剪运行历史

    Args:
        session: 会话参数

    Returns:
        整数结果
    """
    now = now_local_naive()
    generic = await session.execute(
        update(SyncRun)
        .where(SyncRun.status == "running")
        .values(status="failed", finished_at=now, error="进程重启时任务未完成")
    )
    await session.execute(
        update(LatestNewsSyncRun)
        .where(LatestNewsSyncRun.status == "running")
        .values(status="failed", finished_at=now, error="进程重启时任务未完成")
    )
    await session.commit()
    # 历史裁剪失败只告警，不阻挡启动
    try:
        removed = await prune_run_history(session)
    except Exception:
        logger.warning("同步运行记录裁剪失败；本轮跳过（DB-13）", exc_info=True)
    else:
        if removed:
            logger.info("已清理 %d 条旧同步记录", removed)
    return generic.rowcount or 0


def _normalise_latest(row: LatestNewsSyncRun) -> dict:
    """normaliselatest信息

    Args:
        row: 行参数

    Returns:
        字典结果
    """
    status = {
        "completed": "success",
        "running": "running",
        "failed": "failed",
        "partial": "partial",
    }.get(row.status, row.status)
    summary = {
        "fetched": row.fetched or 0,
        "added": row.added or 0,
        "published": row.published or 0,
        "rejected": row.rejected or 0,
        "pending": row.pending or 0,
    }
    summary_text = (
        f"抓取 {summary['fetched']} · 新增 {summary['added']} · "
        f"发布 {summary['published']} · 待审 {summary['pending']}"
    )
    return {
        "id": row.id,
        "task": "latest_news",
        "trigger": row.trigger,
        "status": status,
        "started_at": as_local_iso(row.started_at),
        "finished_at": as_local_iso(row.finished_at),
        "duration_seconds": _duration(row.started_at, row.finished_at),
        "summary": summary,
        "summary_text": summary_text,
        "error": row.error,
    }


def _summary_text(task: str, summary: dict) -> str:
    """摘要文本信息

    Args:
        task: 文本结果
        summary: 字典结果

    Returns:
        文本结果
    """
    if task == "catalog_highlights":
        return (
            f"{summary.get('groups', 0)} 组 · 成功 {summary.get('ok', 0)} · "
            f"失败 {summary.get('failed', 0)} · 条目 {summary.get('items', 0)}"
        )
    if task == "official_content":
        labels = (("guides", "知识"), ("regulations", "规章"), ("reading", "阅读"))
        parts = []
        for key, label in labels:
            item = summary.get(key) or {}
            text = f"{label} +{item.get('created', 0)}/更新 {item.get('updated', 0)}"
            if item.get("failed"):
                text += f"/失败 {item['failed']}"
            parts.append(text)
        return " · ".join(parts)
    if task == "wechat":
        return (
            f"导入 {summary.get('imported', 0)} · 跳过 {summary.get('skipped', 0)} · "
            f"失败 {summary.get('failed', 0)}"
        )
    return ""


def _normalise_generic(row: SyncRun) -> dict:
    """normalisegeneric信息

    Args:
        row: 行参数

    Returns:
        字典结果
    """
    summary = dict(row.summary or {})
    return {
        "id": row.id,
        "task": row.task,
        "trigger": row.trigger,
        "status": row.status,
        "started_at": as_local_iso(row.started_at),
        "finished_at": as_local_iso(row.finished_at),
        "duration_seconds": _duration(row.started_at, row.finished_at),
        "summary": summary,
        "summary_text": _summary_text(row.task, summary),
        "error": row.error,
    }


async def latest_run(session: AsyncSession, task: str) -> dict | None:
    """读取任务最新运行记录并归一为面板形状

    Args:
        session: 会话参数
        task: 文本结果

    Returns:
        处理结果
    """
    if task == "latest_news":
        row = await session.scalar(select(LatestNewsSyncRun).order_by(LatestNewsSyncRun.id.desc()).limit(1))
        return _normalise_latest(row) if row else None
    row = await session.scalar(
        select(SyncRun).where(SyncRun.task == task).order_by(SyncRun.id.desc()).limit(1)
    )
    return _normalise_generic(row) if row else None


async def list_runs(session: AsyncSession, limit: int = 40) -> list[dict]:
    """合并两张表的运行记录并按时间倒序返回

    Args:
        session: 会话参数
        limit: 整数结果

    Returns:
        处理结果
    """
    generic = list(
        (await session.execute(select(SyncRun).order_by(SyncRun.id.desc()).limit(limit))).scalars()
    )
    latest = list(
        (
            await session.execute(
                select(LatestNewsSyncRun).order_by(LatestNewsSyncRun.id.desc()).limit(limit)
            )
        ).scalars()
    )
    runs = [_normalise_generic(row) for row in generic]
    runs.extend(_normalise_latest(row) for row in latest)
    runs.sort(key=lambda item: item["started_at"] or "", reverse=True)
    return runs[:limit]


async def _content_counts(session: AsyncSession) -> dict:
    """聚合仪表盘所需的内容总量与官网来源计数"""
    knowledge_total = await session.scalar(select(func.count()).select_from(KnowledgeEntry)) or 0
    knowledge_official = (
        await session.scalar(
            select(func.count()).select_from(KnowledgeEntry).where(KnowledgeEntry.source == "图书馆官网")
        )
        or 0
    )
    regulations_total = await session.scalar(select(func.count()).select_from(Regulation)) or 0
    regulations_official = (
        await session.scalar(
            select(func.count()).select_from(Regulation).where(Regulation.source_url.is_not(None))
        )
        or 0
    )
    reading_total = await session.scalar(select(func.count()).select_from(ReadingArticle)) or 0
    reading_official = (
        await session.scalar(
            select(func.count()).select_from(ReadingArticle).where(ReadingArticle.is_external.is_(False))
        )
        or 0
    )
    reading_external = (
        await session.scalar(
            select(func.count()).select_from(ReadingArticle).where(ReadingArticle.is_external.is_(True))
        )
        or 0
    )
    reading_projects = (
        await session.scalar(select(func.count(func.distinct(ReadingArticle.project_key)))) or 0
    )
    latest_total = await session.scalar(select(func.count()).select_from(LatestNews)) or 0
    latest_published = (
        await session.scalar(
            select(func.count()).select_from(LatestNews).where(LatestNews.status == "published")
        )
        or 0
    )
    latest_pending = (
        await session.scalar(
            select(func.count()).select_from(LatestNews).where(LatestNews.status == "pending")
        )
        or 0
    )
    highlight_pairs = select(CatalogHighlight.source, CatalogHighlight.kind).distinct().subquery()
    highlights_groups = await session.scalar(select(func.count()).select_from(highlight_pairs)) or 0
    highlights_items = await session.scalar(select(func.count()).select_from(CatalogHighlight)) or 0
    activities_total = await session.scalar(select(func.count()).select_from(Activity)) or 0
    activities_draft = (
        await session.scalar(select(func.count()).select_from(Activity).where(Activity.status == "draft"))
        or 0
    )
    return {
        "knowledge_total": knowledge_total,
        "knowledge_official": knowledge_official,
        "regulations_total": regulations_total,
        "regulations_official": regulations_official,
        "reading_total": reading_total,
        "reading_official": reading_official,
        "reading_external": reading_external,
        "reading_projects": reading_projects,
        "latest_news_total": latest_total,
        "latest_news_published": latest_published,
        "latest_news_pending": latest_pending,
        "highlights_groups": highlights_groups,
        "highlights_items": highlights_items,
        "activities_total": activities_total,
        "activities_draft": activities_draft,
    }


async def _is_running(session: AsyncSession, task: str) -> bool:
    """只查运行记录，进程内占位由 `trigger_task` 单独判断"""
    # latest_news 用独立表，两分支均查 6 小时内最新的 running 记录
    if task == "latest_news":
        model, filters = LatestNewsSyncRun, []
    else:
        model, filters = SyncRun, [SyncRun.task == task]
    stale_before = now_local_naive() - timedelta(hours=6)
    row = await session.scalar(
        select(model)
        .where(model.status == "running", model.started_at >= stale_before, *filters)
        .order_by(model.id.desc())
        .limit(1)
    )
    return row is not None


async def dashboard(session: AsyncSession) -> dict:
    """聚合同步面板的配置、运行记录与内容计数

    Args:
        session: 会话参数

    Returns:
        字典结果
    """
    from app.services.wechat import provider_status

    tasks = []
    for meta in TASKS:
        setting = await get_task_setting(session, meta["key"])
        run = await latest_run(session, meta["key"])
        tasks.append(
            {
                **meta,
                "enabled": setting["enabled"],
                "active": setting["active"],
                "interval_hours": setting["interval_hours"],
                "months": setting["months"],
                "config_source": setting["config_source"],
                "last_run": run,
                "next_run_at": (
                    _next_run_at(run["finished_at"] if run else None, setting["interval_hours"])
                    if setting["active"]
                    else None
                ),
                "running": meta["key"] in _starting or await _is_running(session, meta["key"]),
            }
        )
    wechat_status = provider_status()
    wechat = {
        "provider": wechat_status["provider"],
        "configured": wechat_status["configured"],
        "hint": wechat_status["hint"],
        "last_run": await latest_run(session, "wechat"),
    }
    return {
        "online_data_mode": config.ONLINE_DATA_MODE,
        "online_data_enabled": config.ONLINE_DATA_ENABLED,
        "tasks": tasks,
        "wechat": wechat,
        "runs": await list_runs(session),
        "content": await _content_counts(session),
    }


async def _run_generic(task: str, run_id: int, user_id: int | None) -> None:
    """执行手动同步任务并回写运行记录"""
    from app.database.session import async_session

    try:
        if task == "catalog_highlights":
            from app.services.catalog_highlight_service import sync_all

            async with async_session() as session:
                results = await sync_all(session)
            summary = {
                "groups": len(results),
                "ok": sum(1 for item in results if item.status == "success"),
                "failed": sum(1 for item in results if item.status != "success"),
                "items": sum(item.item_count for item in results),
            }
            status = "success" if summary["failed"] == 0 else "partial"
        elif task == "official_content":
            from app.services.official_content_service import sync_all

            async with async_session() as session:
                setting = await get_task_setting(session, task)
                summary = await sync_all(session, months=setting["months"] or config.OFFICIAL_CONTENT_MONTHS)
            failed = sum(
                int((summary.get(key) or {}).get("failed", 0)) for key in ("guides", "regulations", "reading")
            )
            status = "success" if failed == 0 else "partial"
        elif task == "wechat":
            from app.database.models import User
            from app.services.activity_service import sync_from_wechat

            async with async_session() as session:
                admin = await session.get(User, user_id) if user_id else None
                result = await sync_from_wechat(session, limit=10, user=admin)
            summary = {
                "imported": len(result.get("imported") or []),
                "skipped": len(result.get("skipped") or []),
                "failed": len(result.get("failed") or []),
            }
            status = "success" if summary["failed"] == 0 else "partial"
        else:
            raise ValueError(f"unsupported sync task: {task}")
        await record_run_finish(async_session, run_id, status, summary)
    except Exception as exc:
        logger.exception("手动同步失败：%s", task)
        await record_run_finish(async_session, run_id, "failed", {}, str(exc))
    finally:
        _starting.discard(task)


async def trigger_task(
    session: AsyncSession,
    task: str,
    *,
    user_id: int | None,
    trigger: str = "manual",
) -> dict:
    """将任务排到后台执行，同一任务已有运行记录时拒绝

    Args:
        session: 会话参数
        task: 文本结果
        user_id: 参数值
        trigger: 文本结果

    Returns:
        字典结果

    Raises:
        ValueError: 异常情形
        SyncDisabledError: 异常情形
        SyncBusyError: 异常情形
    """
    if task not in TASK_KEYS:
        raise ValueError(f"unknown sync task: {task}")
    if not config.ONLINE_DATA_ENABLED:
        raise SyncDisabledError("在线数据模式已关闭，无法触发同步")
    # 占位必须在任何 await 之前，否则并发请求会同时通过检查
    if task in _starting:
        raise SyncBusyError("该同步任务正在运行，请稍后再试")
    _starting.add(task)
    try:
        running = await _is_running(session, task)
    except Exception:
        _starting.discard(task)
        raise
    if running:
        _starting.discard(task)
        raise SyncBusyError("该同步任务正在运行，请稍后再试")

    from app.services.task_tracker import track_background_task

    if task == "latest_news":

        async def _run_latest() -> None:
            """运行latest信息"""
            from app.database.session import async_session
            from app.services.latest_news_service import sync_news

            try:
                await sync_news(async_session, trigger=trigger)
            except Exception:
                logger.exception("手动同步失败：latest_news")
            finally:
                _starting.discard(task)

        try:
            track_background_task(_run_latest())
        except Exception:
            _starting.discard(task)
            raise
        return {"task": task, "status": "scheduled", "run_id": None}

    from app.database.session import async_session

    try:
        run_id = await record_run_start(async_session, task, trigger)
        track_background_task(_run_generic(task, run_id, user_id))
    except Exception:
        _starting.discard(task)
        raise
    return {"task": task, "status": "scheduled", "run_id": run_id}
