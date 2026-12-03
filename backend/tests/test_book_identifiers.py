"""`marc_no` / `call_no` 在 db 与 online 两种模式下都必须生效"""

# 图书工具必须接受 marc_no / call_no 参数，不得忽略编号退回书名模糊匹配

import pytest
from sqlalchemy import delete

from app.database.models import Book
from app.database.session import async_session
from app.tools.book_detail import get_book_detail
from app.tools.book_location import get_book_location
from app.tools.book_search import search_books
from app.tools.common import format_location, identifier_conditions


# 取值刻意做到一眼可辨，且不会与真实书目数据相撞
TEST_MARC = "TESTMARC0000000000000000000000FF"
TEST_CALL = "ZZ999.99/TTEST"
TEST_TITLE = "测试用书：标识符检索验证"


@pytest.fixture
async def sample_book():
    """插入一本编号已知的书，用完删掉"""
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
    """编号查询条件的组合与裁剪"""

    def test_both_identifiers(self):
        """两个编号同时提供时生成两条条件"""
        assert len(identifier_conditions("M1", "C1")) == 2

    def test_only_call_no(self):
        """只提供索书号时生成一条条件"""
        assert len(identifier_conditions("", "C1")) == 1

    def test_only_marc_no(self):
        """只提供记录号时生成一条条件"""
        assert len(identifier_conditions("M1")) == 1

    @pytest.mark.parametrize(("marc", "call"), [("", ""), ("  ", "  "), (None, None)])
    def test_none_supplied(self, marc, call):
        """编号均为空时不生成条件"""
        assert identifier_conditions(marc, call) == []

    def test_whitespace_is_trimmed_not_dropped(self):
        """编号首尾空白被裁剪，不当作未提供"""
        assert len(identifier_conditions(" M1 ")) == 1


class TestGetBookLocationByIdentifier:
    """架位工具的编号查找与回退"""

    async def test_finds_by_call_no(self, sample_book):
        """按索书号命中图书"""
        result = await get_book_location.ainvoke({"call_no": TEST_CALL})
        assert TEST_TITLE in result
        assert "未找到" not in result

    async def test_finds_by_marc_no(self, sample_book):
        """按记录号命中图书"""
        result = await get_book_location.ainvoke({"marc_no": TEST_MARC})
        assert TEST_TITLE in result
        assert "未找到" not in result

    async def test_does_not_claim_identifiers_are_online_only(self, sample_book):
        """工具文案不得声称编号仅在线模式有效"""
        result = await get_book_location.ainvoke({"call_no": TEST_CALL})
        assert "本地数据库中不含" not in result
        assert "不含这两类编号" not in result
        assert "已忽略" not in result
        assert "仅在 online" not in result

    async def test_identifier_beats_title(self, sample_book):
        """书名错误但索书号正确时按索书号命中"""
        result = await get_book_location.ainvoke(
            {"call_no": TEST_CALL, "title": "完全不存在的书名XYZ"}
        )
        assert TEST_TITLE in result

    async def test_falls_back_to_title_and_says_so(self, sample_book):
        """编号未命中时退回书名匹配并明确说明"""
        result = await get_book_location.ainvoke(
            {"marc_no": "NOSUCHMARC000000000000000000000", "title": TEST_TITLE}
        )
        assert TEST_TITLE in result
        assert "编号未命中" in result

    async def test_missing_identifier_reports_clearly(self, sample_book):
        """编号未命中时明确报告未找到的参数"""
        result = await get_book_location.ainvoke({"call_no": "ZZ000.00/NOPE"})
        assert "未找到" in result
        assert "call_no" in result

    async def test_no_arguments_asks_for_one(self):
        """无参数时提示提供编号或书名"""
        result = await get_book_location.ainvoke({})
        assert "请提供" in result


class TestSearchBooksByIdentifier:
    """检索工具的编号查找"""

    async def test_finds_by_call_no(self, sample_book):
        """按索书号命中图书"""
        result = await search_books.ainvoke({"query": TEST_CALL})
        assert TEST_TITLE in result

    async def test_finds_by_marc_no(self, sample_book):
        """按记录号命中图书"""
        result = await search_books.ainvoke({"query": TEST_MARC})
        assert TEST_TITLE in result

    async def test_output_shows_call_no(self, sample_book):
        """检索结果携带索书号"""
        result = await search_books.ainvoke({"query": TEST_CALL})
        assert "索书号" in result
        assert TEST_CALL in result

    async def test_still_finds_by_title(self, sample_book):
        """书名关键词仍能命中"""
        result = await search_books.ainvoke({"query": "测试用书"})
        assert TEST_TITLE in result


class TestMultiKeywordSearch:
    """标题多关键词按空格拆词并跨字段 AND"""

    async def test_search_books_matches_terms_across_title_and_author(
        self, sample_book
    ):
        """检索工具跨书名与作者命中多关键词"""
        result = await search_books.ainvoke({"query": "测试用书 测试作者"})
        assert TEST_TITLE in result

    async def test_get_book_detail_matches_space_separated_title(self, sample_book):
        """详情工具按空格分词的书名命中"""
        result = await get_book_detail.ainvoke({"title": "测试用书 标识符检索"})
        assert TEST_TITLE in result

    async def test_location_title_fallback_matches_space_separated_title(
        self, sample_book
    ):
        """架位工具的书名回退按空格分词命中"""
        result = await get_book_location.ainvoke({"title": "测试用书 标识符检索"})
        assert TEST_TITLE in result


class TestShelfAddressFallback:
    """没有架位记录时回退为索书号"""

    def test_call_no_used_when_no_location(self):
        """无架位行时显示按索书号排架"""
        assert format_location(None, "I247.5/628.99") == "按索书号 I247.5/628.99 排架"

    def test_unknown_without_either(self):
        """架位与索书号都缺时显示未知"""
        assert format_location(None) == "未知"
        assert format_location(None, None) == "未知"

    def test_location_row_wins_when_present(self):
        """有架位行时优先显示楼层、分区与架号"""

        class _Loc:
            """字段齐全的架位替身"""

            floor = 3
            section = "B"
            shelf = "B-12"

        assert format_location(_Loc()) == "3F B区 B-12号书架"

    def test_location_without_parts_falls_back_to_call_no(self):
        """架位字段全空时回退索书号"""

        class _Empty:
            """字段全空的架位替身"""

            floor = None
            section = None
            shelf = None

        assert format_location(_Empty(), "I247.5/628") == "按索书号 I247.5/628 排架"

    async def test_location_output_includes_call_no(self, sample_book):
        """架位工具输出携带索书号"""
        result = await get_book_location.ainvoke({"call_no": TEST_CALL})
        assert TEST_CALL in result
        # 导入的书目没有 Location 行，工具仍要给出一个地址
        assert "位置信息未录入" not in result

    async def test_location_output_includes_status(self, sample_book):
        """架位工具输出携带借阅状态"""
        result = await get_book_location.ainvoke({"call_no": TEST_CALL})
        assert "状态" in result
        assert "可借" in result


class TestHttpBookRoutes:
    """HTTP 端点与工具给出一致的编号检索结果"""

    # 网页检索同样要匹配索书号与记录号，不能只匹配书名、作者与 ISBN

    def test_search_finds_by_call_no(self, client, sample_book):
        """检索端点按索书号命中"""
        response = client.get("/api/v1/books/search", params={"q": TEST_CALL})
        assert response.status_code == 200
        titles = [b["title"] for b in response.json()["items"]]
        assert TEST_TITLE in titles

    def test_search_finds_by_marc_no(self, client, sample_book):
        """检索端点按记录号命中"""
        response = client.get("/api/v1/books/search", params={"q": TEST_MARC})
        assert response.status_code == 200
        assert TEST_TITLE in [b["title"] for b in response.json()["items"]]

    def test_search_response_exposes_call_no(self, client, sample_book):
        """检索响应暴露 call_no 与 shelf_address"""
        response = client.get("/api/v1/books/search", params={"q": TEST_CALL})
        book = response.json()["items"][0]
        assert book["call_no"] == TEST_CALL
        assert book["shelf_address"], "shelf_address must not be empty"

    def test_search_still_finds_by_title(self, client, sample_book):
        """检索端点仍可按书名命中"""
        response = client.get("/api/v1/books/search", params={"q": "测试用书"})
        assert TEST_TITLE in [b["title"] for b in response.json()["items"]]

    def test_location_route_does_not_404_without_location_row(
        self, client, sample_book
    ):
        """无 Location 行时架位端点仍返回 200"""
        response = client.get(f"/api/v1/books/{sample_book}/location")
        assert response.status_code == 200
        assert TEST_CALL in response.json()["description"]

    def test_book_detail_route_exposes_call_no(self, client, sample_book):
        """详情端点暴露 call_no"""
        response = client.get(f"/api/v1/books/{sample_book}")
        assert response.status_code == 200
        assert response.json()["call_no"] == TEST_CALL
