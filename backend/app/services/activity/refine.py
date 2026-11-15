"""活动领域实现：AI 整理与批量重抽。"""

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


# 整理后需要写回 Activity 的字段。
_REFINED_TEXT_FIELDS = ("content", "summary", "kind", "location", "organizer")
_REFINED_TIME_FIELDS = ("start_at", "end_at")


def _parse_ai_datetime(value) -> datetime | None:
    """只接受模型实际会产出的日期格式，其余一律拒绝。"""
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
    """把模型输出写回活动，首次整理保留原文，返回变更摘要。"""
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

    # kind 必须是已知取值，模型偶尔会自创一个。
    if activity.kind not in KINDS:
        activity.kind = guess_kind(activity.title, activity.content or "")

    for field in _REFINED_TIME_FIELDS:
        value = _parse_ai_datetime(parsed.get(field))
        if value is None or value == getattr(activity, field):
            continue
        setattr(activity, field, value)
        changed.append(field)

    # 时间顺序矛盾时清掉 end_at，保留开始时间与其余字段。
    if activity.start_at and activity.end_at and activity.end_at < activity.start_at:
        logger.warning(
            "refinement produced end_at < start_at for activity %s; clearing end_at",
            activity.id,
        )
        activity.end_at = None
        if "end_at" in changed:
            changed.append("end_at->cleared")

    verified = verify_evidence(parsed, raw_source)
    unverified = [f for f, ok in verified.items() if not ok]
    # 依据不通过不清空值，但降级为草稿待人工核对。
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
    """整理一条活动：重排正文、抽取字段并回填校验。"""
    from app.services.document_service import DocumentService

    source = activity.content_raw or activity.content or ""
    if not source.strip():
        activity.refine_status = "skipped"
        activity.refine_notes = "没有可整理的正文"
        await session.commit()
        return {"status": "skipped", "reason": "没有可整理的正文"}

    activity.refine_status = "running"
    await session.commit()

    # 先解析默认 provider，避免把空字符串记进 `refine_provider`。
    from app.services.document_service import normalize_refine_provider

    resolved_provider = normalize_refine_provider(provider or None)

    try:
        parsed = await run_llm(DocumentService.refine_activity, source, resolved_provider, timeout=120)
    except Exception as exc:
        logger.warning("Activity %s refinement failed: %s", activity.id, exc)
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
    """批量整理，每条一个独立 session，一条失败不影响其余。"""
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
        # 汇总「哪些字段追溯不到出处」，让管理员一眼看到要重点核对什么。
        "unverified_fields": sorted(set(unverified_fields)),
    }


async def refine_pending(session_factory, *, limit: int = 50, provider: str = "", progress=None) -> dict:
    """整理所有处于 pending/failed 状态的活动。导入后的后台任务调它。"""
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
    """导入完成后在后台任务里整理这批活动，失败不回滚导入。"""
    from app.database.session import async_session
    from app.services.task_tracker import track_background_task

    async def _run() -> None:
        try:
            result = await refine_many(async_session, activity_ids, provider=provider)
            logger.info(
                "background activity refinement finished: done=%s failed=%s unverified=%s",
                result.get("done"),
                result.get("failed"),
                result.get("unverified_fields"),
            )
        except Exception:
            logger.exception("background activity refinement crashed")

    track_background_task(_run())
    return {"scheduled": len(activity_ids)}
