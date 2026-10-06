"""兴趣图谱与学习社群接口（Tier 1.2）。

赛题方向「（四）1 AI 驱动的学习社群构建」。

读取接口对所有登录用户开放（读者可以找到学习伙伴、查看自己所属社群）；
图谱全量视图仅管理员可见，因为其中包含其他读者的院系与兴趣标签。
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import User
from app.database.session import get_session
from app.schemas.community import (
    CommunityOut,
    InterestGraphOut,
    InterestProfileOut,
    PeerMatchOut,
)
from app.services import interest_graph_service as igs
from app.utils.auth import get_current_user, require_admin


router = APIRouter(prefix="/api/v1/community", tags=["community"])


def _profile_out(profile: igs.InterestProfile) -> InterestProfileOut:
    return InterestProfileOut(**profile.to_dict())


@router.get("/me", response_model=PeerMatchOut)
async def my_matches(
    limit: int = 5,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """学习伙伴撮合：与我兴趣最接近的读者 + 我可能加入的社群。

    ``embedded`` 为 false 表示嵌入服务不可用，此时匹配退化为标签重叠度，
    结果仍是可用的，但精度较低。
    """
    limit = max(1, min(limit, 20))
    profiles = await igs.build_profiles(session)

    me = next((p for p in profiles if p.user_id == current_user.id), None)
    if me is None:
        raise HTTPException(status_code=404, detail="Reader profile not found")

    matches = igs.match_peers(me, profiles, limit=limit)
    communities = igs.build_communities(profiles)
    mine = [c for c in communities if any(uid == current_user.id for uid, _ in c.members)]

    return PeerMatchOut(
        me=_profile_out(me),
        matches=matches,
        communities=[CommunityOut(**c.to_dict({p.user_id: p for p in profiles})) for c in mine],
        embedded=me.vector is not None,
    )


@router.get("/communities", response_model=list[CommunityOut])
async def list_communities(
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """社群目录公开聚合信息；详细成员只向该社群成员展示。"""
    profiles = await igs.build_profiles(session)
    communities = igs.build_communities(profiles)
    by_id = {p.user_id: p for p in profiles}
    result = []
    for community in communities:
        payload = community.to_dict(by_id)
        if not any(uid == current_user.id for uid, _ in community.members):
            payload["members"] = []
        result.append(CommunityOut(**payload))
    return result


@router.get("/graph", response_model=InterestGraphOut)
async def interest_graph(
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """兴趣图谱全量视图（管理员）。

    包含所有读者的院系与兴趣标签，因此不对外开放。
    """
    profiles = await igs.build_profiles(session)
    communities = igs.build_communities(profiles)
    return InterestGraphOut(**igs.build_graph(profiles, communities))


@router.post("/recompute")
async def recompute(
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """重新计算兴趣图谱与社群（清理旧的社群分组）。

    社群是**派生数据**：每次分析都从标签与借阅记录重新聚类，而不是累积历史分组，
    否则读者兴趣变化后旧分组会一直残留。
    """
    from sqlalchemy import delete

    from app.database.models import CommunityGroup, CommunityMember

    profiles = await igs.build_profiles(session)
    communities = igs.build_communities(profiles)

    await session.execute(delete(CommunityMember))
    await session.execute(delete(CommunityGroup))

    for community in communities:
        group = CommunityGroup(
            name=community.name,
            theme=community.theme,
            keywords=community.keywords,
            member_count=len(community.members),
        )
        session.add(group)
        await session.flush()
        for user_id, affinity in community.members:
            session.add(
                CommunityMember(
                    group_id=group.id,
                    user_id=user_id,
                    affinity=f"{affinity:.3f}",
                )
            )
    await session.commit()

    return {
        "profiles": len(profiles),
        "communities": len(communities),
        "embedded": all(p.vector is not None for p in profiles) if profiles else False,
    }


@router.get("/readers", response_model=list[InterestProfileOut])
async def list_readers(
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """全部读者兴趣画像（管理员）——用于检查画像构建质量。"""
    profiles = await igs.build_profiles(session)
    return [_profile_out(p) for p in profiles]


@router.get("/reader/{user_id}", response_model=InterestProfileOut)
async def reader_profile(
    user_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    profiles = await igs.build_profiles(session)
    profile = next((p for p in profiles if p.user_id == user_id), None)
    if profile is None:
        raise HTTPException(status_code=404, detail="Reader not found")
    return _profile_out(profile)


@router.get("/users/{user_id}/exists")
async def user_exists(
    user_id: int,
    session: AsyncSession = Depends(get_session),
    _admin=Depends(require_admin),
):
    """Small helper used by the demo seeding script and tests."""
    found = (await session.execute(select(User.id).where(User.id == user_id))).scalar_one_or_none()
    return {"exists": found is not None}
