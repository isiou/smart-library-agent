"""索引管理：三类 Chroma 集合的状态、重建任务与孤儿向量清理。

索引管理是唯一允许跨知识库 / 规章 / 特藏统一操作的地方。业务端点仍然负责
单条与单集合的重建；这里补的是管理员需要的全局视图和破坏性操作。

三条约束：

1. 单集合重建沿用 `replace_entry_vectors` 的「先嵌入、后替换」语义，不先清空；
2. 「重建全部」才按用户要求先清空目标集合，再由后台任务逐项重建；
3. 状态里的归档特藏向量是合法保留项，清理孤儿时不能按「不在公开列表」误删。
"""

from __future__ import annotations

import asyncio
import copy
import logging
import time
import uuid
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.chroma import get_chroma_client, get_or_create_collection
from app.database.models import KnowledgeEntry, Regulation, SpecialCollectionItem
from app.database.session import async_session
from app.services import special_collection_service as scs
from app.services.knowledge_vector_service import vectorize_entry
from app.services.rag_service import RAGService
from app.utils.datetimes import now_local_iso
from app.utils.executors import run_rag


logger = logging.getLogger(__name__)

KNOWLEDGE = "knowledge_entries"
REGULATIONS = "regulations"
SPECIAL = "special_collections"

INDEX_DEFINITIONS: dict[str, dict[str, str]] = {
    KNOWLEDGE: {
        "label": "知识库",
        "description": "通用资料、常见问题、图书馆公告与规章制度文本",
    },
    REGULATIONS: {
        "label": "规章制度",
        "description": "借阅规则、行为规范与服务指南",
    },
    SPECIAL: {
        "label": "特藏数字人文",
        "description": "地方文献、红树学人档案与语言文化资料",
    },
}
COLLECTION_KEYS = tuple(INDEX_DEFINITIONS)

# 任务只保存在进程内：本项目本来就是单进程（SQLite 单写者 + 嵌入式 Chroma）。
# 进程重启后历史任务消失，但索引本身已经落盘；状态页会重新扫描真实集合。
_JOBS: dict[str, dict[str, Any]] = {}
_ACTIVE_JOB_ID: str | None = None
_JOB_LIMIT = 20
# 状态页会全量读取 Chroma 元数据；空闲时 30 秒复用，任务运行时绕过缓存。
_STATUS_CACHE_TTL_SECONDS = 30.0
_status_cache: tuple[float, dict] | None = None
_status_cache_lock = asyncio.Lock()


def _invalidate_status_cache() -> None:
    global _status_cache
    _status_cache = None


class IndexJobBusyError(RuntimeError):
    """同一时间只允许一个索引任务，避免两个任务互相删除对方刚写入的向量。"""


def _now_iso() -> str:
    return now_local_iso()


def _safe_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _vector_scan(
    collection_name: str,
    *,
    valid_ids: set[int],
    expected_ids: set[int],
    public_ids: set[int] | None = None,
) -> dict[str, Any]:
    """同步扫描一个 Chroma 集合；调用方负责放到工作线程。

    `valid_ids` 是数据库里仍存在的行（特藏包含归档行），`expected_ids` 是 SQL
    标记为已索引的行。孤儿只按「数据库里没有这一行」判断，不能把归档误删。
    """
    collection = get_or_create_collection(collection_name)
    data = collection.get(include=["metadatas"])
    ids = data.get("ids") or []
    metadatas = data.get("metadatas") or []
    vector_entry_ids: set[int] = set()
    orphan_ids: list[str] = []
    orphan_entry_values: list[str] = []
    public_vectors = 0
    archived_vectors = 0

    for vector_id, metadata in zip(ids, metadatas, strict=False):
        entry_id = _safe_int((metadata or {}).get("entry_id"))
        if entry_id is None or entry_id not in valid_ids:
            orphan_ids.append(str(vector_id))
            if len(orphan_entry_values) < 10:
                orphan_entry_values.append(str((metadata or {}).get("entry_id", "（无）")))
            continue
        vector_entry_ids.add(entry_id)
        if public_ids is not None:
            if entry_id in public_ids:
                public_vectors += 1
            else:
                archived_vectors += 1

    missing_ids = sorted(expected_ids - vector_entry_ids)
    return {
        "vector_count": len(ids),
        "vector_entries": len(vector_entry_ids),
        "orphan_vectors": len(orphan_ids),
        "orphan_ids": orphan_ids,
        "orphan_entry_sample": orphan_entry_values,
        "missing_entries": len(missing_ids),
        "missing_entry_sample": missing_ids[:10],
        "public_vectors": public_vectors if public_ids is not None else None,
        "archived_vectors": archived_vectors if public_ids is not None else None,
    }


def _delete_vector_ids(collection_name: str, ids: list[str], *, chunk_size: int = 500) -> int:
    if not ids:
        return 0
    collection = get_or_create_collection(collection_name)
    deleted = 0
    for start in range(0, len(ids), chunk_size):
        chunk = ids[start : start + chunk_size]
        collection.delete(ids=chunk)
        deleted += len(chunk)
    return deleted


def _purge_collection(collection_name: str) -> int:
    """清空集合。

    优先删除并重建 Chroma collection：逐条 `delete(ids=…)` 在大量向量后可能留下
    无法继续写 metadata 的 compaction 状态（重建知识库时实测会让后续 2 条写入
    持续报 `Failed to apply logs to the metadata segment`）。数据库行不受影响，
    重建 collection 是索引管理里唯一能修复该状态的动作。
    """
    collection = get_or_create_collection(collection_name)
    before = collection.count()
    client = get_chroma_client()
    try:
        client.delete_collection(collection_name)
    except Exception:
        # 集合可能本来就不存在；继续用重建后的集合计数确认。
        logger.info("Chroma collection %s 删除失败，尝试逐条清空", collection_name)
        collection = get_or_create_collection(collection_name)
        data = collection.get(include=["metadatas"])
        _delete_vector_ids(collection_name, [str(v) for v in (data.get("ids") or [])])
        return before
    get_or_create_collection(collection_name)
    return before


def _health(total: int, indexed: int, indexable: int, missing: int, orphan: int) -> tuple[str, str]:
    if total == 0:
        return "empty", "暂无数据"
    if missing or orphan:
        return "attention", "需要处理"
    if indexed < indexable:
        return "incomplete", "索引不完整"
    return "healthy", "正常"


async def _sql_snapshot(session: AsyncSession, key: str) -> dict[str, Any]:
    if key == KNOWLEDGE:
        total = (await session.execute(select(func.count(KnowledgeEntry.id)))).scalar() or 0
        indexed = (
            await session.execute(
                select(func.count(KnowledgeEntry.id)).where(KnowledgeEntry.is_vectorized.is_(True))
            )
        ).scalar() or 0
        empty = (
            await session.execute(
                select(func.count(KnowledgeEntry.id)).where(
                    func.length(func.trim(KnowledgeEntry.content)) == 0
                )
            )
        ).scalar() or 0
        rows = (await session.execute(select(KnowledgeEntry.id, KnowledgeEntry.is_vectorized))).all()
        public_ids = None
        public_indexed = None
        archived = None
        indexable = max(total - empty, 0)
    elif key == REGULATIONS:
        total = (await session.execute(select(func.count(Regulation.id)))).scalar() or 0
        indexed = (
            await session.execute(select(func.count(Regulation.id)).where(Regulation.is_vectorized.is_(True)))
        ).scalar() or 0
        empty = (
            await session.execute(
                select(func.count(Regulation.id)).where(func.length(func.trim(Regulation.content)) == 0)
            )
        ).scalar() or 0
        rows = (await session.execute(select(Regulation.id, Regulation.is_vectorized))).all()
        public_ids = None
        public_indexed = None
        archived = None
        indexable = max(total - empty, 0)
    else:
        total = (await session.execute(select(func.count(SpecialCollectionItem.id)))).scalar() or 0
        indexed = (
            await session.execute(
                select(func.count(SpecialCollectionItem.id)).where(
                    SpecialCollectionItem.is_vectorized.is_(True)
                )
            )
        ).scalar() or 0
        empty = 0
        rows = (
            await session.execute(
                select(
                    SpecialCollectionItem.id,
                    SpecialCollectionItem.status,
                    SpecialCollectionItem.is_vectorized,
                )
            )
        ).all()
        public_ids = {int(row.id) for row in rows if (row.status or "").lower() != scs.ARCHIVED_STATUS}
        public_indexed = sum(1 for row in rows if int(row.id) in public_ids and bool(row.is_vectorized))
        archived = total - len(public_ids)
        indexable = total

    valid_ids = {int(row[0]) for row in rows}
    expected_ids = {int(row[0]) for row in rows if (row[2] if key == SPECIAL else row[1])}
    return {
        "total": total,
        "indexed": indexed,
        "unindexed": max(total - indexed, 0),
        "indexable": indexable,
        "empty_entries": empty,
        "public": len(public_ids) if public_ids is not None else None,
        "public_indexed": public_indexed,
        "archived": archived,
        "valid_ids": valid_ids,
        "expected_ids": expected_ids,
        "public_ids": public_ids,
    }


async def collect_status(session: AsyncSession) -> dict[str, Any]:
    """扫描 SQLite 与 Chroma，返回统一索引状态与最近任务。

    空闲时复用 30 秒缓存；索引任务运行期间跳过缓存，进度与完成状态必须实时。
    """
    global _status_cache
    if _ACTIVE_JOB_ID:
        return await _collect_status_uncached(session)

    now = time.monotonic()
    if _status_cache is not None and now - _status_cache[0] < _STATUS_CACHE_TTL_SECONDS:
        return copy.deepcopy(_status_cache[1])

    async with _status_cache_lock:
        now = time.monotonic()
        if _status_cache is not None and now - _status_cache[0] < _STATUS_CACHE_TTL_SECONDS:
            return copy.deepcopy(_status_cache[1])
        result = await _collect_status_uncached(session)
        _status_cache = (time.monotonic(), result)
        return copy.deepcopy(result)


async def _collect_status_uncached(session: AsyncSession) -> dict[str, Any]:
    """实际执行 SQLite + Chroma 扫描，不读缓存。"""
    collections: list[dict[str, Any]] = []
    summary = {
        "total": 0,
        "indexed": 0,
        "unindexed": 0,
        "vectors": 0,
        "orphan_vectors": 0,
        "missing_entries": 0,
    }

    for key in COLLECTION_KEYS:
        meta = INDEX_DEFINITIONS[key]
        sql = await _sql_snapshot(session, key)
        scan_error = None
        try:
            vectors = await run_rag(
                _vector_scan,
                key,
                valid_ids=sql["valid_ids"],
                expected_ids=sql["expected_ids"],
                public_ids=sql["public_ids"],
            )
        except Exception as exc:
            # 集合损坏时状态页仍要能打开，否则管理员连重建入口都看不到。
            logger.exception("Index status scan failed for %s", key)
            scan_error = str(exc)[:300]
            vectors = {
                "vector_count": 0,
                "vector_entries": 0,
                "orphan_vectors": 0,
                "orphan_entry_sample": [],
                "missing_entries": 0,
                "missing_entry_sample": [],
                "public_vectors": 0 if sql["public_ids"] is not None else None,
                "archived_vectors": 0 if sql["public_ids"] is not None else None,
            }
            health, health_label = "error", "扫描失败"
        else:
            health, health_label = _health(
                sql["total"],
                sql["indexed"],
                sql["indexable"],
                vectors["missing_entries"],
                vectors["orphan_vectors"],
            )
        note = ""
        if scan_error:
            note = f"索引集合读取失败：{scan_error}"
        elif key == SPECIAL:
            # 公开/归档拆分已经在卡片右侧给出，不再重复一行说明。
            note = ""
        elif vectors["missing_entries"]:
            note = ""

        collections.append(
            {
                "key": key,
                "label": meta["label"],
                "description": meta["description"],
                "total": sql["total"],
                "indexed": sql["indexed"],
                "unindexed": sql["unindexed"],
                "indexable": sql["indexable"],
                "empty_entries": sql["empty_entries"],
                "public": sql["public"],
                "public_indexed": sql["public_indexed"],
                "archived": sql["archived"],
                "vector_count": vectors["vector_count"],
                "vector_entries": vectors["vector_entries"],
                "orphan_vectors": vectors["orphan_vectors"],
                "orphan_entry_sample": vectors["orphan_entry_sample"],
                "missing_entries": vectors["missing_entries"],
                "missing_entry_sample": vectors["missing_entry_sample"],
                "public_vectors": vectors["public_vectors"],
                "archived_vectors": vectors["archived_vectors"],
                "health": health,
                "health_label": health_label,
                "note": note,
                "error": scan_error,
            }
        )
        summary["total"] += sql["total"]
        summary["indexed"] += sql["indexed"]
        summary["unindexed"] += sql["unindexed"]
        summary["vectors"] += vectors["vector_count"]
        summary["orphan_vectors"] += vectors["orphan_vectors"]
        summary["missing_entries"] += vectors["missing_entries"]

    active = _JOBS.get(_ACTIVE_JOB_ID) if _ACTIVE_JOB_ID else None
    last = next(
        (job for job in reversed(list(_JOBS.values())) if job.get("status") != "running"),
        None,
    )
    return {
        "collections": collections,
        "summary": summary,
        "active_job": active,
        "last_job": last,
        "generated_at": _now_iso(),
    }


def _job_view(job: dict[str, Any]) -> dict[str, Any]:
    """对外的任务快照，避免把内部可变对象直接交给路由。"""
    return {
        "id": job["id"],
        "status": job["status"],
        "action": job["action"],
        "collections": list(job["collections"]),
        "purge": job["purge"],
        "total": job["total"],
        "done": job["done"],
        "current": job["current"],
        "phase": job["phase"],
        "started_at": job["started_at"],
        "finished_at": job["finished_at"],
        "results": list(job["results"]),
        "error": job["error"],
        "purged_vectors": job["purged_vectors"],
    }


def get_job(job_id: str) -> dict[str, Any] | None:
    job = _JOBS.get(job_id)
    return _job_view(job) if job else None


def active_job() -> dict[str, Any] | None:
    job = _JOBS.get(_ACTIVE_JOB_ID) if _ACTIVE_JOB_ID else None
    return _job_view(job) if job else None


def _trim_jobs() -> None:
    finished = [job for job in _JOBS.values() if job["status"] != "running"]
    for job in finished[:-_JOB_LIMIT]:
        _JOBS.pop(job["id"], None)


def start_rebuild(keys: list[str], *, purge: bool = False) -> dict[str, Any]:
    """启动后台重建任务并立即返回任务快照。

    后台任务在请求结束后继续运行；前端轮询 `GET /admin/indexes/jobs/{id}`。
    同一时间只允许一个任务，否则两个任务会互相删除对方的向量。
    """
    global _ACTIVE_JOB_ID
    if _ACTIVE_JOB_ID:
        raise IndexJobBusyError("已有索引任务在运行，请等待完成")
    for key in keys:
        if key not in INDEX_DEFINITIONS:
            raise ValueError(f"未知索引集合：{key}")

    job = {
        "id": uuid.uuid4().hex,
        "status": "running",
        "action": "rebuild_all" if len(keys) > 1 else "rebuild",
        "collections": list(keys),
        "purge": purge,
        "total": 0,
        "done": 0,
        "current": "",
        "phase": "准备中",
        "started_at": _now_iso(),
        "finished_at": None,
        "results": [],
        "error": None,
        "purged_vectors": 0,
    }
    _JOBS[job["id"]] = job
    _ACTIVE_JOB_ID = job["id"]
    _trim_jobs()
    # 通过应用的后台任务登记表创建，shutdown 时才会被取消；否则 purge 后的
    # 重建会在进程退出时留下「集合已空、行仍标记为已索引」的状态。
    from app.main import track_background_task

    task = track_background_task(_run_rebuild(job, keys, purge))
    task.add_done_callback(lambda _task: _clear_active(job["id"]))
    return _job_view(job)


def _clear_active(job_id: str) -> None:
    global _ACTIVE_JOB_ID
    if job_id == _ACTIVE_JOB_ID:
        _ACTIVE_JOB_ID = None


def _advance(job: dict[str, Any], done: int, total: int | None = None) -> None:
    if total is not None:
        job["total"] = max(int(total), 0)
    job["done"] = max(0, min(int(done), job["total"] or int(done)))


async def _index_with_retry(fn, *args):
    """Chroma 在「先整批删除、再连续写入」后偶发 compaction 错误，重试一次可恢复。"""
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            return await asyncio.to_thread(fn, *args)
        except Exception as exc:
            last_error = exc
            if attempt == 0:
                await asyncio.sleep(0.6)
    raise last_error  # type: ignore[misc]


async def _target_total(session: AsyncSession, keys: list[str], *, include_archived: bool) -> int:
    total = 0
    for key in keys:
        if key == KNOWLEDGE:
            total += (await session.execute(select(func.count(KnowledgeEntry.id)))).scalar() or 0
        elif key == REGULATIONS:
            total += (await session.execute(select(func.count(Regulation.id)))).scalar() or 0
        else:
            stmt = select(func.count(SpecialCollectionItem.id))
            if not include_archived:
                stmt = stmt.where(
                    or_(
                        SpecialCollectionItem.status.is_(None),
                        SpecialCollectionItem.status != scs.ARCHIVED_STATUS,
                    )
                )
            total += (await session.execute(stmt)).scalar() or 0
    return total


async def _rebuild_knowledge(session: AsyncSession, job: dict[str, Any], base: int) -> dict[str, Any]:
    entries = (await session.execute(select(KnowledgeEntry).order_by(KnowledgeEntry.id))).scalars().all()
    # 先结束读事务；每条嵌入前都确保没有未提交的写事务跨在网络调用上。
    await session.commit()
    indexed = 0
    skipped = 0
    errors: list[dict[str, Any]] = []
    for offset, entry in enumerate(entries, 1):
        if session.in_transaction():
            await session.commit()
        job["current"] = f"知识库：{entry.title or entry.id}"
        try:
            written, version = await _index_with_retry(vectorize_entry, entry)
        except Exception as exc:
            # 清空后重建失败必须落成未索引，否则状态页会显示「已索引」却没有向量。
            entry.is_vectorized = False
            errors.append({"id": entry.id, "title": entry.title, "error": str(exc)[:300]})
        else:
            if written > 0:
                entry.is_vectorized = True
                entry.vectorization_version = version
                indexed += 1
            else:
                entry.is_vectorized = False
                skipped += 1
        _advance(job, base + offset)
        if offset % 25 == 0:
            await session.commit()
    await session.commit()
    return {
        "key": KNOWLEDGE,
        "label": INDEX_DEFINITIONS[KNOWLEDGE]["label"],
        "total": len(entries),
        "indexed": indexed,
        "skipped": skipped,
        "errors": len(errors),
        "error_sample": errors[:5],
    }


def _vectorize_regulation(reg: Regulation) -> int:
    # 规章正文短，单向量足够；同时规避 Chroma 1.5.9 在连续 chunked add 时的
    # metadata segment compaction 错误（实测约 17 个 chunk 后触发）。
    return RAGService.replace_entry_vectors(
        entry_id=reg.id,
        content=reg.content,
        title=reg.title,
        category=reg.category or "general",
        source="manual",
        collection_name=REGULATIONS,
        chunked=False,
    )


async def _rebuild_regulations(session: AsyncSession, job: dict[str, Any], base: int) -> dict[str, Any]:
    regulations = (await session.execute(select(Regulation).order_by(Regulation.id))).scalars().all()
    await session.commit()
    indexed = 0
    skipped = 0
    errors: list[dict[str, Any]] = []
    for offset, reg in enumerate(regulations, 1):
        if session.in_transaction():
            await session.commit()
        job["current"] = f"规章制度：{reg.title or reg.id}"
        try:
            written = await _index_with_retry(_vectorize_regulation, reg)
        except Exception as exc:
            reg.is_vectorized = False
            errors.append({"id": reg.id, "title": reg.title, "error": str(exc)[:300]})
        else:
            reg.is_vectorized = written > 0
            if written:
                indexed += 1
            else:
                skipped += 1
        _advance(job, base + offset)
        if offset % 25 == 0:
            await session.commit()
    await session.commit()
    return {
        "key": REGULATIONS,
        "label": INDEX_DEFINITIONS[REGULATIONS]["label"],
        "total": len(regulations),
        "indexed": indexed,
        "skipped": skipped,
        "errors": len(errors),
        "error_sample": errors[:5],
    }


async def _rebuild_special(
    session: AsyncSession, job: dict[str, Any], base: int, *, include_archived: bool
) -> dict[str, Any]:
    job["current"] = "特藏数字人文：重建全部条目" if include_archived else "特藏数字人文：重建活跃条目"

    def progress(done: int, _total: int) -> None:
        _advance(job, base + done)

    stats = await scs.reindex_items(session, force=True, include_archived=include_archived, progress=progress)
    return {
        "key": SPECIAL,
        "label": INDEX_DEFINITIONS[SPECIAL]["label"],
        "total": stats.get("total", 0),
        "indexed": stats.get("indexed", 0),
        "skipped": stats.get("skipped", 0),
        "errors": stats.get("errors", 0),
        "vectors": stats.get("vectors", 0),
        "error_sample": [],
    }


async def _run_rebuild(job: dict[str, Any], keys: list[str], purge: bool) -> None:
    _invalidate_status_cache()
    try:
        async with async_session() as session:
            job["phase"] = "清理旧向量" if purge else "重建索引"
            if purge:
                # 先落「未索引」，再清 Chroma：进程若在重建中途退出，状态页仍能
                # 如实显示未索引，不会出现「行说已索引、集合却没有向量」。
                if KNOWLEDGE in keys:
                    await session.execute(update(KnowledgeEntry).values(is_vectorized=False))
                if REGULATIONS in keys:
                    await session.execute(update(Regulation).values(is_vectorized=False))
                if SPECIAL in keys:
                    await session.execute(update(SpecialCollectionItem).values(is_vectorized=False))
                await session.commit()
                purged = 0
                for key in keys:
                    job["current"] = f"清理 {INDEX_DEFINITIONS[key]['label']} 旧向量"
                    purged += await asyncio.to_thread(_purge_collection, key)
                job["purged_vectors"] = purged
                # 给 Chroma 的 compaction 留一点时间，降低紧接着写入时的 metadata 段错误。
                await asyncio.sleep(0.5)

            job["phase"] = "重建索引"
            job["total"] = await _target_total(session, keys, include_archived=purge)
            base = 0
            for key in keys:
                if key == KNOWLEDGE:
                    result = await _rebuild_knowledge(session, job, base)
                elif key == REGULATIONS:
                    result = await _rebuild_regulations(session, job, base)
                else:
                    result = await _rebuild_special(session, job, base, include_archived=purge)
                job["results"].append(result)
                base = job["done"]
            job["phase"] = "完成"
            job["status"] = "done"
    except Exception as exc:
        logger.exception("Index rebuild job failed: %s", exc)
        job["status"] = "failed"
        job["error"] = str(exc)[:500]
        job["phase"] = "失败"
    finally:
        _invalidate_status_cache()
        job["finished_at"] = _now_iso()
        job["current"] = ""


async def clean_orphan_vectors(session: AsyncSession) -> dict[str, Any]:
    """删除数据库里已不存在条目的向量；归档特藏条目仍属合法归属。"""
    if _ACTIVE_JOB_ID:
        raise IndexJobBusyError("索引任务运行期间不能清理向量")
    results = []
    total_deleted = 0
    for key in COLLECTION_KEYS:
        sql = await _sql_snapshot(session, key)
        try:
            scanned = await run_rag(
                _vector_scan,
                key,
                valid_ids=sql["valid_ids"],
                expected_ids=sql["expected_ids"],
                public_ids=sql["public_ids"],
            )
        except Exception as exc:
            logger.exception("Orphan scan failed for %s", key)
            results.append(
                {
                    "key": key,
                    "label": INDEX_DEFINITIONS[key]["label"],
                    "orphan_vectors": 0,
                    "deleted": 0,
                    "orphan_entry_sample": [],
                    "error": str(exc)[:300],
                }
            )
            continue
        deleted = 0
        if scanned["orphan_ids"]:
            deleted = await run_rag(
                _delete_vector_ids,
                key,
                scanned["orphan_ids"],
            )
        total_deleted += deleted
        results.append(
            {
                "key": key,
                "label": INDEX_DEFINITIONS[key]["label"],
                "orphan_vectors": scanned["orphan_vectors"],
                "deleted": deleted,
                "orphan_entry_sample": scanned["orphan_entry_sample"],
                "error": None,
            }
        )
    _invalidate_status_cache()
    return {"deleted": total_deleted, "collections": results, "generated_at": _now_iso()}
