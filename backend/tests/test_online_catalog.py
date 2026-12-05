"""在线 OPAC 目录的解析、工具、描述与公开端点守卫"""

from __future__ import annotations

import pytest

from app.schemas.catalog import (
    CatalogBook,
    CatalogFacet,
    CatalogFacetItem,
    CatalogHolding,
    CatalogSearchResult,
)
from app.services.catalog_fields import normalize_search_field, opac_field_code
from app.services.catalog_service import (
    CatalogError,
    CatalogUnavailableError,
    _build_search_body,
    _parse_holdings,
    _parse_item_page,
    _parse_pub,
    _parse_search_response,
)


ITEM_HTML = """
<html><body>
<p id="marc">MARC状态：审校 文献类型：中文图书 浏览次数：6</p>
<dl class="booklist"><dt>题名/责任者:</dt><dd>人工智能应用基础/人工智能教材编写组编</dd></dl>
<dl class="booklist"><dt>出版发行项:</dt><dd>北京:国防工业出版社,2025</dd></dl>
<dl class="booklist"><dt>ISBN及定价:</dt><dd>978-7-118-13847-4/CNY58.00</dd></dl>
<dl class="booklist"><dt>载体形态项:</dt><dd>xiii, 229页:图;24cm</dd></dl>
<dl class="booklist"><dt>丛编项:</dt><dd>人工智能系列教材</dd></dl>
<dl class="booklist"><dt>学科主题:</dt><dd>人工智能-教材</dd></dl>
<dl class="booklist"><dt>中图法分类号:</dt><dd>TP18</dd></dl>
<dl class="booklist"><dt>提要文摘附注:</dt><dd>本书涵盖人工智能的基础理论与核心技术。</dd></dl>
<table id="item">
  <tr class="greytext1"><td>索书号</td><td>条码号</td><td>年卷期</td><td>馆藏地</td><td>书刊状态</td><td>还书位置</td></tr>
  <tr class="whitetext">
    <td>TP18/1574</td><td>JG00620015</td><td>&nbsp;</td>
    <td title="嘉庚中文书库"><img src="x" />嘉庚中文书库</span> 四楼嘉庚新书50架</td>
    <td><font color="green">可借</font></td><td>嘉庚中文书库</td>
  </tr>
</table>
<script>document.title = "人工智能应用基础";</script>
</body></html>
"""

AJAX_HOLDINGS_HTML = """
<table width="100%" id="item">
  <tr class="greytext1"><td>索书号</td><td>条码号</td><td>年卷期</td><td>馆藏地</td><td>书刊状态</td></tr>
  <tr class="whitetext">
    <td>I247.55/286</td><td>JG0001</td><td>&nbsp;</td>
    <td title="嘉庚中文书库"><img src="x" />嘉庚中文书库</span> 三楼中文书库12架</td>
    <td><font color="green">可借</font></td>
  </tr>
</table>
"""


class TestCatalogFields:
    """校验检索字段映射与 OPAC 请求体构造"""

    def test_known_fields_map_to_opac_codes(self):
        """校验已知检索字段映射为 OPAC 字段代码"""
        assert normalize_search_field("题名") == "title"
        assert opac_field_code("title") == "02"
        assert opac_field_code("isbn") == "05"
        assert opac_field_code("call_no") == "08"
        assert opac_field_code("marc_no") == "any"

    def test_unknown_field_falls_back_to_any(self):
        """校验未知字段回退为任意字段检索"""
        assert normalize_search_field("not-a-field") == "any"

    def test_build_body_uses_page_and_sort(self):
        """校验请求体携带字段代码、页码与排序参数"""
        body = _build_search_body(
            "人工智能",
            field="call_no",
            page=2,
            page_size=20,
            sort_field="pub_year",
            sort_type="asc",
            filters=[],
        )
        assert body["searchWords"][0]["fieldList"][0]["fieldCode"] == "08"
        assert body["pageCount"] == 2
        assert body["sortField"] == "pubYear"
        assert body["sortType"] == "asc"


class TestCatalogParsing:
    """校验 OPAC 详情页、馆藏与检索响应的解析"""

    def test_parse_item_page_fields_and_title(self):
        """解析详情页的书名、作者与出版项等书目字段"""
        book = _parse_item_page(ITEM_HTML, "0004661997")
        assert book is not None
        assert book.title == "人工智能应用基础"
        assert book.author == "人工智能教材编写组编"
        assert book.publisher == "国防工业出版社"
        assert book.pub_year == "2025"
        assert book.isbn == "978-7-118-13847-4"
        assert book.category == "TP18"
        assert book.doc_type == "中文图书"
        assert book.description.startswith("本书涵盖")
        assert book.call_no == ""

    def test_parse_holdings_keeps_shelf_and_status(self):
        """解析馆藏并保留馆藏地、架位、索书号与借阅状态"""
        holdings = _parse_holdings(AJAX_HOLDINGS_HTML)
        assert len(holdings) == 1
        holding = holdings[0]
        assert holding.location == "嘉庚中文书库"
        assert holding.shelf == "三楼中文书库12架"
        assert holding.call_no == "I247.55/286"
        assert holding.status == "可借"
        assert holding.return_location == ""

    def test_parse_item_page_returns_none_for_not_found(self):
        """将题名为空的页面判定为记录不存在"""
        html = """
        <html><body>
        <dl class="booklist"><dt></dt><dd></dd></dl>
        <p>请访问厦门大学图书馆书目检索系统查询</p>
        <script>document.title = "";</script>
        </body></html>
        """
        assert _parse_item_page(html, "0000000000") is None

    def test_parse_item_page_keeps_valid_record_without_holdings(self):
        """无复本记录带提示时仍判定为有效记录"""
        html = """
        <dl class="booklist"><dt>题名/责任者:</dt><dd>陈嘉庚与集美鳌园/黄顺通著</dd></dl>
        <table id="item">
          <tr class="greytext1"><td>此书刊没有复本</td></tr>
          <tr class="whitetext">
            <td><a href="http://catalog.xmu.edu.cn/opac/">请访问厦门大学图书馆书目检索系统查询</a></td>
          </tr>
        </table>
        <script>document.title = "陈嘉庚与集美鳌园";</script>
        """
        book = _parse_item_page(html, "0004159576")
        assert book is not None
        assert book.title == "陈嘉庚与集美鳌园"
        assert book.author == "黄顺通著"

    def test_parse_pub_splits_publisher_and_year(self):
        """拆分出版发行项并在缺失年份时留空"""
        assert _parse_pub("北京:国防工业出版社,2025") == ("国防工业出版社", "2025")
        assert _parse_pub("北京:国防工业出版社") == ("国防工业出版社", "")
        assert _parse_pub("") == ("", "")

    def test_parse_search_response_raises_on_app_error(self):
        """校验带 err 的应用层错误抛出 CatalogError"""
        with pytest.raises(CatalogError, match="在线目录检索失败"):
            _parse_search_response({"err": True, "errMsg": "检索失败，参数错误"}, page=1, page_size=20)

    def test_parse_search_response_includes_facets(self):
        """解析检索响应的条目与分面统计并补齐记录号前导零"""
        data = {
            "total": 1,
            "content": [
                {
                    "marcRecNo": "4661997",
                    "title": "人工智能应用基础",
                    "author": "人工智能教材编写组编",
                    "publisher": "国防工业出版社",
                    "pubYear": "2025",
                    "isbn": "978-7-118-13847-4",
                    "callNo": "TP18/1574",
                    "docTypeName": "中文图书",
                }
            ],
            "facetsList": [
                {
                    "id": "subjectFacet",
                    "label": "主题词",
                    "facetList": [{"code": "人工智能", "name": "人工智能", "count": 1}],
                }
            ],
        }
        result = _parse_search_response(data, page=1, page_size=20)
        assert result.total == 1
        assert result.items[0].marc_no == "0004661997"
        assert result.items[0].call_no == "TP18/1574"
        assert result.facets[0].items[0].count == 1


def _fake_book(holdings: list[CatalogHolding] | None = None) -> CatalogBook:
    """构造带指定复本的样例书目"""
    return CatalogBook(
        id="0004661997",
        marc_no="0004661997",
        title="人工智能应用基础",
        author="人工智能教材编写组编",
        publisher="国防工业出版社",
        pub_year="2025",
        isbn="978-7-118-13847-4",
        call_no="TP18/1574",
        category="TP18",
        doc_type="中文图书",
        description="本书涵盖人工智能的基础理论与核心技术。",
        holdings=holdings or [],
        total_holdings=len(holdings or []),
        available_holdings=sum(1 for item in (holdings or []) if "可借" in item.status),
    )


def _fake_result() -> CatalogSearchResult:
    """构造含单条书目与分面的检索结果"""
    return CatalogSearchResult(
        items=[_fake_book()],
        total=1,
        page=1,
        size=20,
        facets=[
            CatalogFacet(
                id="subjectFacet",
                label="主题词",
                items=[CatalogFacetItem(code="人工智能", name="人工智能", count=1)],
            )
        ],
    )


class TestOnlineBookTools:
    """在线模式下书目工具的输出契约"""

    @pytest.fixture
    def online_tools(self, monkeypatch):
        """把书目工具切到在线模式并替换 `CatalogService` 响应"""
        from app.services.catalog_service import CatalogService
        from app.tools import book_detail, book_location, book_recommend, book_search

        for module in (book_search, book_detail, book_location, book_recommend):
            monkeypatch.setattr(module, "is_online_mode", lambda: True)

        async def fake_search(*args, **kwargs):
            """fake检索信息"""
            return _fake_result()

        async def fake_detail(*args, **kwargs):
            """fake详情信息

            Args:
                args: 参数参数
                kwargs: 参数参数

            Returns:
                处理结果
            """
            return _fake_book(
                [
                    CatalogHolding(
                        call_no="TP18/1574",
                        barcode="JG00620015",
                        location="嘉庚中文书库",
                        shelf="四楼嘉庚新书50架",
                        status="可借",
                    )
                ]
            )

        monkeypatch.setattr(CatalogService, "search_books", fake_search)
        monkeypatch.setattr(CatalogService, "get_detail", fake_detail)
        monkeypatch.setattr(CatalogService, "get_holdings", lambda *args, **kwargs: _async_value([]))
        return book_search, book_detail, book_location, book_recommend

    async def test_search_output_includes_marc_no(self, online_tools):
        """在线检索输出包含书目记录号 `marc_no`"""
        book_search, *_ = online_tools
        result = await book_search.search_books.ainvoke({"query": "人工智能", "field": "title"})
        assert "在线目录命中" in result
        assert "marc_no: 0004661997" in result

    async def test_detail_output_includes_holdings(self, online_tools):
        """在线详情输出包含馆藏地与借阅状态"""
        _, book_detail, *_ = online_tools
        result = await book_detail.get_book_detail.ainvoke({"marc_no": "0004661997"})
        assert "人工智能应用基础" in result
        assert "馆藏" in result
        assert "嘉庚中文书库" in result
        assert "可借" in result
        assert "书目记录号: 0004661997" in result

    async def test_location_output_includes_status(self, online_tools):
        """在线位置输出同时给出索书号与借阅状态"""
        _, _, book_location, _ = online_tools
        result = await book_location.get_book_location.ainvoke({"marc_no": "0004661997"})
        assert "在线馆藏" in result
        assert "可借" in result
        assert "TP18/1574" in result

    async def test_recommend_output_includes_marc_no(self, online_tools):
        """在线推荐输出包含书目记录号 `marc_no`"""
        *_, book_recommend = online_tools
        result = await book_recommend.recommend_books.ainvoke({"preferences": "人工智能"})
        assert "人工智能应用基础" in result
        assert "marc_no: 0004661997" in result


class TestOnlineDescriptions:
    """工具描述随数据源模式切换"""

    def test_online_registry_descriptions_are_mode_specific(self, monkeypatch):
        """online 与 db 模式下注册表里的工具描述各自对应"""
        from app.tools.registry import ToolRegistry

        monkeypatch.setattr("app.tools.common.BOOK_DATA_SOURCE", "online")
        ToolRegistry.initialize_defaults()
        descriptions = {tool.name: tool.description for tool in ToolRegistry.get_all()}
        assert "在线 OPAC" in descriptions["search_books"]
        assert "馆藏" in descriptions["get_book_location"]
        assert "入藏日期" in descriptions["recommend_books"]

        monkeypatch.setattr("app.tools.common.BOOK_DATA_SOURCE", "db")
        ToolRegistry.initialize_defaults()
        descriptions = {tool.name: tool.description for tool in ToolRegistry.get_all()}
        assert "在线 OPAC" not in descriptions["search_books"]


class TestCatalogRouter:
    """在线目录公开端点的行为与错误映射"""

    def test_config_reports_online_mode(self, client, monkeypatch):
        """配置端点报告在线模式与可用检索字段"""
        monkeypatch.setattr("app.routers.catalog.is_online_mode", lambda: True)
        response = client.get("/api/v1/catalog/config")
        assert response.status_code == 200
        body = response.json()
        assert body["source"] == "online"
        assert body["online"] is True
        assert any(item["code"] == "isbn" for item in body["search_fields"])

    def test_search_requires_keyword(self, client, monkeypatch):
        """无关键词的在线检索返回 400"""
        monkeypatch.setattr("app.routers.catalog.is_online_mode", lambda: True)
        response = client.get("/api/v1/catalog/search")
        assert response.status_code == 400

    def test_search_returns_catalog_result(self, client, monkeypatch):
        """在线检索端点返回带记录号的检索结果"""
        from app.services.catalog_service import CatalogService

        async def fake_search(*args, **kwargs):
            """fake检索信息"""
            return _fake_result()

        monkeypatch.setattr("app.routers.catalog.is_online_mode", lambda: True)
        monkeypatch.setattr(CatalogService, "search_books", fake_search)
        response = client.get("/api/v1/catalog/search", params={"q": "人工智能", "field": "title"})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total"] == 1
        assert body["items"][0]["marc_no"] == "0004661997"

    def test_detail_returns_holdings(self, client, monkeypatch):
        """详情端点返回复本及其借阅状态"""
        from app.services.catalog_service import CatalogService

        async def fake_detail(*args, **kwargs):
            """fake详情信息"""
            return _fake_book(
                [
                    CatalogHolding(
                        call_no="TP18/1574",
                        location="嘉庚中文书库",
                        shelf="四楼嘉庚新书50架",
                        status="可借",
                    )
                ]
            )

        monkeypatch.setattr("app.routers.catalog.is_online_mode", lambda: True)
        monkeypatch.setattr(CatalogService, "get_detail", fake_detail)
        response = client.get("/api/v1/catalog/books/0004661997")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["holdings"][0]["status"] == "可借"

    def test_online_guard_rejects_db_mode(self, client, monkeypatch):
        """db 模式下在线目录端点返回 409"""
        monkeypatch.setattr("app.routers.catalog.is_online_mode", lambda: False)
        response = client.get("/api/v1/catalog/search", params={"q": "人工智能"})
        assert response.status_code == 409

    def test_unavailable_maps_to_503(self, client, monkeypatch):
        """OPAC 不可用异常映射为 503"""
        from app.services.catalog_service import CatalogService

        async def failing_search(*args, **kwargs):
            """failing检索信息"""
            raise CatalogUnavailableError("在线目录暂时不可用")

        monkeypatch.setattr("app.routers.catalog.is_online_mode", lambda: True)
        monkeypatch.setattr(CatalogService, "search_books", failing_search)
        response = client.get("/api/v1/catalog/search", params={"q": "人工智能"})
        assert response.status_code == 503


async def _async_value(value):
    """把普通值包装成协程返回"""
    return value


def test_catalog_rate_limit_uses_authenticated_identity(client, admin, monkeypatch):
    """登录用户按账号限流；游客仍按 IP（传 None）"""
    from app.routers import catalog
    from app.services.catalog_service import CatalogService

    captured: dict = {}

    def fake_check(request, user, **kwargs):
        """fake检查信息"""
        captured["user"] = user
        return None

    async def fake_search(*args, **kwargs):
        """fake检索信息"""
        return _fake_result()

    monkeypatch.setattr(catalog.rate_limit, "check", fake_check)
    monkeypatch.setattr("app.routers.catalog.is_online_mode", lambda: True)
    monkeypatch.setattr(CatalogService, "search_books", fake_search)

    response = client.get("/api/v1/catalog/search", params={"q": "人工智能"}, headers=admin)
    assert response.status_code == 200, response.text
    assert captured["user"] is not None

    captured.clear()
    response = client.get("/api/v1/catalog/search", params={"q": "人工智能"})
    assert response.status_code == 200, response.text
    assert captured["user"] is None


class TestHoldingsCache:
    """复本查询的进程内缓存：命中不触底、记录号互不串、失败不缓存"""

    def test_holdings_are_cached_per_record(self, client, monkeypatch):
        """复本按记录号缓存，同一记录号只请求 OPAC 一次"""
        from app.routers import catalog
        from app.services.catalog_service import CatalogService

        catalog._holdings_cache.clear()
        monkeypatch.setattr("app.routers.catalog.is_online_mode", lambda: True)
        calls: list[str] = []

        async def fake_holdings(marc_no, *args, **kwargs):
            """fakeholdings信息"""
            calls.append(marc_no)
            return [
                CatalogHolding(
                    call_no=f"TP18/{marc_no}",
                    location="嘉庚中文书库",
                    shelf="四楼嘉庚新书50架",
                    status="可借",
                )
            ]

        monkeypatch.setattr(CatalogService, "get_holdings", fake_holdings)

        first = client.get("/api/v1/catalog/books/0004661997/holdings")
        assert first.status_code == 200, first.text
        second = client.get("/api/v1/catalog/books/0004661997/holdings")
        assert second.status_code == 200, second.text
        assert second.json() == first.json()
        # 同一记录号只触底一次
        assert calls == ["0004661997"]

        # 不同记录号各走各的缓存
        third = client.get("/api/v1/catalog/books/0004661998/holdings")
        assert third.status_code == 200
        assert third.json()[0]["call_no"] == "TP18/0004661998"
        assert calls == ["0004661997", "0004661998"]

        # 记录号按字符串原串做 key：前导零不同的串是不同条目，不能互串
        fourth = client.get("/api/v1/catalog/books/4661997/holdings")
        assert fourth.status_code == 200
        assert calls == ["0004661997", "0004661998", "4661997"]

        catalog._holdings_cache.clear()

    def test_failed_holdings_are_not_cached(self, client, monkeypatch):
        """失败不进缓存：一次 OPAC 抖动不能放大成 30 秒错误"""
        from app.routers import catalog
        from app.services.catalog_service import CatalogService, CatalogUnavailableError

        catalog._holdings_cache.clear()
        monkeypatch.setattr("app.routers.catalog.is_online_mode", lambda: True)
        state = {"fail": True}

        async def flaky(marc_no, *args, **kwargs):
            """flaky信息"""
            if state["fail"]:
                raise CatalogUnavailableError("在线目录暂时不可用")
            return []

        monkeypatch.setattr(CatalogService, "get_holdings", flaky)
        failed = client.get("/api/v1/catalog/books/0004661999/holdings")
        assert failed.status_code == 503
        state["fail"] = False
        recovered = client.get("/api/v1/catalog/books/0004661999/holdings")
        assert recovered.status_code == 200, recovered.text
        catalog._holdings_cache.clear()
