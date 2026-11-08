"""记忆端点：读者画像、推荐反馈、记忆清除与按借阅重建。"""

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Book,
    BorrowingRecord,
    RecommendationRecord,
    User,
    UserMemoryEntry,
    UserMemoryItem,
    UserPreferenceTag,
    UserReadingPreference,
)
from app.database.session import get_session
from app.schemas.memory import (
    MemoryItemCreate,
    MemoryItemOut,
    MemoryItemUpdate,
    MemoryKind,
    ProfileResponse,
    ProfileVisibility,
    ProfileVisibilityUpdate,
    ReadingPreferencesOut,
    ReadingPreferencesUpdate,
    RecommendationFeedbackRequest,
)
from app.services import interest_graph_service as igs
from app.services.memory_store import reset_user_memory, upsert_preference_tag
from app.services.reader_profile_service import rebuild_borrowing_tags
from app.services.recommendation_feedback_service import record_recommendation_feedback
from app.utils.audit import audit
from app.utils.auth import get_current_user
from app.utils.datetimes import as_local_iso


router = APIRouter(prefix="/api/v1/memory", tags=["memory"])

# 单用户自定义记忆上限：面板要能一次读完，也避免无上限写入拖慢上下文注入。
MAX_MEMORY_ITEMS = 200


def _item_out(item: UserMemoryItem) -> MemoryItemOut:
    return MemoryItemOut(
        id=item.id,
        kind=item.kind,
        title=item.title,
        content=item.content or "",
        tags=item.tags or [],
        pinned=bool(item.pinned),
        active=bool(item.active),
        source=item.source or "user",
        created_at=as_local_iso(item.created_at),
        updated_at=as_local_iso(item.updated_at),
    )


async def _owned_item(session: AsyncSession, user: User, item_id: int) -> UserMemoryItem:
    item = (
        await session.execute(
            select(UserMemoryItem).where(
                UserMemoryItem.id == item_id,
                UserMemoryItem.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if item is None:
        # 不区分「不存在」与「属于别人」，避免泄露条目存在性。
        raise HTTPException(status_code=404, detail="记忆条目不存在")
    return item


@router.get("/profile", response_model=ProfileResponse)
async def get_profile(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """获取用户完整画像摘要：个人信息 + 偏好标签 + 借阅历史 + 推荐记录。"""
    # 偏好标签
    tag_result = await session.execute(
        select(UserPreferenceTag)
        .where(UserPreferenceTag.user_id == current_user.id)
        .order_by(UserPreferenceTag.weight.desc())
    )
    tags = [{"tag": t.tag, "weight": t.weight, "source": t.source} for t in tag_result.scalars().all()]

    # 借阅类别
    borrow_result = await session.execute(
        select(Book.category, func.count(Book.id).label("cnt"))
        .join(BorrowingRecord, BorrowingRecord.book_id == Book.id)
        .where(BorrowingRecord.user_id == current_user.id)
        .group_by(Book.category)
        .order_by(func.count(Book.id).desc())
    )
    borrowing_categories = [row[0] for row in borrow_result.all()]

    # 最近推荐记录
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
            "created_at": as_local_iso(r.created_at),
        }
        for r in rec_result.scalars().all()
    ]

    memory_count = (
        await session.execute(
            select(func.count(UserMemoryEntry.id)).where(UserMemoryEntry.user_id == current_user.id)
        )
    ).scalar() or 0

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
        memory_count=memory_count,
        visibility=ProfileVisibility(
            profile_visibility=current_user.profile_visibility or "peers",
            show_affiliation=bool(current_user.show_affiliation),
        ),
    )


@router.patch("/profile/visibility", response_model=ProfileVisibility)
async def update_profile_visibility(
    body: ProfileVisibilityUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """更新当前用户的资料可见性；不需要管理员。"""
    current_user.profile_visibility = body.profile_visibility
    current_user.show_affiliation = body.show_affiliation
    await session.commit()
    # 社群快照按 TTL 缓存；不失效会让设置最长 5 分钟后才生效。
    igs.reset_cache()
    audit(
        "profile_visibility_update",
        actor_id=current_user.id,
        target=current_user.id,
        request=request,
        detail=f"{body.profile_visibility}/affiliation={body.show_affiliation}",
    )
    return ProfileVisibility(
        profile_visibility=current_user.profile_visibility,
        show_affiliation=bool(current_user.show_affiliation),
    )


@router.get("/items", response_model=list[MemoryItemOut])
async def list_memory_items(
    kind: MemoryKind | None = None,
    active: bool | None = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """列出当前用户的自定义记忆；置顶优先，其余按最近更新排序。"""
    stmt = select(UserMemoryItem).where(UserMemoryItem.user_id == current_user.id)
    if kind is not None:
        stmt = stmt.where(UserMemoryItem.kind == kind)
    if active is not None:
        stmt = stmt.where(UserMemoryItem.active.is_(active))
    stmt = stmt.order_by(UserMemoryItem.pinned.desc(), UserMemoryItem.updated_at.desc())
    rows = (await session.execute(stmt)).scalars().all()
    return [_item_out(item) for item in rows]


@router.post("/items", response_model=MemoryItemOut, status_code=201)
async def create_memory_item(
    body: MemoryItemCreate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """新建一条自定义记忆。"""
    count = (
        await session.scalar(
            select(func.count(UserMemoryItem.id)).where(UserMemoryItem.user_id == current_user.id)
        )
    ) or 0
    if count >= MAX_MEMORY_ITEMS:
        raise HTTPException(status_code=409, detail=f"记忆条目已达上限（{MAX_MEMORY_ITEMS} 条）")
    item = UserMemoryItem(user_id=current_user.id, **body.model_dump())
    session.add(item)
    await session.commit()
    await session.refresh(item)
    return _item_out(item)


@router.patch("/items/{item_id}", response_model=MemoryItemOut)
async def update_memory_item(
    item_id: int,
    body: MemoryItemUpdate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """更新自己的一条记忆；非本人条目按不存在处理。"""
    item = await _owned_item(session, current_user, item_id)
    # 显式 null 与「未提供」同等处理：这些列都不允许 NULL，清空内容请传空串。
    updates = {key: value for key, value in body.model_dump(exclude_unset=True).items() if value is not None}
    for field, value in updates.items():
        setattr(item, field, value)
    if updates:
        await session.commit()
        await session.refresh(item)
    return _item_out(item)


@router.delete("/items/{item_id}")
async def delete_memory_item(
    item_id: int,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """删除自己的一条记忆。"""
    item = await _owned_item(session, current_user, item_id)
    await session.delete(item)
    await session.commit()
    return {"deleted": True}


@router.get("/preferences", response_model=ReadingPreferencesOut)
async def get_reading_preferences(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """读取显式阅读偏好；没有维护过时返回空偏好。"""
    row = (
        await session.execute(
            select(UserReadingPreference).where(UserReadingPreference.user_id == current_user.id)
        )
    ).scalar_one_or_none()
    if row is None:
        return ReadingPreferencesOut()
    return ReadingPreferencesOut(
        favorite_categories=row.favorite_categories or [],
        favorite_authors=row.favorite_authors or [],
        formats=row.formats or [],
        languages=row.languages or [],
        notes=row.notes or "",
        updated_at=as_local_iso(row.updated_at),
    )


@router.put("/preferences", response_model=ReadingPreferencesOut)
async def update_reading_preferences(
    body: ReadingPreferencesUpdate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """整体替换当前用户的阅读偏好。"""
    row = (
        await session.execute(
            select(UserReadingPreference).where(UserReadingPreference.user_id == current_user.id)
        )
    ).scalar_one_or_none()
    values = body.model_dump()
    if row is None:
        row = UserReadingPreference(user_id=current_user.id, **values)
        session.add(row)
    else:
        for field, value in values.items():
            setattr(row, field, value)
    await session.commit()
    await session.refresh(row)
    return ReadingPreferencesOut(
        favorite_categories=row.favorite_categories or [],
        favorite_authors=row.favorite_authors or [],
        formats=row.formats or [],
        languages=row.languages or [],
        notes=row.notes or "",
        updated_at=as_local_iso(row.updated_at),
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
        raise HTTPException(status_code=400, detail="请提供书名")

    matched_existing = await record_recommendation_feedback(
        session,
        current_user.id,
        title_clean,
        body.interested,
    )

    # 用户表示感兴趣时给偏好标签加权
    if body.interested:
        await upsert_preference_tag(current_user.id, title_clean, source="feedback", delta=2)
    return {
        "status": "recorded",
        "book_title": title_clean,
        "interested": body.interested,
        "matched_existing": matched_existing,
    }


@router.delete("/recommendations")
async def clear_recommendations(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """清除当前用户的推荐记录（含推荐反馈兜底记录）。

    只删自己的 `RecommendationRecord`，不动偏好标签、对话历史或其它用户的数据。
    学生与管理员使用同一接口；管理员清除的是自己的记录，不会越权清别人的。
    """
    result = await session.execute(
        delete(RecommendationRecord).where(RecommendationRecord.user_id == current_user.id)
    )
    await session.commit()
    return {"status": "cleared", "deleted": int(result.rowcount or 0)}


@router.delete("/reset")
async def reset_memory(
    current_user: User = Depends(get_current_user),
):
    """重置用户全部长期记忆（偏好标签 + 存储条目），不可撤销。"""
    await reset_user_memory(current_user.id)
    return {"status": "reset", "message": "所有长期记忆已清除"}


@router.post("/rebuild")
async def rebuild_memory(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """按借阅记录重建「由借阅派生」的偏好标签。

    只替换 `borrowing` 来源：`chat`（对话记忆工具）与 `feedback`（推荐反馈）
    是用户直接表达的信号，一次重算不该把它们抹掉。
    """
    return await rebuild_borrowing_tags(session, current_user.id)
