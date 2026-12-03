"""向量集合状态扫描与索引重建任务管理"""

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

# 任务仅存于进程内，重启后重新扫描真实集合
_JOBS: dict[str, dict[str, Any]] = {}
_ACTIVE_JOB_ID: str | None = None
_JOB_LIMIT = 20
# 状态页元数据缓存有效期秒数
_STATUS_CACHE_TTL_SECONDS = 30.0
_status_cache: tuple[float, dict] | None = None
_status_cache_lock = asyncio.Lock()


def _invalidate_status_cache() -> None:
    global _status_cache
    _status_cache = None


class IndexJobBusyError(RuntimeError):
    """索引任务互斥锁"""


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
    """扫描单个集合并识别孤儿向量"""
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
                orphan_entry_values.append(
                    str((metadata or {}).get("entry_id", "（无）"))
                )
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


def _delete_vector_ids(
    collection_name: str, ids: list[str], *, chunk_size: int = 500
) -> int:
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
    """删除并重建集合以修复损坏状态"""
    collection = get_or_create_collection(collection_name)
    before = collection.count()
    client = get_chroma_client()
    try:
        client.delete_collection(collection_name)
    except Exception:
        # 集合可能不存在，以重建后计数确认
        logger.info("Chroma collection %s 删除失败，尝试逐条清空", collection_name)
        collection = get_or_create_collection(collection_name)
        data = collection.get(include=["metadatas"])
        _delete_vector_ids(collection_name, [str(v) for v in (data.get("ids") or [])])
        return before
    get_or_create_collection(collection_name)
    return before


def _health(
    total: int, indexed: int, indexable: int, missing: int, orphan: int
) -> tuple[str, str]:
    if total == 0:
        return "empty", "暂无数据"
    if missing or orphan:
        return "attention", "需要处理"
    if indexed < indexable:
        return "incomplete", "索引不完整"
    return "healthy", "正常"


async def _sql_snapshot(session: AsyncSession, key: str) -> dict[str, Any]:
    """按集合统计数据库侧索引数据"""
    if key == KNOWLEDGE:
        total = (
            await session.execute(select(func.count(KnowledgeEntry.id)))
        ).scalar() or 0
        indexed = (
            await session.execute(
                select(func.count(KnowledgeEntry.id)).where(
                    KnowledgeEntry.is_vectorized.is_(True)
                )
            )
        ).scalar() or 0
        empty = (
            await session.execute(
                select(func.count(KnowledgeEntry.id)).where(
                    func.length(func.trim(KnowledgeEntry.content)) == 0
                )
            )
        ).scalar() or 0
        rows = (
            await session.execute(
                select(KnowledgeEntry.id, KnowledgeEntry.is_vectorized)
            )
        ).all()
        public_ids = None
        public_indexed = None
        archived = None
        indexable = max(total - empty, 0)
    elif key == REGULATIONS:
        total = (await session.execute(select(func.count(Regulation.id)))).scalar() or 0
        indexed = (
            await session.execute(
                select(func.count(Regulation.id)).where(
                    Regulation.is_vectorized.is_(True)
                )
            )
        ).scalar() or 0
        empty = (
            await session.execute(
                select(func.count(Regulation.id)).where(
                    func.length(func.trim(Regulation.content)) == 0
                )
            )
        ).scalar() or 0
        rows = (
            await session.execute(select(Regulation.id, Regulation.is_vectorized))
        ).all()
        public_ids = None
        public_indexed = None
        archived = None
        indexable = max(total - empty, 0)
    else:
        total = (
            await session.execute(select(func.count(SpecialCollectionItem.id)))
        ).scalar() or 0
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
        public_ids = {
            int(row.id)
            for row in rows
            if (row.status or "").lower() != scs.ARCHIVED_STATUS
        }
        public_indexed = sum(
            1 for row in rows if int(row.id) in public_ids and bool(row.is_vectorized)
        )
        archived = total - len(public_ids)
        indexable = total

    valid_ids = {int(row[0]) for row in rows}
    expected_ids = {
        int(row[0]) for row in rows if (row[2] if key == SPECIAL else row[1])
    }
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
    """扫描并统一返回索引状态"""
    global _status_cache
    if _ACTIVE_JOB_ID:
        return await _collect_status_uncached(session)

    now = time.monotonic()
    if _status_cache is not None and now - _status_cache[0] < _STATUS_CACHE_TTL_SECONDS:
        return copy.deepcopy(_status_cache[1])

    async with _status_cache_lock:
        now = time.monotonic()
        if (
            _status_cache is not None
            and now - _status_cache[0] < _STATUS_CACHE_TTL_SECONDS
        ):
            return copy.deepcopy(_status_cache[1])
        result = await _collect_status_uncached(session)
        _status_cache = (time.monotonic(), result)
        return copy.deepcopy(result)


async def _collect_status_uncached(session: AsyncSession) -> dict[str, Any]:
    """执行数据库与向量库的实际扫描"""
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
            # 集合损坏时仍返回可展示的状态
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
        # 仅在扫描失败时附错误说明
        note = ""
        if scan_error:
            note = f"索引集合读取失败：{scan_error}"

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
        (
            job
            for job in reversed(list(_JOBS.values()))
            if job.get("status") != "running"
        ),
        None,
    )
    return {
        "collections": collections,
        "summary": summary,
        "active_job": active,
        "last_job": last,
        "generated_at": now_local_iso(),
    }


def _job_view(job: dict[str, Any]) -> dict[str, Any]:
    """生成对外的任务快照"""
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
    """按标识查询任务快照"""
    job = _JOBS.get(job_id)
    return _job_view(job) if job else None


def _trim_jobs() -> None:
    finished = [job for job in _JOBS.values() if job["status"] != "running"]
    for job in finished[:-_JOB_LIMIT]:
        _JOBS.pop(job["id"], None)


def start_rebuild(keys: list[str], *, purge: bool = False) -> dict[str, Any]:
    """启动后台索引重建任务

    Args:
        keys: 参与重建的集合 key 列表
        purge: 是否先清空目标集合

    Raises:
        IndexJobBusyError: 已有任务在运行
        ValueError: 集合 key 未知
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
        "started_at": now_local_iso(),
        "finished_at": None,
        "results": [],
        "error": None,
        "purged_vectors": 0,
    }
    _JOBS[job["id"]] = job
    _ACTIVE_JOB_ID = job["id"]
    _trim_jobs()
    # 登记后台任务以保证进程退出时正确收尾
    from app.services.task_tracker import track_background_task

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
    """带一次重试的知识库索引重建"""
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            return await asyncio.to_thread(fn, *args)
        except Exception as exc:
            last_error = exc
            if attempt == 0:
                await asyncio.sleep(0.6)
    raise last_error  # type: ignore[misc]


async def _target_total(
    session: AsyncSession, keys: list[str], *, include_archived: bool
) -> int:
    """统计参与重建的条目总数"""
    total = 0
    for key in keys:
        if key == KNOWLEDGE:
            total += (
                await session.execute(select(func.count(KnowledgeEntry.id)))
            ).scalar() or 0
        elif key == REGULATIONS:
            total += (
                await session.execute(select(func.count(Regulation.id)))
            ).scalar() or 0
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


async def _rebuild_knowledge(
    session: AsyncSession, job: dict[str, Any], base: int
) -> dict[str, Any]:
    """逐条重建知识库向量并回写标记"""
    entries = (
        (await session.execute(select(KnowledgeEntry).order_by(KnowledgeEntry.id)))
        .scalars()
        .all()
    )
    # 嵌入前结束读事务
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
            # 重建失败时标记未索引
            entry.is_vectorized = False
            errors.append(
                {"id": entry.id, "title": entry.title, "error": str(exc)[:300]}
            )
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
    """以单向量重建一条规章"""
    # 规章使用单向量以避免分段写入错误
    return RAGService.replace_entry_vectors(
        entry_id=reg.id,
        content=reg.content,
        title=reg.title,
        category=reg.category or "general",
        source="manual",
        collection_name=REGULATIONS,
        chunked=False,
    )


async def _rebuild_regulations(
    session: AsyncSession, job: dict[str, Any], base: int
) -> dict[str, Any]:
    """逐条重建规章向量并回写标记"""
    regulations = (
        (await session.execute(select(Regulation).order_by(Regulation.id)))
        .scalars()
        .all()
    )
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
    """委托特藏服务重建向量并汇总结果"""
    job["current"] = (
        "特藏数字人文：重建全部条目"
        if include_archived
        else "特藏数字人文：重建活跃条目"
    )

    def progress(done: int, _total: int) -> None:
        _advance(job, base + done)

    stats = await scs.reindex_items(
        session, force=True, include_archived=include_archived, progress=progress
    )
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
    """后台执行索引重建"""
    _invalidate_status_cache()
    try:
        async with async_session() as session:
            job["phase"] = "清理旧向量" if purge else "重建索引"
            if purge:
                # 先标记未索引再清理向量
                if KNOWLEDGE in keys:
                    await session.execute(
                        update(KnowledgeEntry).values(is_vectorized=False)
                    )
                if REGULATIONS in keys:
                    await session.execute(
                        update(Regulation).values(is_vectorized=False)
                    )
                if SPECIAL in keys:
                    await session.execute(
                        update(SpecialCollectionItem).values(is_vectorized=False)
                    )
                await session.commit()
                purged = 0
                for key in keys:
                    job["current"] = f"清理 {INDEX_DEFINITIONS[key]['label']} 旧向量"
                    purged += await asyncio.to_thread(_purge_collection, key)
                job["purged_vectors"] = purged
                # 清理后延时以降低段错误概率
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
                    result = await _rebuild_special(
                        session, job, base, include_archived=purge
                    )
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
        job["finished_at"] = now_local_iso()
        job["current"] = ""


async def clean_orphan_vectors(session: AsyncSession) -> dict[str, Any]:
    """删除数据库中已不存在条目的向量"""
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
    return {
        "deleted": total_deleted,
        "collections": results,
        "generated_at": now_local_iso(),
    }
