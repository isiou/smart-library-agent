"""热门榜与官网书单的解析、同步、公开端点与工具"""

from __future__ import annotations

from app.schemas.catalog import CatalogHighlightItem
from app.services.catalog_highlight_service import (
    HighlightGroupSpec,
    _parse_hot_searches,
    _parse_library_home,
    _parse_new_books,
    _parse_opac_table,
)


OPAC_BORROW_HTML = """
<table class="table_line">
  <tr><td></td><td>题名</td><td>责任者</td><td>出版信息</td><td>索书号</td><td>馆藏</td><td>借阅册次</td><td>借阅比</td></tr>
  <tr>
    <td>1</td><td><a href="../opac/item.php?marc_no=0000000001">测试热门书</a></td>
    <td>测试作者</td><td>测试出版社 2024</td><td>I1/1</td><td>2</td><td>9</td><td>1.8</td>
  </tr>
</table>
"""

OPAC_SCORE_HTML = """
<table class="table_line">
  <tr><td></td><td>题名</td><td>责任者</td><td>出版信息</td><td>索书号</td><td>总体评价</td><td>评价人次</td></tr>
  <tr>
    <td>1</td><td><a href="../opac/item.php?marc_no=0000000002">高分书</a></td>
    <td>作者</td><td>出版社 2023</td><td>A1/2</td>
    <td><img src="../tpl/images/star5.gif" /></td><td>88</td>
  </tr>
</table>
"""

SEARCH_HTML = """
<table><tr>
<td><a href="ajax_adv_jump.php?q0=abc">人工智能 (10)</a></td>
<td><a href="ajax_adv_jump.php?q0=def">机器学习 (8)</a></td>
</tr></table>
"""

LIBRARY_HOME = """
<div class="book-tab-content active" id="jtbd">
  <div class="book-card"><a href="http://catalog.xujc.com/opac/item.php?marc_no=0000000001">
    <img src="/cover/first.png" /></a>
    <div class="book-info"><div class="book-title">夜晚的潜水艇</div>
    <div class="book-author">作者：陈春成 著</div>
    <div class="book-meta"><span>索书号：I247.7/1</span><span>出版社：测试出版社</span></div></div>
  </div>
</div>
"""

LIBRARY_ARTICLE = """
<div class="book-tab-content" id="recommend">
  <div class="book-card"><a href="https://library.xujc.com/2026/0101/c1a1/page.htm">
    <img src="/cover/article.png" /></a>
    <div class="book-info"><div class="book-title">遇见Book！丨一篇文章</div>
    <div class="book-author">作者：</div>
    <div class="book-meta"><span>索书号：</span><span>出版社：</span></div></div>
  </div>
</div>
"""

NEW_BOOKS = """
<ul class="NUDT-list05">
  <li><div class="item-txt06"><h3><a href="/2026/0101/c1a1/page.htm">新书快报丨测试</a></h3>
  <span class="item-date06">2026-01-01</span></div></li>
</ul>
"""


class TestHighlightParsers:
    """OPAC 与官网各栏目的 HTML 解析"""

    def test_parse_borrow_table(self):
        """解析热门借阅表格的字段"""
        spec = HighlightGroupSpec(
            "opac", "borrow", "热门借阅", "", "https://example.test", ""
        )
        items = _parse_opac_table(OPAC_BORROW_HTML, spec)
        assert len(items) == 1
        item = items[0]
        assert item["rank"] == 1
        assert item["title"] == "测试热门书"
        assert item["marc_no"] == "0000000001"
        assert item["metric_name"] == "借阅册次"
        assert item["metric_value"] == "9"
        assert item["publisher"] == "测试出版社"
        assert item["published_at"] == "2024"

    def test_parse_score_table_reads_star_image(self):
        """从评分表格读出星级与评价人次"""
        spec = HighlightGroupSpec(
            "opac", "score", "热门评分", "", "https://example.test", ""
        )
        items = _parse_opac_table(OPAC_SCORE_HTML, spec)
        assert items[0]["metric_name"] == "总体评价"
        assert items[0]["metric_value"] == "5 星"
        assert items[0]["extra"]["rating_count"] == "88"

    def test_parse_hot_searches(self):
        """解析热门检索词与次数"""
        spec = HighlightGroupSpec(
            "opac", "search", "热门检索词", "", "https://example.test", ""
        )
        items = _parse_hot_searches(SEARCH_HTML, spec)
        assert [item["title"] for item in items] == ["人工智能", "机器学习"]
        assert items[0]["metric_value"] == "10"
        assert items[0]["item_type"] == "search"

    def test_parse_library_home_book_card(self):
        """解析官网首页的图书卡片"""
        parsed = _parse_library_home(LIBRARY_HOME)
        item = parsed["borrow_ranking"][0]
        assert item["title"] == "《夜晚的潜水艇》"
        assert item["author"] == "陈春成 著"
        assert item["call_no"] == "I247.7/1"
        assert item["marc_no"] == "0000000001"
        assert item["cover_url"] == "https://library.xujc.com/cover/first.png"

    def test_parse_library_article_is_not_a_book(self):
        """官网文章标为 article，不伪造书目字段"""
        parsed = _parse_library_home(LIBRARY_ARTICLE)
        item = parsed["award"][0]
        assert item["item_type"] == "article"
        assert item["marc_no"] == ""
        assert item["title"].startswith("遇见Book")

    def test_parse_new_books_article(self):
        """新书快报解析为带日期的文章"""
        spec = HighlightGroupSpec(
            "library",
            "new_books",
            "新书快报",
            "",
            "https://library.xujc.com/wjwyxs/list.htm",
            "",
        )
        items = _parse_new_books(NEW_BOOKS, spec)
        assert items[0]["title"] == "新书快报丨测试"
        assert items[0]["item_type"] == "article"
        assert items[0]["published_at"] == "2026-01-01"


class TestHighlightSyncAndAPI:
    """后台同步任务与公开端点读取"""

    def test_sync_and_public_api(self, client, monkeypatch, wait_for_task):
        """同步成功后公开端点可读，失败时保留旧快照"""
        import app.services.catalog_highlight_service as service
        from app.routers import admin as admin_router

        # conftest 强制 off；按仓库先例改路由模块的 ONLINE_DATA_ENABLED 验证 on 路径
        monkeypatch.setattr(admin_router, "ONLINE_DATA_ENABLED", True)

        async def fake_fetch(url: str) -> str:
            """按 URL 返回样例 HTML 的抓取桩"""
            if url.endswith("/wjwyxs/list.htm"):
                return NEW_BOOKS
            if "top_lend.php" in url:
                return OPAC_BORROW_HTML
            if "top_score.php" in url:
                return OPAC_SCORE_HTML
            if "top_shelf.php" in url or "top_book.php" in url:
                return OPAC_BORROW_HTML
            if "top100_adv.php" in url:
                return SEARCH_HTML
            if url.rstrip("/") == "https://library.xujc.com":
                # 其余官网栏目没有卡片，允许同步失败并保留空组
                return LIBRARY_HOME
            raise service.CatalogHighlightError("unexpected URL")

        monkeypatch.setattr(service, "_fetch", fake_fetch)
        login = client.post(
            "/api/v1/auth/login", data={"username": "admin", "password": "123456"}
        )
        admin = {"Authorization": f"Bearer {login.json()['access_token']}"}
        # 刷新改为后台任务：202 只表示已受理，结果要按 task_id 取
        refreshed = client.post(
            "/api/v1/admin/catalog/highlights/refresh", headers=admin
        )
        assert refreshed.status_code == 202, refreshed.text
        task = wait_for_task(client, admin, refreshed.json()["task_id"])
        assert task["status"] == "done", task
        results = task["result"]
        assert any(
            row["kind"] == "borrow" and row["status"] == "success" for row in results
        )

        response = client.get("/api/v1/catalog/highlights", params={"limit": 2})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["groups"]
        borrow = next(group for group in body["groups"] if group["kind"] == "borrow")
        assert borrow["items"][0]["marc_no"] == "0000000001"
        assert borrow["items"][0]["metric_value"] == "9"
        assert body["latest_synced_at"].endswith("+08:00")

        async def failing_fetch(url: str) -> str:
            """必然失败的抓取桩"""
            raise service.CatalogHighlightError("upstream unavailable")

        monkeypatch.setattr(service, "_fetch", failing_fetch)
        failed = client.post("/api/v1/admin/catalog/highlights/refresh", headers=admin)
        assert failed.status_code == 202, failed.text
        failed_task = wait_for_task(client, admin, failed.json()["task_id"])
        assert failed_task["status"] == "done", failed_task
        assert all(row["status"] == "error" for row in failed_task["result"])

        still_there = client.get("/api/v1/catalog/highlights", params={"limit": 2})
        assert still_there.status_code == 200
        borrow_after = next(
            group for group in still_there.json()["groups"] if group["kind"] == "borrow"
        )
        assert borrow_after["items"][0]["marc_no"] == "0000000001"

    def test_refresh_requires_admin(self, client):
        """未登录刷新返回 401 或 403"""
        response = client.post("/api/v1/admin/catalog/highlights/refresh")
        assert response.status_code in {401, 403}

    def test_refresh_off_mode_returns_503_with_fixed_copy(self, client, admin):
        """off 模式手动刷新返回 503 且不受理后台任务"""
        # 任务注册表是进程级的，断言只针对本次请求新增的任务
        before = {
            task["id"]
            for task in client.get("/api/v1/admin/tasks", headers=admin).json()
        }
        response = client.post(
            "/api/v1/admin/catalog/highlights/refresh", headers=admin
        )
        assert response.status_code == 503, response.text
        assert response.json()["detail"] == (
            "在线数据模式已关闭，无法刷新热门榜与书单；可在配置中将 ONLINE_DATA_MODE 设为 on 后重试"
        )
        after = {
            task["id"]
            for task in client.get("/api/v1/admin/tasks", headers=admin).json()
        }
        assert not (after - before), "off 模式的手动刷新不应受理任何后台任务"


class TestPopularBooksTool:
    """热门榜工具的输出格式"""

    async def test_formats_group_items(self, monkeypatch):
        """工具输出携带栏目名、书目与指标"""
        from app.tools import book_highlights

        spec = HighlightGroupSpec(
            "opac", "borrow", "热门借阅", "近 3 个月借阅次数", "", ""
        )
        item = CatalogHighlightItem(
            source="opac",
            kind="borrow",
            rank=1,
            marc_no="0000000001",
            title="测试热门书",
            author="测试作者",
            call_no="I1/1",
            metric_name="借阅册次",
            metric_value="9",
        )

        async def fake_load_group_items(session, *, kind, limit):
            """返回固定分组快照的加载桩"""
            return spec, [item], "2026-01-01T00:00:00"

        monkeypatch.setattr(book_highlights, "load_group_items", fake_load_group_items)
        result = await book_highlights.get_book_highlights.ainvoke(
            {"kind": "borrow", "limit": 5}
        )
        assert "热门借阅" in result
        assert "测试热门书" in result
        assert "借阅册次 9" in result
        assert "marc_no 0000000001" in result
