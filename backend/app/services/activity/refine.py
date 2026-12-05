"""活动 AI 整理与批量重抽"""

from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Activity
from app.services.activity.common import (
    EVIDENCE_FIELDS,
    KINDS,
)
from app.services.activity.parsing import guess_kind, verify_evidence
from app.services.activity.query import get_activity
from app.utils.datetimes import now_local_naive
from app.utils.executors import run_llm


logger = logging.getLogger(__name__)


# 整理结果写回的字段集合
_REFINED_TEXT_FIELDS = ("content", "summary", "kind", "location", "organizer")
_REFINED_TIME_FIELDS = ("start_at", "end_at")


def _parse_ai_datetime(value) -> datetime | None:
    """校验模型输出的日期格式"""
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in (
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%d",
        "%Y/%m/%d %H:%M",
        "%Y/%m/%d",
    ):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def apply_refinement(activity: Activity, parsed: dict, *, provider: str = "") -> dict:
    """将模型结果写回活动

    Args:
        activity: 活动参数
        parsed: 字典结果
        provider: 文本结果

    Returns:
        字典结果
    """
    raw_source = activity.content_raw or activity.content or ""
    if not activity.content_raw:
        activity.content_raw = raw_source

    changed: list[str] = []

    for field in _REFINED_TEXT_FIELDS:
        value = parsed.get(field)
        if value is None:
            continue
        text = str(value).strip()
        if not text or text == getattr(activity, field):
            continue
        setattr(activity, field, text)
        changed.append(field)

    # 校验活动类型取值合法性
    if activity.kind not in KINDS:
        activity.kind = guess_kind(activity.title, activity.content or "")

    for field in _REFINED_TIME_FIELDS:
        value = _parse_ai_datetime(parsed.get(field))
        if value is None or value == getattr(activity, field):
            continue
        setattr(activity, field, value)
        changed.append(field)

    # 清除早于开始时间的结束时间
    if activity.start_at and activity.end_at and activity.end_at < activity.start_at:
        logger.warning(
            "活动 %s 整理后结束时间早于开始时间，已清空结束时间",
            activity.id,
        )
        activity.end_at = None
        if "end_at" in changed:
            changed.append("end_at->cleared")

    verified = verify_evidence(parsed, raw_source)
    unverified = [f for f, ok in verified.items() if not ok]
    # 依据校验失败时降级为草稿
    if unverified and activity.status == "published":
        activity.status = "draft"
        changed.append("status->draft")

    activity.field_evidence = {f: str(parsed.get(f"{f}_evidence") or "") for f in EVIDENCE_FIELDS}
    activity.field_verified = verified
    conf = parsed.get("confidence")
    activity.field_confidence = conf if isinstance(conf, dict) else {}
    activity.refine_notes = str(parsed.get("notes") or "")[:2000]
    activity.refine_provider = provider or ""
    activity.refine_status = "done"
    activity.refined_at = now_local_naive()
    return {"changed": changed, "unverified": unverified}


async def refine_activity(session: AsyncSession, activity: Activity, *, provider: str = "") -> dict:
    """整理单条活动并回填校验结果

    Args:
        session: 会话参数
        activity: 活动参数
        provider: 文本结果

    Returns:
        字典结果
    """
    from app.services.document_service import DocumentService

    source = activity.content_raw or activity.content or ""
    if not source.strip():
        activity.refine_status = "skipped"
        activity.refine_notes = "没有可整理的正文"
        await session.commit()
        return {"status": "skipped", "reason": "没有可整理的正文"}

    activity.refine_status = "running"
    await session.commit()

    # 解析有效的整理模型提供方
    from app.services.document_service import normalize_refine_provider

    resolved_provider = normalize_refine_provider(provider or None)

    try:
        parsed = await run_llm(DocumentService.refine_activity, source, resolved_provider, timeout=120)
    except Exception as exc:
        logger.warning("活动 %s 整理失败：%s", activity.id, exc)
        activity.refine_status = "failed"
        activity.refine_notes = f"整理失败：{exc}"[:2000]
        await session.commit()
        return {"status": "failed", "reason": str(exc)[:200]}

    if parsed.get("parse_failed"):
        activity.refine_status = "failed"
        activity.refine_notes = "模型返回的内容无法解析为结构化结果，已保留原文"
        await session.commit()
        return {"status": "failed", "reason": "无法解析模型输出"}

    summary = apply_refinement(activity, parsed, provider=resolved_provider)
    await session.commit()
    return {"status": "done", **summary}


async def refine_many(
    session_factory,
    activity_ids: list[int],
    *,
    provider: str = "",
    progress=None,
) -> dict:
    """批量整理活动

    Args:
        session_factory: 参数值
        activity_ids: 参数值
        provider: 文本结果
        progress: 参数值

    Returns:
        字典结果
    """
    done = failed = skipped = 0
    unverified_fields: list[str] = []

    for index, activity_id in enumerate(activity_ids, start=1):
        async with session_factory() as session:
            activity = await get_activity(session, activity_id)
            if activity is None:
                failed += 1
                continue
            result = await refine_activity(session, activity, provider=provider)
        state = result.get("status")
        if state == "done":
            done += 1
            unverified_fields.extend(result.get("unverified") or [])
        elif state == "skipped":
            skipped += 1
        else:
            failed += 1
        if progress is not None:
            progress(index, len(activity_ids), activity_id)

    return {
        "done": done,
        "failed": failed,
        "skipped": skipped,
        "total": len(activity_ids),
        # 汇总缺少依据的字段
        "unverified_fields": sorted(set(unverified_fields)),
    }


async def refine_pending(session_factory, *, limit: int = 50, provider: str = "", progress=None) -> dict:
    """整理全部待处理与失败的活动

    Args:
        session_factory: 参数值
        limit: 整数结果
        provider: 文本结果
        progress: 参数值

    Returns:
        字典结果
    """
    async with session_factory() as session:
        rows = (
            (
                await session.execute(
                    select(Activity.id)
                    .where(Activity.refine_status.in_(("pending", "failed")))
                    .order_by(Activity.id.desc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
    if not rows:
        return {
            "done": 0,
            "failed": 0,
            "skipped": 0,
            "total": 0,
            "unverified_fields": [],
        }
    return await refine_many(session_factory, list(rows), provider=provider, progress=progress)


async def schedule_refinement(activity_ids: list[int], *, provider: str = "") -> dict:
    """后台整理导入的活动

    Args:
        activity_ids: 参数值
        provider: 文本结果

    Returns:
        字典结果
    """
    from app.database.session import async_session
    from app.services.task_tracker import track_background_task

    async def _run() -> None:
        """运行信息"""
        try:
            result = await refine_many(async_session, activity_ids, provider=provider)
            logger.info(
                "活动后台整理完成，成功 %s 失败 %s 待核对 %s",
                result.get("done"),
                result.get("failed"),
                result.get("unverified_fields"),
            )
        except Exception:
            logger.exception("background activity refinement crashed")

    track_background_task(_run())
    return {"scheduled": len(activity_ids)}
