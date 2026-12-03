"""馆藏总数口径、管理端检索与公开浏览的过滤语义"""

from __future__ import annotations

from sqlalchemy import func, select

from app.database.models import Book
from app.database.session import async_session
from app.services import book_search_service as bss


def _admin_headers(client) -> dict:
    """管理员登录请求头"""
    resp = client.post(
        "/api/v1/auth/login", data={"username": "admin", "password": "123456"}
    )
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _like_count(term: str) -> int:
    """参照语义：单个关键词对五个字段各做一次 LIKE"""
    pattern = f"%{term}%"
    async with async_session() as session:
        return int(
            (
                await session.scalar(
                    select(func.count(Book.id)).where(
                        Book.title.like(pattern)
                        | Book.author.like(pattern)
                        | Book.isbn.like(pattern)
                        | Book.call_no.like(pattern)
                        | Book.marc_no.like(pattern)
                    )
                )
            )
            or 0
        )


async def _author_count(author: str, *, category: str = "") -> int:
    """参照语义：author 是作者包含匹配，category 是精确匹配"""
    async with async_session() as session:
        query = select(func.count(Book.id)).where(Book.author.like(f"%{author}%"))
        if category:
            query = query.where(Book.category == category)
        return int((await session.scalar(query)) or 0)


def test_book_stats_are_consistent(client):
    """馆藏总数不小于已分类数量"""
    resp = client.get("/api/v1/books/stats")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total_books"] >= body["categorized_books"] >= 0


def test_admin_book_search_matches_title_and_identifier(client):
    """管理端检索按书名与 ISBN 都能命中"""
    admin = _admin_headers(client)
    created = client.post(
        "/api/v1/admin/books",
        json={"title": "检索契约测试书", "author": "测试作者", "isbn": "9780000000001"},
        headers=admin,
    )
    assert created.status_code in {200, 201}, created.text
    book = created.json()
    try:
        by_title = client.get(
            "/api/v1/admin/books", params={"q": "检索契约"}, headers=admin
        )
        assert by_title.status_code == 200
        assert any(item["id"] == book["id"] for item in by_title.json()["items"])

        by_isbn = client.get(
            "/api/v1/admin/books", params={"q": "9780000000001"}, headers=admin
        )
        assert by_isbn.status_code == 200
        assert any(item["id"] == book["id"] for item in by_isbn.json()["items"])
    finally:
        client.delete(f"/api/v1/admin/books/{book['id']}", headers=admin)


class TestAdminBookSearchParity:
    """DB-02：管理端检索与公开检索共用 `search_page`，条数与参照语义一致"""

    async def test_admin_search_matches_public_and_old_scan(self, client, admin):
        """单关键词检索条数在管理端、公开端与参照语义间一致"""
        # ≥3 字单关键词走 FTS5 trigram 路径；先重建索引保证路径确定
        assert bss.rebuild_fts_index(force=True) is True
        term = "刘慈欣"
        expected = await _like_count(term)
        assert expected >= 1, "离线测试库应有该作者的图书"
        public = client.get("/api/v1/books", params={"q": term, "size": 100}).json()
        admin_body = client.get(
            "/api/v1/admin/books", params={"q": term, "size": 100}, headers=admin
        ).json()
        assert admin_body["total"] == public["total"] == expected
        assert any(item["author"] == term for item in admin_body["items"])

    async def test_admin_short_query_matches_public_and_old_scan(self, client, admin):
        """2 字查询条数在管理端、公开端与参照语义间一致"""
        # 2 字查询 FTS trigram 不适用，走扫描兜底；两条入口仍须一致
        term = "三体"
        expected = await _like_count(term)
        assert expected >= 1, "离线测试库应有《三体》"
        public = client.get("/api/v1/books", params={"q": term, "size": 100}).json()
        admin_body = client.get(
            "/api/v1/admin/books", params={"q": term, "size": 100}, headers=admin
        ).json()
        assert admin_body["total"] == public["total"] == expected

    async def test_admin_search_covers_call_no(self, client, admin, make_book):
        """索书号 / 记录号检索语义与参照一致（五个字段都能命中）"""
        book = make_book(title="管理端索书号检索书", call_no="ZT001.1/2")
        hit = client.get(
            "/api/v1/admin/books", params={"q": "ZT001.1/2"}, headers=admin
        ).json()
        assert book["id"] in [item["id"] for item in hit["items"]]

    def test_admin_books_without_query_keeps_id_desc(self, client, admin):
        """空关键词保持原契约：按 id 倒序（最新在前）"""
        body = client.get("/api/v1/admin/books?size=50", headers=admin).json()
        ids = [item["id"] for item in body["items"]]
        assert ids == sorted(ids, reverse=True)


class TestBrowseAuthorFilter:
    """DB-03：无关键词浏览的 author 过滤保持作者包含语义，且只扫一遍表"""

    async def test_author_filter_matches_old_semantics(self, client):
        """author 过滤与包含匹配的参照语义一致"""
        author = "刘慈欣"
        expected = await _author_count(author)
        assert expected >= 1, "离线测试库应有该作者的图书"
        body = client.get("/api/v1/books", params={"author": author}).json()
        assert body["total"] == expected
        assert body["items"]
        assert all(author in (item["author"] or "") for item in body["items"])

    async def test_author_and_category_filter_matches_old_semantics(self, client):
        """author 与 category 组合过滤与参照语义一致"""
        expected = await _author_count("刘慈欣", category="fiction")
        body = client.get(
            "/api/v1/books", params={"author": "刘慈欣", "category": "fiction"}
        ).json()
        assert body["total"] == expected

    async def test_offset_overflow_still_returns_total(self, client):
        """翻页越界时窗口查询没有行，total 仍要给出，前端才能算总页数"""
        expected = await _author_count("刘慈欣")
        body = client.get(
            "/api/v1/books", params={"author": "刘慈欣", "page": 99, "size": 20}
        ).json()
        assert body["items"] == []
        assert body["total"] == expected

    async def test_browse_without_filters_returns_full_total(self, client):
        """无过滤浏览返回馆藏总数"""
        async with async_session() as session:
            expected = int((await session.scalar(select(func.count(Book.id)))) or 0)
        body = client.get("/api/v1/books").json()
        assert body["total"] == expected
        assert len(body["items"]) <= 20
