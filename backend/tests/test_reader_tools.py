"""读者账户、阅读画像与学习社群工具的权限和隐私边界"""

from __future__ import annotations

import asyncio
import uuid
from contextlib import contextmanager
from datetime import date, datetime

import pytest
from sqlalchemy import delete, select

from app.database.models import Book, BorrowingRecord, User, UserPreferenceTag
from app.database.session import async_session
from app.services import interest_graph_service as igs
from app.utils.context import current_user_id, current_user_role


@contextmanager
def _as_user(user_id: int | None, role: str | None = None):
    """用户信息"""
    token_user = current_user_id.set(user_id)
    token_role = current_user_role.set(role)
    try:
        yield
    finally:
        current_user_role.reset(token_role)
        current_user_id.reset(token_user)


async def _pick_books(count: int = 2):
    """抽取图书信息

    Args:
        count: 整数结果

    Returns:
        处理结果
    """
    async with async_session() as session:
        rows = (
            await session.execute(select(Book.id, Book.title, Book.category).order_by(Book.id).limit(50))
        ).all()
    if not rows:
        pytest.skip("测试库没有书目，无法验证借阅工具")
    distinct = []
    for row in rows:
        if not distinct or row[2] != distinct[-1][2]:
            distinct.append(row)
        if len(distinct) >= count:
            break
    if len(distinct) < count:
        pytest.skip("测试库缺少足够的不同类目书目")
    return distinct


async def _make_probe_user(username: str) -> int:
    """构造probe用户信息"""
    async with async_session() as session:
        user = User(username=username, password_hash="probe", role="student")
        session.add(user)
        await session.flush()
        user_id = user.id
        await session.commit()
    return user_id


async def _cleanup_user(user_id: int, username: str):
    """cleanup用户信息"""
    async with async_session() as session:
        await session.execute(delete(BorrowingRecord).where(BorrowingRecord.user_id == user_id))
        await session.execute(delete(UserPreferenceTag).where(UserPreferenceTag.user_id == user_id))
        await session.execute(delete(User).where(User.username == username))
        await session.commit()


async def _seed_borrowings(user_id: int, other_id: int, books):
    """播种borrowings信息

    Args:
        user_id: 整数结果
        other_id: 整数结果
        books: 图书参数
    """
    async with async_session() as session:
        session.add(
            BorrowingRecord(
                user_id=user_id,
                book_id=books[0][0],
                borrowed_at=datetime(2026, 1, 2, 10, 0),
                due_date=date(2026, 2, 1),
                status="borrowed",
            )
        )
        session.add(
            BorrowingRecord(
                user_id=other_id,
                book_id=books[1][0],
                borrowed_at=datetime(2026, 1, 3, 10, 0),
                due_date=date(2026, 2, 2),
                status="returned",
            )
        )
        await session.commit()


async def _seed_reading_profile(user_id: int, books):
    """播种阅读资料信息

    Args:
        user_id: 整数结果
        books: 图书参数
    """
    async with async_session() as session:
        for index in range(5):
            session.add(
                BorrowingRecord(
                    user_id=user_id,
                    book_id=books[index % 2][0],
                    borrowed_at=datetime(2026, 1, index + 1, 10, 0),
                    due_date=date(2026, 2, 1),
                    status="returned",
                )
            )
        session.add(UserPreferenceTag(user_id=user_id, tag="探针偏好", weight=3.0, source="chat"))
        await session.commit()


def test_get_my_borrowing_is_scoped_to_the_logged_in_user():
    """测试获取my借阅判断scopedlogged用户信息"""
    from app.tools.reader import get_my_borrowing

    books = asyncio.run(_pick_books(2))
    suffix = uuid.uuid4().hex[:8]
    probe_name = f"zz_probe_reader_borrowing_{suffix}"
    other_name = f"zz_probe_other_borrowing_{suffix}"
    user_id = asyncio.run(_make_probe_user(probe_name))
    other_id = asyncio.run(_make_probe_user(other_name))
    try:
        asyncio.run(_seed_borrowings(user_id, other_id, books))

        with _as_user(user_id):
            output = asyncio.run(get_my_borrowing.ainvoke({}))
        assert books[0][1] in output
        assert books[1][1] not in output
        assert "应还" in output
    finally:
        asyncio.run(_cleanup_user(user_id, probe_name))
        asyncio.run(_cleanup_user(other_id, other_name))


def test_get_my_borrowing_requires_login():
    """测试获取my借阅requires登录信息"""
    from app.tools.reader import get_my_borrowing

    with _as_user(None):
        output = asyncio.run(get_my_borrowing.ainvoke({}))
    assert "需要登录" in output


def test_get_my_reading_profile_reports_own_facts():
    """测试获取my阅读资料报告ownfacts信息"""
    from app.tools.reader import get_my_reading_profile

    books = asyncio.run(_pick_books(2))
    probe_name = f"zz_probe_reader_profile_{uuid.uuid4().hex[:8]}"
    user_id = asyncio.run(_make_probe_user(probe_name))
    try:
        asyncio.run(_seed_reading_profile(user_id, books))

        with _as_user(user_id):
            output = asyncio.run(get_my_reading_profile.ainvoke({}))
        assert "阅读画像" in output
        assert "探针偏好" in output
        assert "借阅总数：5" in output
        assert "数据边界" in output
    finally:
        asyncio.run(_cleanup_user(user_id, probe_name))


def test_find_reading_peers_hides_private_and_private_affiliation(monkeypatch):
    """测试find阅读peershidesprivateprivateaffiliation信息

    Args:
        monkeypatch: 参数值

    Returns:
        处理结果
    """
    from app.tools.reader import find_reading_peers

    me = igs.InterestProfile(
        user_id=1,
        username="me",
        full_name="我",
        department=None,
        major=None,
        grade=None,
        tags=["文学"],
        vector=[1.0, 0.0],
    )
    public = igs.InterestProfile(
        user_id=2,
        username="public",
        full_name="公开读者",
        department="中文系",
        major="汉语言文学",
        grade=None,
        tags=["文学"],
        vector=[1.0, 0.0],
        profile_visibility="public",
        show_affiliation=False,
    )
    private = igs.InterestProfile(
        user_id=3,
        username="private",
        full_name="私密读者",
        department="历史系",
        major=None,
        grade=None,
        tags=["文学"],
        vector=[1.0, 0.0],
        profile_visibility="private",
    )

    async def fake_snapshot(_session):
        """fake快照信息"""
        return [me, public, private], []

    monkeypatch.setattr(igs, "load_snapshot", fake_snapshot)
    with _as_user(1, "student"):
        output = asyncio.run(find_reading_peers.ainvoke({"limit": 5}))

    assert "公开读者" in output
    assert "私密读者" not in output
    assert "中文系" not in output


def test_list_reading_communities_respects_member_visibility(monkeypatch):
    """测试列出阅读communitiesrespectsmembervisibility信息

    Args:
        monkeypatch: 参数值

    Returns:
        处理结果
    """
    from app.tools.reader import list_reading_communities

    me = igs.InterestProfile(
        user_id=1,
        username="me",
        full_name="我",
        department=None,
        major=None,
        grade=None,
        tags=["文学"],
        vector=[1.0, 0.0],
    )
    public = igs.InterestProfile(
        user_id=2,
        username="public",
        full_name="公开读者",
        department="中文系",
        major=None,
        grade=None,
        tags=["文学"],
        vector=[1.0, 0.0],
        profile_visibility="public",
        show_affiliation=False,
    )
    private = igs.InterestProfile(
        user_id=3,
        username="private",
        full_name="私密读者",
        department="历史系",
        major=None,
        grade=None,
        tags=["文学"],
        vector=[1.0, 0.0],
        profile_visibility="private",
    )
    joined = igs.Community("文学社", "文学", ["文学"], [(1, 1.0), (2, 0.9), (3, 0.8)])
    other = igs.Community("历史社", "历史", ["历史"], [(3, 0.9)])

    async def fake_snapshot(_session):
        """fake快照信息"""
        return [me, public, private], [joined, other]

    monkeypatch.setattr(igs, "load_snapshot", fake_snapshot)
    with _as_user(1, "student"):
        output = asyncio.run(list_reading_communities.ainvoke({}))

    assert "文学社" in output
    assert "公开读者" in output
    assert "私密读者" not in output
    assert "成员名单仅社群成员可见" in output
