from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Book,
    BorrowingRecord,
    RecommendationRecord,
    User,
    UserMemoryEntry,
    UserPreferenceTag,
)
from app.database.session import get_session
from app.schemas.memory import (
    ContextResponse,
    ContextUpdateRequest,
    ProfileResponse,
    RecommendationFeedbackRequest,
)
from app.services.memory_store import reset_user_memory
from app.services.recommendation_feedback_service import apply_recommendation_feedback
from app.utils.auth import get_current_user

router = APIRouter(prefix="/api/v1/memory", tags=["memory"])


@router.post("/context/clear")
async def clear_short_term_context(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """清除当前短期上下文（重置会话级别的临时记忆）。"""
    await session.execute(
        delete(UserMemoryEntry).where(
            UserMemoryEntry.user_id == current_user.id,
            UserMemoryEntry.namespace == f"users/{current_user.id}/context/short_term",
        )
    )
    await session.commit()
    return {"status": "cleared", "context_type": "short_term"}


@router.post("/context/persist")
async def persist_context(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """将短期上下文升级为持久上下文（跨会话保留）。"""
    result = await session.execute(
        select(UserMemoryEntry).where(
            UserMemoryEntry.user_id == current_user.id,
            UserMemoryEntry.namespace == f"users/{current_user.id}/context/short_term",
        )
    )
    st_entry = result.scalar_one_or_none()
    if not st_entry:
        raise HTTPException(status_code=404, detail="No short-term context to persist")

    # Merge into persistent
    result = await session.execute(
        select(UserMemoryEntry).where(
            UserMemoryEntry.user_id == current_user.id,
            UserMemoryEntry.namespace == f"users/{current_user.id}/context/persistent",
        )
    )
    p_entry = result.scalar_one_or_none()
    if p_entry:
        existing = dict(p_entry.value or {})
        if isinstance(st_entry.value, dict):
            existing.update(st_entry.value)
        p_entry.value = existing
    else:
        session.add(
            UserMemoryEntry(
                user_id=current_user.id,
                namespace=f"users/{current_user.id}/context/persistent",
                key="context",
                value=st_entry.value or {},
            )
        )

    await session.delete(st_entry)
    await session.commit()
    return {"status": "persisted"}


@router.get("/context", response_model=ContextResponse)
async def get_context(
    context_type: str = "persistent",
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """获取用户指定类型的上下文。context_type: persistent 或 short_term"""
    if context_type not in ("persistent", "short_term"):
        raise HTTPException(
            status_code=400, detail="context_type must be 'persistent' or 'short_term'"
        )
    result = await session.execute(
        select(UserMemoryEntry).where(
            UserMemoryEntry.user_id == current_user.id,
            UserMemoryEntry.namespace
            == f"users/{current_user.id}/context/{context_type}",
        )
    )
    entry = result.scalar_one_or_none()
    return ContextResponse(
        context_type=context_type,
        data=entry.value if entry else {},
    )


@router.post("/context")
async def update_context(
    body: ContextUpdateRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """创建或更新用户上下文。"""
    if body.context_type not in ("persistent", "short_term"):
        raise HTTPException(
            status_code=400, detail="context_type must be 'persistent' or 'short_term'"
        )
    result = await session.execute(
        select(UserMemoryEntry).where(
            UserMemoryEntry.user_id == current_user.id,
            UserMemoryEntry.namespace
            == f"users/{current_user.id}/context/{body.context_type}",
        )
    )
    entry = result.scalar_one_or_none()
    if entry:
        existing = dict(entry.value or {})
        existing.update(body.data)
        entry.value = existing
    else:
        session.add(
            UserMemoryEntry(
                user_id=current_user.id,
                namespace=f"users/{current_user.id}/context/{body.context_type}",
                key="context",
                value=body.data,
            )
        )
    await session.commit()
    return {"status": "updated"}


@router.get("/profile", response_model=ProfileResponse)
async def get_profile(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """获取用户完整画像摘要：个人信息 + 偏好标签 + 借阅历史 + 推荐记录。"""
    # Preference tags
    tag_result = await session.execute(
        select(UserPreferenceTag)
        .where(UserPreferenceTag.user_id == current_user.id)
        .order_by(UserPreferenceTag.weight.desc())
    )
    tags = [
        {"tag": t.tag, "weight": t.weight, "source": t.source}
        for t in tag_result.scalars().all()
    ]

    # Borrowing categories
    borrow_result = await session.execute(
        select(Book.category, func.count(Book.id).label("cnt"))
        .join(BorrowingRecord, BorrowingRecord.book_id == Book.id)
        .where(BorrowingRecord.user_id == current_user.id)
        .group_by(Book.category)
        .order_by(func.count(Book.id).desc())
    )
    borrowing_categories = [row[0] for row in borrow_result.all()]

    # Recent recommendations
    rec_result = await session.execute(
        select(RecommendationRecord)
        .where(RecommendationRecord.user_id == current_user.id)
        .order_by(RecommendationRecord.created_at.desc())
        .limit(10)
    )
    recent_recommendations = [
        {
            "query": r.query_context,
            "keywords": r.keywords_used,
            "books": r.recommended_books,
            "accepted": r.accepted,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rec_result.scalars().all()
    ]

    return ProfileResponse(
        user_id=current_user.id,
        username=current_user.username,
        full_name=current_user.full_name,
        department=current_user.department,
        major=current_user.major,
        grade=current_user.grade,
        preferences=current_user.preferences,
        tags=tags,
        borrowing_categories=borrowing_categories,
        recent_recommendations=recent_recommendations,
    )


@router.post("/recommendation/feedback")
async def recommendation_feedback(
    body: RecommendationFeedbackRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """记录用户对推荐图书的反馈（感兴趣/不感兴趣）。"""
    title_clean = (body.book_title or "").strip()
    if not title_clean:
        raise HTTPException(status_code=400, detail="book_title is required")

    updated = await apply_recommendation_feedback(
        session,
        current_user.id,
        title_clean,
        body.interested,
    )
    if not updated:
        raise HTTPException(
            status_code=404,
            detail="No recent recommendation contains this book title; nothing updated.",
        )

    # Boost preference tag if user is interested
    if body.interested:
        from app.services.memory_store import upsert_preference_tag

        await upsert_preference_tag(
            current_user.id, title_clean, source="feedback", delta=2
        )
    return {
        "status": "recorded",
        "book_title": title_clean,
        "interested": body.interested,
    }


@router.delete("/reset")
async def reset_memory(
    current_user: User = Depends(get_current_user),
):
    """重置用户全部长期记忆（偏好标签 + 存储条目），不可撤销。"""
    await reset_user_memory(current_user.id)
    return {"status": "reset", "message": "所有长期记忆已清除"}
