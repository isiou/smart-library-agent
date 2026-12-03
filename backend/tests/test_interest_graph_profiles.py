"""`build_profiles` 的类目计数读取路径与借阅频次顺序"""

# 回归绊线：分组写错不会报错，只会让读得最多的类目不再是第一位，图谱看着正常而结论是错的

from __future__ import annotations

from datetime import date

from sqlalchemy import delete, func, select

from app.database.models import Book, BorrowingRecord, User, UserPreferenceTag
from app.database.session import async_session
from app.services import interest_graph_service as igs


async def _pick_two_categories():
    """取两个不同类目的书目 id，供探针借阅使用"""
    async with async_session() as session:
        rows = (
            await session.execute(
                select(Book.id, Book.category)
                .where(Book.category.is_not(None), Book.category != "")
                .order_by(Book.id)
                .limit(400)
            )
        ).all()
    first = rows[0]
    second = next((row for row in rows if row[1] != first[1]), None)
    return first, second


async def test_build_profiles_ranks_categories_by_borrow_count():
    majority, minority = await _pick_two_categories()
    if minority is None:
        raise AssertionError("测试库缺少两个不同类目的书目，无法验证类目排序")

    probe_username = "zz_probe_interest_profile"
    try:
        async with async_session() as session:
            user = User(
                username=probe_username,
                password_hash="probe",
                role="student",
                department="探针院系",
            )
            session.add(user)
            await session.flush()
            user_id = user.id

            # 同一类目 3 次、另一类目 1 次：分组正确时前者必须排在第一位
            for book_id in (majority[0], majority[0], majority[0], minority[0]):
                session.add(
                    BorrowingRecord(
                        user_id=user_id, book_id=book_id, due_date=date(2099, 1, 1)
                    )
                )
            session.add(
                UserPreferenceTag(
                    user_id=user_id, tag="探针标签", weight=2.0, source="chat"
                )
            )
            await session.commit()

            profiles = await igs.build_profiles(session, embed=False)
            user_total = (
                await session.execute(select(func.count(User.id)))
            ).scalar_one()
    finally:
        async with async_session() as session:
            uid = (
                await session.execute(
                    select(User.id).where(User.username == probe_username)
                )
            ).scalar_one_or_none()
            if uid is not None:
                await session.execute(
                    delete(BorrowingRecord).where(BorrowingRecord.user_id == uid)
                )
                await session.execute(
                    delete(UserPreferenceTag).where(UserPreferenceTag.user_id == uid)
                )
                await session.execute(delete(User).where(User.id == uid))
            await session.commit()

    me = next((p for p in profiles if p.user_id == user_id), None)
    assert me is not None
    assert len(profiles) == user_total
    assert me.categories[0] == majority[1]
    assert minority[1] in me.categories
    assert me.tags == ["探针标签"]


def _profile(uid: int, *, tags: list[str], vector: list[float]) -> igs.InterestProfile:
    return igs.InterestProfile(
        user_id=uid,
        username=f"probe{uid}",
        full_name=f"读者{uid}",
        department=None,
        major=None,
        grade=None,
        tags=tags,
        vector=vector,
    )


def test_match_peers_skips_reader_without_interest_terms():
    me = _profile(1, tags=["文学"], vector=[1.0, 0.0])
    empty = _profile(2, tags=[], vector=[1.0, 0.0])
    peer = _profile(3, tags=["文学"], vector=[1.0, 0.0])

    matches = igs.match_peers(me, [empty, peer], limit=5)

    assert [item["user_id"] for item in matches] == [3]


def test_build_graph_has_no_peer_edge_without_terms():
    me = _profile(1, tags=["文学"], vector=[1.0, 0.0])
    empty = _profile(2, tags=[], vector=[1.0, 0.0])

    graph = igs.build_graph([me, empty], [])

    assert not [edge for edge in graph["edges"] if edge["kind"] == "peer"]
