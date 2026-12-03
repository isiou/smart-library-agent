"""管理端书目编号从表单到检索的整条链路"""

# `BookCreate` / `BookUpdate` 必须带 marc_no / call_no，否则新建图书无法按索书号精确命中

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import delete


@pytest.fixture
def admin_headers(client):
    """管理员登录请求头"""
    resp = client.post(
        "/api/v1/auth/login", data={"username": "admin", "password": "123456"}
    )
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


class TestAdminBookIdentifiers:
    """管理端创建与更新图书的编号字段"""

    def test_create_accepts_and_returns_identifiers(self, client, admin_headers):
        """创建图书接受并回显 marc_no 与 call_no"""
        body = {
            "title": "测试编号书",
            "author": "测试",
            "status": "available",
            "marc_no": "TESTMARC9001",
            "call_no": "I247.5/TEST9001",
        }
        resp = client.post("/api/v1/admin/books", json=body, headers=admin_headers)
        assert resp.status_code == 201, resp.text
        created = resp.json()
        try:
            assert created["marc_no"] == "TESTMARC9001"
            assert created["call_no"] == "I247.5/TEST9001"
        finally:
            client.delete(f"/api/v1/admin/books/{created['id']}", headers=admin_headers)

    def test_new_book_is_findable_by_call_no(self, client, admin_headers):
        """新建图书可按索书号与记录号检索到"""
        body = {
            "title": "索书号检索验证书",
            "status": "available",
            "marc_no": "TESTMARC9002",
            "call_no": "TP311.5/TEST9002",
        }
        created = client.post(
            "/api/v1/admin/books", json=body, headers=admin_headers
        ).json()
        try:
            by_call = client.get(
                "/api/v1/books/search",
                params={"q": "TP311.5/TEST9002"},
                headers=admin_headers,
            ).json()
            assert by_call["total"] >= 1
            assert "索书号检索验证书" in [b["title"] for b in by_call["items"]]

            by_marc = client.get(
                "/api/v1/books/search",
                params={"q": "TESTMARC9002"},
                headers=admin_headers,
            ).json()
            assert by_marc["total"] >= 1
        finally:
            client.delete(f"/api/v1/admin/books/{created['id']}", headers=admin_headers)

    def test_blank_marc_no_does_not_collide(self, client, admin_headers):
        """空字符串编号归一为 NULL，不撞唯一索引"""
        ids = []
        try:
            for title in ("空编号书甲", "空编号书乙"):
                resp = client.post(
                    "/api/v1/admin/books",
                    json={
                        "title": title,
                        "status": "available",
                        "marc_no": "",
                        "call_no": "",
                    },
                    headers=admin_headers,
                )
                assert resp.status_code == 201, f"{title}: {resp.text}"
                ids.append(resp.json()["id"])
                assert resp.json()["marc_no"] is None
            assert len(set(ids)) == 2
        finally:
            for book_id in ids:
                client.delete(f"/api/v1/admin/books/{book_id}", headers=admin_headers)

    def test_update_can_set_identifiers(self, client, admin_headers):
        """更新端点可为已有图书补录编号"""
        created = client.post(
            "/api/v1/admin/books",
            json={"title": "待补编号的书", "status": "available"},
            headers=admin_headers,
        ).json()
        try:
            updated = client.put(
                f"/api/v1/admin/books/{created['id']}",
                json={"call_no": "B222.22/TEST9003", "marc_no": "TESTMARC9003"},
                headers=admin_headers,
            )
            assert updated.status_code == 200, updated.text
            assert updated.json()["call_no"] == "B222.22/TEST9003"
        finally:
            client.delete(f"/api/v1/admin/books/{created['id']}", headers=admin_headers)

    def test_update_with_null_keeps_existing_identifiers(self, client, admin_headers):
        """更新提交 null 不清空已有编号（`exclude_none` 语义）"""
        created = client.post(
            "/api/v1/admin/books",
            json={
                "title": "编号保持测试",
                "status": "available",
                "marc_no": "TESTMARC9004",
                "call_no": "K204.2/TEST9004",
            },
            headers=admin_headers,
        ).json()
        try:
            resp = client.put(
                f"/api/v1/admin/books/{created['id']}",
                json={"call_no": None, "marc_no": None, "title": "编号保持测试(改名)"},
                headers=admin_headers,
            )
            assert resp.status_code == 200
            assert resp.json()["call_no"] == "K204.2/TEST9004"
        finally:
            client.delete(f"/api/v1/admin/books/{created['id']}", headers=admin_headers)


def test_update_can_clear_book_location(client, admin_headers):
    """编辑表单清空馆藏位置时，显式 null 必须真正落库"""
    from app.database.models import Location
    from app.database.session import async_session

    async def create_location() -> int:
        """创建测试架位并返回 id"""
        async with async_session() as session:
            location = Location(floor=9, section="测试区", shelf="T-01")
            session.add(location)
            await session.flush()
            location_id = location.id
            await session.commit()
            return location_id

    async def delete_location(location_id: int) -> None:
        """删除测试架位"""
        async with async_session() as session:
            await session.execute(delete(Location).where(Location.id == location_id))
            await session.commit()

    location_id = asyncio.run(create_location())
    created = client.post(
        "/api/v1/admin/books",
        json={
            "title": "位置清空测试",
            "location_id": location_id,
            "status": "available",
        },
        headers=admin_headers,
    ).json()
    try:
        response = client.put(
            f"/api/v1/admin/books/{created['id']}",
            json={"location_id": None},
            headers=admin_headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["location_id"] is None
    finally:
        client.delete(f"/api/v1/admin/books/{created['id']}", headers=admin_headers)
        asyncio.run(delete_location(location_id))


class TestSeedBookIdentifiers:
    """种子书编号的确定性与唯一性"""

    def test_assignment_is_deterministic_and_unique(self):
        """编号按书名确定分配且 marc_no 唯一"""
        from seed_data import assign_book_identifiers

        class FakeBook:
            """只含编号字段的最小图书替身"""

            def __init__(self, title):
                self.title = title
                self.call_no = None
                self.marc_no = None

        books = [FakeBook("三体"), FakeBook("红楼梦"), FakeBook("未知的书")]
        assign_book_identifiers(books)

        assert books[0].call_no == "I247.55/1"
        assert (
            books[1].call_no == "I242.4/2"
        ), "红楼梦应是章回小说 I242.4，不是散文 I267"
        assert books[2].call_no.startswith("Z429"), "未知书名退回综合类而不是崩溃"
        assert len({b.marc_no for b in books}) == 3, "marc_no 必须唯一"


def test_duplicate_marc_no_returns_409(client, admin_headers):
    """唯一约束冲突必须是 409，不能落成 500"""
    first = client.post(
        "/api/v1/admin/books",
        json={"title": "编号占用书", "status": "available", "marc_no": "TESTMARC9091"},
        headers=admin_headers,
    )
    assert first.status_code == 201, first.text
    first_id = first.json()["id"]
    try:
        duplicate = client.post(
            "/api/v1/admin/books",
            json={
                "title": "编号冲突书",
                "status": "available",
                "marc_no": "TESTMARC9091",
            },
            headers=admin_headers,
        )
        assert duplicate.status_code == 409, duplicate.text
    finally:
        client.delete(f"/api/v1/admin/books/{first_id}", headers=admin_headers)


def test_unknown_location_returns_422(client, admin_headers):
    """外键失败要转成 422，而不是 500"""
    response = client.post(
        "/api/v1/admin/books",
        json={"title": "非法位置书", "status": "available", "location_id": 999999},
        headers=admin_headers,
    )
    assert response.status_code == 422, response.text
    created_id = response.json().get("id") if response.status_code == 201 else None
    if created_id:
        client.delete(f"/api/v1/admin/books/{created_id}", headers=admin_headers)


def test_return_keeps_book_borrowed_while_an_overdue_record_exists(
    client, admin_headers
):
    """还书时 still_out 必须同时统计 borrowed 与 overdue"""
    import asyncio
    import sys
    from datetime import date

    from sqlalchemy import delete, select

    from app.database.models import Book, BorrowingRecord, User
    from app.database.session import async_session

    created = client.post(
        "/api/v1/admin/books",
        json={"title": "还书状态测试书", "status": "borrowed", "author": "测试"},
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    book_id = created.json()["id"]

    def _run(coro):
        """按平台选择事件循环运行协程"""
        kwargs = (
            {"loop_factory": asyncio.SelectorEventLoop}
            if sys.platform == "win32"
            else {}
        )
        return asyncio.run(coro, **kwargs)

    async def _insert() -> tuple[int, int]:
        """插入 borrowed 与 overdue 两条借阅记录"""
        async with async_session() as session:
            user_id = (
                await session.execute(
                    select(User.id).where(User.username == "student1")
                )
            ).scalar_one()
            borrowed = BorrowingRecord(
                user_id=user_id,
                book_id=book_id,
                due_date=date.today(),
                status="borrowed",
            )
            overdue = BorrowingRecord(
                user_id=user_id,
                book_id=book_id,
                due_date=date.today(),
                status="overdue",
            )
            session.add_all([borrowed, overdue])
            await session.commit()
            return borrowed.id, overdue.id

    async def _cleanup() -> None:
        """清理测试借阅记录与图书"""
        async with async_session() as session:
            await session.execute(
                delete(BorrowingRecord).where(BorrowingRecord.book_id == book_id)
            )
            await session.execute(delete(Book).where(Book.id == book_id))
            await session.commit()

    borrowed_id, _overdue_id = _run(_insert())
    try:
        response = client.post(
            f"/api/v1/admin/borrowing/{borrowed_id}/return", headers=admin_headers
        )
        assert response.status_code == 200, response.text
        assert response.json()["book_status"] == "borrowed"
    finally:
        _run(_cleanup())
