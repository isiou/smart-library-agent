"""Book identifier lookup tests (marc_no / call_no).

Regression guard for a real defect: after the open-data import populated `marc_no`
(453,233 rows) and `call_no` (453,138 rows), the tools still claimed those
identifiers only existed in online mode, ignored the parameters, and fell back to a
fuzzy title match.

These tests create their own book so they pass whether or not `lib-data` has been
imported.
"""

import pytest
from sqlalchemy import delete

from app.database.models import Book
from app.database.session import async_session
from app.tools.book_detail import get_book_detail
from app.tools.book_location import get_book_location
from app.tools.book_search import search_books
from app.tools.common import format_location, identifier_conditions


# Values chosen to be unmistakable and not collide with real catalog data.
TEST_MARC = "TESTMARC0000000000000000000000FF"
TEST_CALL = "ZZ999.99/TTEST"
TEST_TITLE = "测试用书：标识符检索验证"


@pytest.fixture
async def sample_book():
    """Insert a book with known identifiers, then remove it."""
    async with async_session() as session:
        await session.execute(delete(Book).where(Book.marc_no == TEST_MARC))
        await session.commit()
        book = Book(
            marc_no=TEST_MARC,
            call_no=TEST_CALL,
            title=TEST_TITLE,
            author="测试作者",
            publisher="测试出版社",
            category="Z 综合性图书",
            status="available",
        )
        session.add(book)
        await session.commit()
        await session.refresh(book)
        book_id = book.id
    yield book_id
    async with async_session() as session:
        await session.execute(delete(Book).where(Book.id == book_id))
        await session.commit()


class TestIdentifierConditions:
    def test_both_identifiers(self):
        assert len(identifier_conditions("M1", "C1")) == 2

    def test_only_call_no(self):
        assert len(identifier_conditions("", "C1")) == 1

    def test_only_marc_no(self):
        assert len(identifier_conditions("M1")) == 1

    @pytest.mark.parametrize(("marc", "call"), [("", ""), ("  ", "  "), (None, None)])
    def test_none_supplied(self, marc, call):
        assert identifier_conditions(marc, call) == []

    def test_whitespace_is_trimmed_not_dropped(self):
        """粘贴编号时常见首尾空白，应被裁剪而不是当作"未提供"。"""
        assert len(identifier_conditions(" M1 ")) == 1


class TestGetBookLocationByIdentifier:
    async def test_finds_by_call_no(self, sample_book):
        result = await get_book_location.ainvoke({"call_no": TEST_CALL})
        assert TEST_TITLE in result
        assert "未找到" not in result

    async def test_finds_by_marc_no(self, sample_book):
        result = await get_book_location.ainvoke({"marc_no": TEST_MARC})
        assert TEST_TITLE in result
        assert "未找到" not in result

    async def test_does_not_claim_identifiers_are_online_only(self, sample_book):
        """旧文案会声称本地库不含这两类编号，并说"已忽略"。"""
        result = await get_book_location.ainvoke({"call_no": TEST_CALL})
        assert "本地数据库中不含" not in result
        assert "不含这两类编号" not in result
        assert "已忽略" not in result
        assert "仅在 online" not in result

    async def test_identifier_beats_title(self, sample_book):
        """给出错误书名但正确索书号时，应以索书号命中。"""
        result = await get_book_location.ainvoke({"call_no": TEST_CALL, "title": "完全不存在的书名XYZ"})
        assert TEST_TITLE in result

    async def test_falls_back_to_title_and_says_so(self, sample_book):
        """编号未命中但书名正确时，退回书名匹配并明确说明。"""
        result = await get_book_location.ainvoke(
            {"marc_no": "NOSUCHMARC000000000000000000000", "title": TEST_TITLE}
        )
        assert TEST_TITLE in result
        assert "编号未命中" in result

    async def test_missing_identifier_reports_clearly(self, sample_book):
        result = await get_book_location.ainvoke({"call_no": "ZZ000.00/NOPE"})
        assert "未找到" in result
        assert "call_no" in result

    async def test_no_arguments_asks_for_one(self):
        result = await get_book_location.ainvoke({})
        assert "请提供" in result


class TestSearchBooksByIdentifier:
    async def test_finds_by_call_no(self, sample_book):
        result = await search_books.ainvoke({"query": TEST_CALL})
        assert TEST_TITLE in result

    async def test_finds_by_marc_no(self, sample_book):
        result = await search_books.ainvoke({"query": TEST_MARC})
        assert TEST_TITLE in result

    async def test_output_shows_call_no(self, sample_book):
        """结果里要带索书号——读者靠它找书架。"""
        result = await search_books.ainvoke({"query": TEST_CALL})
        assert "索书号" in result
        assert TEST_CALL in result

    async def test_still_finds_by_title(self, sample_book):
        result = await search_books.ainvoke({"query": "测试用书"})
        assert TEST_TITLE in result


class TestMultiKeywordSearch:
    """The tool prompts tell the model to space-separate punctuation; the tools must
    actually split those terms instead of passing one literal ``%a b%`` LIKE."""

    async def test_search_books_matches_terms_across_title_and_author(self, sample_book):
        result = await search_books.ainvoke({"query": "测试用书 测试作者"})
        assert TEST_TITLE in result

    async def test_get_book_detail_matches_space_separated_title(self, sample_book):
        result = await get_book_detail.ainvoke({"title": "测试用书 标识符检索"})
        assert TEST_TITLE in result

    async def test_location_title_fallback_matches_space_separated_title(self, sample_book):
        result = await get_book_location.ainvoke({"title": "测试用书 标识符检索"})
        assert TEST_TITLE in result


class TestShelfAddressFallback:
    """The imported catalog has no Location rows, but Chinese libraries shelve by
    call number — so the call number *is* the shelf address. Returning "位置未录入"
    for 453k records would make get_book_location useless for every real holding."""

    def test_call_no_used_when_no_location(self):
        assert format_location(None, "I247.5/628.99") == "按索书号 I247.5/628.99 排架"

    def test_unknown_without_either(self):
        assert format_location(None) == "未知"
        assert format_location(None, None) == "未知"

    def test_location_row_wins_when_present(self):
        class _Loc:
            floor = 3
            section = "B"
            shelf = "B-12"

        assert format_location(_Loc()) == "3F B区 B-12号书架"

    def test_location_without_parts_falls_back_to_call_no(self):
        class _Empty:
            floor = None
            section = None
            shelf = None

        assert format_location(_Empty(), "I247.5/628") == "按索书号 I247.5/628 排架"

    async def test_location_output_includes_call_no(self, sample_book):
        result = await get_book_location.ainvoke({"call_no": TEST_CALL})
        assert TEST_CALL in result
        # Imported books have no Location row; the tool must still give an address.
        assert "位置信息未录入" not in result

    async def test_location_output_includes_status(self, sample_book):
        """The docstring promises 借阅状态; the output must actually carry it."""
        result = await get_book_location.ainvoke({"call_no": TEST_CALL})
        assert "状态" in result
        assert "可借" in result


class TestHttpBookRoutes:
    """The **HTTP** routes are a separate code path from the tools.

    A re-check caught this: after call-number lookup was added to the `search_books`
    tool, the web UI still returned 0 hits for a call number, because
    `routers/books.py` only matched title/author/ISBN. The agent and the UI must agree.
    """

    def test_search_finds_by_call_no(self, client, sample_book):
        response = client.get("/api/v1/books/search", params={"q": TEST_CALL})
        assert response.status_code == 200
        titles = [b["title"] for b in response.json()["items"]]
        assert TEST_TITLE in titles

    def test_search_finds_by_marc_no(self, client, sample_book):
        response = client.get("/api/v1/books/search", params={"q": TEST_MARC})
        assert response.status_code == 200
        assert TEST_TITLE in [b["title"] for b in response.json()["items"]]

    def test_search_response_exposes_call_no(self, client, sample_book):
        """前端需要 call_no 才能显示索书号与架位。"""
        response = client.get("/api/v1/books/search", params={"q": TEST_CALL})
        book = response.json()["items"][0]
        assert book["call_no"] == TEST_CALL
        assert book["shelf_address"], "shelf_address must not be empty"

    def test_search_still_finds_by_title(self, client, sample_book):
        response = client.get("/api/v1/books/search", params={"q": "测试用书"})
        assert TEST_TITLE in [b["title"] for b in response.json()["items"]]

    def test_location_route_does_not_404_without_location_row(self, client, sample_book):
        """45 万条导入馆藏都没有 Location 行，返回 404 会让前端位置功能整体失效。"""
        response = client.get(f"/api/v1/books/{sample_book}/location")
        assert response.status_code == 200
        assert TEST_CALL in response.json()["description"]

    def test_book_detail_route_exposes_call_no(self, client, sample_book):
        response = client.get(f"/api/v1/books/{sample_book}")
        assert response.status_code == 200
        assert response.json()["call_no"] == TEST_CALL
