"""管理端列表分页契约与最后一个管理员保护"""

from __future__ import annotations

import pytest


def _headers(client, user: str) -> dict:
    """登录指定账号并返回认证请求头"""
    resp = client.post(
        "/api/v1/auth/login", data={"username": user, "password": "123456"}
    )
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_admin_lists_return_pagination_envelope(client):
    """管理端列表统一返回 items/total/page/size 分页包裹"""
    admin = _headers(client, "admin")
    for path in (
        "/api/v1/admin/books",
        "/api/v1/admin/users",
        "/api/v1/admin/borrowing",
    ):
        resp = client.get(path, headers=admin)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert set(body) >= {"items", "total", "page", "size"}
        assert isinstance(body["items"], list)


def test_admin_locations_are_sorted_and_typed(client, admin):
    """架位列表字段齐全并按楼层、分区、架号排序"""
    resp = client.get("/api/v1/admin/locations", headers=admin)
    assert resp.status_code == 200, resp.text
    rows = resp.json()
    assert rows
    for row in rows:
        assert set(row) >= {"id", "floor", "section", "shelf", "description"}
    keys = [(row["floor"], row["section"], row["shelf"]) for row in rows]
    assert keys == sorted(keys)


def test_admin_locations_require_admin(client, student):
    """学生读取管理端架位列表返回 403"""
    assert client.get("/api/v1/admin/locations", headers=student).status_code == 403


def test_cannot_demote_last_admin(client):
    """降级最后一个管理员返回 400"""
    admin = _headers(client, "admin")
    users = client.get("/api/v1/admin/users?size=200", headers=admin).json()["items"]
    if sum(1 for u in users if u["role"] == "admin") > 1:
        pytest.skip("测试库里有多个管理员，无法验证最后一个管理员的保护")
    me = next(u for u in users if u["username"] == "admin")
    resp = client.put(
        f"/api/v1/admin/users/{me['id']}",
        json={"role": "student"},
        headers=admin,
    )
    assert resp.status_code == 400
    assert "最后一个管理员" in resp.json()["detail"]


def test_admin_can_clear_optional_user_fields(client):
    """管理员可用 null 清空用户可选资料字段"""
    admin = _headers(client, "admin")
    users = client.get("/api/v1/admin/users?size=200", headers=admin).json()["items"]
    target = next(item for item in users if item["username"] == "student1")
    original = target.get("department")
    try:
        assert (
            client.put(
                f"/api/v1/admin/users/{target['id']}",
                json={"department": "测试院系"},
                headers=admin,
            ).status_code
            == 200
        )
        cleared = client.put(
            f"/api/v1/admin/users/{target['id']}",
            json={"department": None},
            headers=admin,
        )
        assert cleared.status_code == 200
        assert cleared.json()["department"] is None
    finally:
        client.put(
            f"/api/v1/admin/users/{target['id']}",
            json={"department": original},
            headers=admin,
        )


def test_admin_can_clear_regulation_effective_date(client):
    """管理员可用 null 清空规章生效日期"""
    admin = _headers(client, "admin")
    created = client.post(
        "/api/v1/regulations",
        json={
            "title": "审计测试规章",
            "content": "审计测试内容",
            "category": "service",
            "effective_date": "2026-01-01",
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    regulation_id = created.json()["id"]
    try:
        updated = client.put(
            f"/api/v1/regulations/{regulation_id}",
            json={"effective_date": None},
            headers=admin,
        )
        assert updated.status_code == 200
        assert updated.json()["effective_date"] is None
    finally:
        client.delete(f"/api/v1/regulations/{regulation_id}", headers=admin)


async def test_admin_can_return_overdue_record(client, admin):
    """归还逾期记录落为 returned_late"""
    from datetime import date

    from sqlalchemy import delete, select

    from app.database.models import Book, BorrowingRecord, User
    from app.database.session import async_session

    async with async_session() as session:
        user = (await session.execute(select(User).limit(1))).scalar_one()
        book = (
            await session.execute(
                select(Book).where(Book.status == "available").limit(1)
            )
        ).scalar_one()
        record = BorrowingRecord(
            user_id=user.id,
            book_id=book.id,
            due_date=date(2020, 1, 1),
            status="overdue",
        )
        session.add(record)
        await session.commit()
        await session.refresh(record)
        record_id = record.id

    try:
        response = client.post(
            f"/api/v1/admin/borrowing/{record_id}/return", headers=admin
        )
        assert response.status_code == 200, response.text
        async with async_session() as session:
            saved = await session.get(BorrowingRecord, record_id)
            assert saved.status == "returned_late"
    finally:
        async with async_session() as session:
            await session.execute(
                delete(BorrowingRecord).where(BorrowingRecord.id == record_id)
            )
            await session.commit()


async def test_returning_already_returned_record_conflicts_409(client, admin):
    """CT-09：请求合法但资源状态不允许重复还书，按 API_STYLE 是 409 而不是 400"""
    from datetime import date

    from sqlalchemy import delete, select

    from app.database.models import Book, BorrowingRecord, User
    from app.database.session import async_session

    async with async_session() as session:
        user = (await session.execute(select(User).limit(1))).scalar_one()
        book = (
            await session.execute(
                select(Book).where(Book.status == "available").limit(1)
            )
        ).scalar_one()
        record = BorrowingRecord(
            user_id=user.id,
            book_id=book.id,
            due_date=date(2020, 1, 1),
            status="returned",
        )
        session.add(record)
        await session.commit()
        await session.refresh(record)
        record_id = record.id

    try:
        response = client.post(
            f"/api/v1/admin/borrowing/{record_id}/return", headers=admin
        )
        assert response.status_code == 409, response.text
        assert "借出状态" in response.json()["detail"]
    finally:
        async with async_session() as session:
            await session.execute(
                delete(BorrowingRecord).where(BorrowingRecord.id == record_id)
            )
            await session.commit()
