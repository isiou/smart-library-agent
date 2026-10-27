"""「最新消息」栏目（官网资讯同步 + AI 审核发布）。

这一套最容易出的问题是静默失败：抓取成功、端点返回 200、页面上却什么都没有。
下面三条各由一个用例锁住：

1) 回归绊线：`LatestNewsSyncOut` 漏了 `from_attributes`，`/admin/status` 因此直接 500；
2) 同一篇文章挂在多个栏目下 -> `source_url` 唯一约束冲突 -> 整个同步全失败；
3) `DocumentService.generate_text` 不存在（它是模块级函数）-> 审核永远失败，
   消息全部停在待审，而同步本身「成功」。

第 3 条尤其难发现：异常被 `review_pending` 吞掉，日志里只有一行 warning。
"""

from __future__ import annotations

import asyncio
import inspect
import sys
import uuid
from datetime import datetime

from app.services import latest_news_service as svc


def _insert_news(status: str, title: str) -> int:
    """写入一条测试消息，返回 id。"""
    from app.database.models import LatestNews
    from app.database.session import async_session

    async def run() -> int:
        async with async_session() as session:
            row = LatestNews(
                category="latest",
                title=title,
                content="测试正文",
                source_url=f"https://library.xujc.com/test-{uuid.uuid4().hex}/page.htm",
                published_at=datetime.now(),
                status=status,
            )
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return row.id

    kwargs = {"loop_factory": asyncio.SelectorEventLoop} if sys.platform == "win32" else {}
    return asyncio.run(run(), **kwargs)


def _delete_news(ids: list[int]) -> None:
    from sqlalchemy import delete

    from app.database.models import LatestNews
    from app.database.session import async_session

    async def run() -> None:
        async with async_session() as session:
            await session.execute(delete(LatestNews).where(LatestNews.id.in_(ids)))
            await session.commit()

    kwargs = {"loop_factory": asyncio.SelectorEventLoop} if sys.platform == "win32" else {}
    asyncio.run(run(), **kwargs)


def _item(url: str, category: str, title: str = "标题") -> dict:
    return {
        "source_url": url,
        "category": category,
        "title": title,
        "published_at": None,
    }


class TestCrossCategoryDedup:
    """同一篇文章挂在多个栏目下 —— 不去重会让整个同步失败。

    实测：「信息资源建设指导小组」那一篇同时出现在最新资讯 / 通知公告 /
    讲座信息三个列表里。不去重时同一个 `source_url` 被 `session.add()` 两次，
    commit 撞 `UNIQUE constraint failed: latest_news.source_url`，
    一次冲突就让整批消息一条都进不去。
    """

    def test_removes_duplicates_keeping_first(self):
        items = [
            _item("https://library.xujc.com/a/page.htm", "latest"),
            _item("https://library.xujc.com/b/page.htm", "latest"),
            _item("https://library.xujc.com/a/page.htm", "notice"),
            _item("https://library.xujc.com/a/page.htm", "lecture"),
        ]
        result = svc._dedupe_by_url(items)
        urls = [i["source_url"] for i in result]
        assert len(urls) == len(set(urls)), "去重后仍有重复的 source_url"
        assert len(result) == 2

    def test_category_is_the_first_occurrence(self):
        """栏目取最先出现的那个（SOURCES 的顺序），结果必须确定。"""
        items = [
            _item("https://library.xujc.com/a/page.htm", "latest"),
            _item("https://library.xujc.com/a/page.htm", "notice"),
        ]
        assert svc._dedupe_by_url(items)[0]["category"] == "latest"

    def test_order_is_preserved(self):
        items = [
            _item("https://library.xujc.com/1/page.htm", "latest"),
            _item("https://library.xujc.com/2/page.htm", "latest"),
            _item("https://library.xujc.com/3/page.htm", "notice"),
        ]
        urls = [i["source_url"] for i in svc._dedupe_by_url(items)]
        assert urls == [i["source_url"] for i in items], "去重不该打乱顺序"

    def test_empty_is_fine(self):
        assert svc._dedupe_by_url([]) == []

    def test_sync_actually_calls_it(self):
        """抽成函数却忘了调用，等于没修。"""
        source = inspect.getsource(svc.sync_news)
        assert "_dedupe_by_url(listed)" in source, "sync_news 没有调用 _dedupe_by_url"


class TestSyncSchema:
    """`/admin/status` 读的是 ORM 对象，schema 必须接受它们。"""

    def test_sync_out_accepts_orm_objects(self):
        """`from_attributes` 漏了的症状就是这条。

        pydantic 会拒绝 ORM 对象：
        `Input should be a valid dictionary or instance of LatestNewsSyncOut`。
        """
        from datetime import datetime

        from app.database.models import LatestNewsSyncRun
        from app.schemas.latest_news import LatestNewsSyncOut

        run = LatestNewsSyncRun(
            trigger="manual",
            status="completed",
            started_at=datetime(2026, 10, 4, 12, 0),
        )
        run.id = 7
        run.fetched, run.added = 12, 5

        out = LatestNewsSyncOut.model_validate(run)
        assert out.id == 7
        assert out.trigger == "manual"
        assert out.fetched == 12

    def test_stats_accepts_orm_object_directly(self):
        """`last_sync` 直接标注模型类型，调用方不必手工 `model_dump()`。"""
        from datetime import datetime

        from app.database.models import LatestNewsSyncRun
        from app.schemas.latest_news import LatestNewsStatsOut

        run = LatestNewsSyncRun(
            trigger="scheduled",
            status="partial",
            started_at=datetime(2026, 10, 4, 12, 0),
        )
        run.id = 9

        stats = LatestNewsStatsOut(total=3, published=1, pending=1, withdrawn=0, rejected=1, last_sync=run)
        assert stats.last_sync is not None
        assert stats.last_sync.id == 9
        assert stats.last_sync.trigger == "scheduled"

    def test_last_sync_serialises_to_a_nested_object(self):
        """端点要返回对象而不是字符串 —— 前端按字段读。"""
        from datetime import datetime

        from app.database.models import LatestNewsSyncRun
        from app.schemas.latest_news import LatestNewsStatsOut

        run = LatestNewsSyncRun(trigger="manual", status="completed", started_at=datetime(2026, 10, 4))
        run.id = 1
        payload = LatestNewsStatsOut(
            total=0, published=0, pending=0, withdrawn=0, rejected=0, last_sync=run
        ).model_dump()
        assert isinstance(payload["last_sync"], dict)
        assert payload["last_sync"]["trigger"] == "manual"

    def test_last_sync_may_be_absent(self):
        """没有任何同步记录时不能炸。"""
        from app.schemas.latest_news import LatestNewsStatsOut

        stats = LatestNewsStatsOut(total=0, published=0, pending=0, withdrawn=0, rejected=0, last_sync=None)
        assert stats.last_sync is None


class TestAiReviewWiring:
    """AI 审核的调用点。

    `generate_text` 是 `document_service` 的模块级函数，不是 `DocumentService`
    的方法。写成 `DocumentService.generate_text(...)` 会在每次审核时抛
    `AttributeError`，而 `review_pending` 会吞掉它 —— 表现成「同步成功，
    但消息永远停在待审、Agent 检索不到」，日志里只有一行 warning。
    """

    def test_generate_text_is_a_module_function(self):
        from app.services import document_service

        assert callable(getattr(document_service, "generate_text", None)), (
            "document_service.generate_text 不存在了 —— latest_news_service 依赖它"
        )
        assert not hasattr(document_service.DocumentService, "generate_text"), (
            "generate_text 变成类方法了？那就得同步改调用处"
        )

    def test_review_batch_uses_the_module_function(self):
        """只看代码，不看注释。

        第一版直接对整段源码做子串检查，结果被我自己写在 `_review_batch` docstring 里
        的「不要写成 `DocumentService.generate_text`」那句话绊倒了 —— 断言测到了注释。
        """
        func = svc._review_batch
        code = inspect.getsource(func).replace(func.__doc__ or "", "")
        code = "\n".join(line for line in code.splitlines() if not line.strip().startswith("#"))
        assert "DocumentService.generate_text" not in code, (
            "又写成 DocumentService.generate_text 了 —— 那会在每次审核时抛 AttributeError"
        )
        assert "generate_text(prompt" in code


class TestSourceUrlValidation:
    """只接受图书馆官网的文章页。"""

    def test_accepts_official_article(self):
        url = svc._official_url("/2026/0914/c5024a172765/page.htm", "https://library.xujc.com/zxzx/list.htm")
        assert url == "https://library.xujc.com/2026/0914/c5024a172765/page.htm"

    def test_rejects_other_hosts(self):
        assert svc._official_url("https://evil.example.com/a/page.htm", "https://library.xujc.com/") is None

    def test_rejects_http(self):
        assert svc._official_url("http://library.xujc.com/a/page.htm", "https://library.xujc.com/") is None

    def test_rejects_non_article_paths(self):
        for path in (
            "/index.html",
            "/zxzx/list.htm",
            "/2026/0914/c1/",
            "/2026/0914/c1/page.html",
        ):
            assert svc._official_url(path, "https://library.xujc.com/") is None, path

    def test_strips_fragment(self):
        url = svc._official_url("/a/page.htm#section", "https://library.xujc.com/")
        assert url == "https://library.xujc.com/a/page.htm"

    def test_does_not_follow_redirects(self):
        """重定向能绕过地址检查 —— 抓取端必须显式关闭跟随。"""
        source = inspect.getsource(svc.sync_news)
        assert "follow_redirects=False" in source, "抓取必须显式拒绝跟随重定向"


class TestArticleHtmlSanitizer:
    """详情页保留源网页的表格与图片，同时不能把脚本带进 `v-html`。"""

    BASE = "https://library.xujc.com/2026/0914/c5024a172765/page.htm"

    def test_preserves_table_structure_and_images(self):
        raw = (
            "<div><p>正文</p><table><tr><th colspan='2'>时间</th></tr>"
            "<tr><td>19:00</td><td>报告厅</td></tr></table>"
            "<img src='/_upload/a.png' alt='海报'></div>"
        )
        html = svc._sanitize_article_html(raw, self.BASE)
        assert "<table>" in html
        assert "colspan" in html
        assert "<td>" in html
        assert 'src="https://library.xujc.com/_upload/a.png"' in html
        assert 'alt="海报"' in html

    def test_strips_scripts_events_and_javascript_urls(self):
        raw = (
            "<p onclick='steal()'>段落</p><script>alert(1)</script>"
            "<img src='javascript:alert(1)'>"
            "<a href='javascript:alert(1)'>危险链接</a>"
        )
        html = svc._sanitize_article_html(raw, self.BASE)
        assert "script" not in html
        assert "onclick" not in html
        assert "javascript:" not in html
        assert "<img" not in html
        assert "危险链接" in html

    def test_prefers_lazy_image_attributes(self):
        raw = '<img src="data:image/gif;base64,xx" data-src="/_upload/real.jpg" alt="图">'
        html = svc._sanitize_article_html(raw, self.BASE)
        assert "https://library.xujc.com/_upload/real.jpg" in html
        assert "data:image" not in html

    def test_detail_schema_exposes_content_html(self):
        from app.schemas.latest_news import LatestNewsOut

        assert "content_html" in LatestNewsOut.model_fields


class TestDateParsing:
    def test_parses_common_formats(self):
        for text, expected in (
            ("2026-09-14 发布", "2026-09-14"),
            ("2026/9/4", "2026-09-04"),
            ("2026.09.14", "2026-09-14"),
            ("2026年9月14日", "2026-09-14"),
        ):
            parsed = svc._parse_date(text)
            assert parsed is not None, text
            assert parsed.strftime("%Y-%m-%d") == expected, text

    def test_returns_none_without_a_date(self):
        assert svc._parse_date("没有日期的一句话") is None
        assert svc._parse_date("") is None

    def test_rejects_impossible_dates(self):
        assert svc._parse_date("2026-13-45") is None


class TestPendingNeverPublic:
    """待审内容绝不能泄露给学生。"""

    def test_list_defaults_to_published(self):
        """`list_news` 的默认 status 必须是 published。"""
        signature = inspect.signature(svc.list_news)
        assert signature.parameters["status"].default == "published"

    def test_router_gates_include_unpublished_on_admin(self):
        """查询参数不能成为绕过发布流程的入口。"""
        from app.routers import latest_news

        source = inspect.getsource(latest_news.get_news)
        assert "_admin(current_user)" in source, "列表接口没有做管理员判定"
        assert "_resolve_status(" in source, "状态参数必须经过管理员判定"

    def test_router_hides_review_fields_from_guests(self):
        from app.routers import latest_news

        source = inspect.getsource(latest_news.get_news)
        assert "review_reason" in source and "reviewed_at" in source, "游客不该看到审核理由与审核时间"

    def test_single_item_returns_404_not_403(self):
        """403 会泄露「这条资源存在」。"""
        from app.routers import latest_news

        source = inspect.getsource(latest_news.get_news_item)
        assert "status_code=404" in source, "非发布内容对游客应返回 404 而不是 403"


class TestAdminStatusFilter:
    """管理员可按状态筛选；学生不能通过 status 参数绕过发布流程。"""

    def test_student_status_is_forced_to_published(self):
        from app.routers.latest_news import _resolve_status

        assert _resolve_status(False, "withdrawn", True) == "published"
        assert _resolve_status(False, "pending", True) == "published"

    def test_admin_can_request_withdrawn(self):
        from app.routers.latest_news import _resolve_status

        assert _resolve_status(True, "withdrawn", True) == "withdrawn"

    def test_admin_default_all_and_published(self):
        from app.routers.latest_news import _resolve_status

        assert _resolve_status(True, "", True) == ""
        assert _resolve_status(True, "", False) == "published"

    def test_router_exposes_status_filter(self):
        from app.routers import latest_news

        source = inspect.getsource(latest_news.get_news)
        assert "_resolve_status(" in source
        assert "_admin(current_user)" in source


class TestStatusFilterApi:
    """状态筛选的端点行为，防止「只改了帮助函数、路由没用上」。"""

    def test_admin_can_list_withdrawn(self, client, admin):
        marker = f"状态筛选测试{uuid.uuid4().hex[:8]}"
        ids = [
            _insert_news("withdrawn", f"{marker}已撤下"),
            _insert_news("published", f"{marker}已发布"),
        ]
        try:
            response = client.get(
                "/api/v1/latest-news",
                params={
                    "status": "withdrawn",
                    "include_unpublished": True,
                    "q": marker,
                    "size": 10,
                },
                headers=admin,
            )
            assert response.status_code == 200
            items = response.json()["items"]
            assert [item["id"] for item in items] == [ids[0]]
            assert items[0]["status"] == "withdrawn"
        finally:
            _delete_news(ids)

    def test_student_cannot_filter_unpublished(self, client, student):
        marker = f"状态筛选测试{uuid.uuid4().hex[:8]}"
        ids = [
            _insert_news("withdrawn", f"{marker}已撤下"),
            _insert_news("published", f"{marker}已发布"),
        ]
        try:
            response = client.get(
                "/api/v1/latest-news",
                params={
                    "status": "withdrawn",
                    "include_unpublished": True,
                    "q": marker,
                    "size": 10,
                },
                headers=student,
            )
            assert response.status_code == 200
            items = response.json()["items"]
            assert [item["id"] for item in items] == [ids[1]]
            assert all(item["status"] == "published" for item in items)
        finally:
            _delete_news(ids)


class TestToolContract:
    """Agent 工具只能检索已发布内容，并且要带原文链接。"""

    @staticmethod
    def _tool_code() -> str:
        """工具函数的源码，去掉 docstring。

        两个坑：
        - 它对模型的说明里正当地提到了「已审核发布」，直接对整段源码做子串检查会
          把说明文字当成代码判；
        - `@tool` 装饰异步函数时函数体在 `.coroutine` 上，`.func` 是 `None`
          （同步工具才放 `.func`）。取错了会得到 `TypeError: ... got NoneType`。
        """
        from app.tools import latest_news as tool_module

        tool = tool_module.search_latest_news
        func = tool.func or tool.coroutine
        assert func is not None, "拿不到工具函数体"
        source = inspect.getsource(func)
        docstring = func.__doc__ or ""
        for quote in ('"""', "'''"):
            source = source.replace(f"{quote}{docstring}{quote}", "")
        return source

    def test_tool_filters_by_published(self):
        code = self._tool_code()
        assert 'LatestNews.status == "published"' in code, "工具没有过滤已发布内容"

    def test_tool_emits_markdown_links(self):
        code = self._tool_code()
        assert "[{row.title}]({row.source_url})" in code, (
            "引用必须保留原题名与官方链接 —— 这是这个需求的原始要求"
        )

    def test_unknown_category_is_reported_not_raised(self):
        """栏目参数写错要给模型一句可读提示，而不是抛异常中断整轮对话。"""
        code = self._tool_code()
        assert "栏目参数无效" in code
        assert "可选" in code


class TestToolKeywordFallback:
    async def test_fallback_is_labeled_as_unmatched(self):
        """关键词零命中时不能把最近消息伪装成命中结果。"""
        import uuid
        from datetime import datetime

        from sqlalchemy import delete

        from app.database.models import LatestNews
        from app.database.session import async_session
        from app.tools import latest_news as tool_module

        marker = f"兜底提示测试{uuid.uuid4().hex[:8]}"
        async with async_session() as session:
            row = LatestNews(
                category="latest",
                title=marker,
                summary="测试摘要",
                content="测试正文",
                source_url=f"https://library.xujc.com/{uuid.uuid4().hex[:8]}/page.htm",
                published_at=datetime.now(),
                status="published",
            )
            session.add(row)
            await session.commit()
            await session.refresh(row)
            news_id = row.id

        try:
            output = await tool_module.search_latest_news.ainvoke(
                {"query": f"绝不命中的关键词{uuid.uuid4().hex[:8]}"}
            )
        finally:
            async with async_session() as session:
                await session.execute(delete(LatestNews).where(LatestNews.id == news_id))
                await session.commit()

        assert "未按关键词匹配" in output


class TestToolCitationNumbering:
    """工具必须把收集器分配的编号写回给模型的文本。

    只把来源交给收集器、不把编号写进返回内容时，模型在正文里无号可标：
    来源面板显示「参考 N 条来源」，答案里却一个角标都没有。
    """

    async def test_tool_output_carries_global_index(self):
        import uuid
        from datetime import datetime

        from sqlalchemy import delete

        from app.database.models import LatestNews
        from app.database.session import async_session
        from app.tools import latest_news as tool_module
        from app.utils.context import SourcesCollector, current_sources

        marker = f"引用编号测试{uuid.uuid4().hex[:8]}"
        async with async_session() as session:
            row = LatestNews(
                category="latest",
                title=marker,
                summary="测试摘要",
                content="测试正文",
                source_url=f"https://library.xujc.com/{uuid.uuid4().hex[:8]}/page.htm",
                published_at=datetime.now(),
                status="published",
            )
            session.add(row)
            await session.commit()
            await session.refresh(row)
            news_id = row.id

        collector = SourcesCollector()
        collector.add([{"collection": "knowledge_entries", "entry_id": 1, "title": "已有资料"}])
        token = current_sources.set(collector)
        try:
            output = await tool_module.search_latest_news.ainvoke({"query": marker})
        finally:
            current_sources.reset(token)
            async with async_session() as session:
                await session.execute(delete(LatestNews).where(LatestNews.id == news_id))
                await session.commit()

        assert marker in output
        assert "[参考 2]" in output, "编号必须接着本轮已有来源排，不能从 1 重新开始"
        assert [item["index"] for item in collector.items] == [1, 2]
