"""最新消息栏目的同步与 AI 审核发布"""

from __future__ import annotations

import asyncio
import inspect
import sys
import uuid
from datetime import datetime

import pytest

from app.services import latest_news_service as svc


def _insert_news(status: str, title: str) -> int:
    """写入一条测试消息，返回 id"""
    from app.database.models import LatestNews
    from app.database.session import async_session

    async def run() -> int:
        """运行信息

        Returns:
            整数结果
        """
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
    """删除资讯信息

    Args:
        ids: 参数值
    """
    from sqlalchemy import delete

    from app.database.models import LatestNews
    from app.database.session import async_session

    async def run() -> None:
        """运行信息"""
        async with async_session() as session:
            await session.execute(delete(LatestNews).where(LatestNews.id.in_(ids)))
            await session.commit()

    kwargs = {"loop_factory": asyncio.SelectorEventLoop} if sys.platform == "win32" else {}
    asyncio.run(run(), **kwargs)


def _item(url: str, category: str, title: str = "标题") -> dict:
    """条目信息"""
    return {
        "source_url": url,
        "category": category,
        "title": title,
        "published_at": None,
    }


class TestCrossCategoryDedup:
    """同一篇文章挂在多个栏目下时必须按 `source_url` 去重，否则一次唯一约束冲突就让整批消息进不去"""

    def test_removes_duplicates_keeping_first(self):
        """测试removesduplicateskeepingfirst信息"""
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
        """栏目取最先出现的那个（SOURCES 的顺序），结果必须确定"""
        items = [
            _item("https://library.xujc.com/a/page.htm", "latest"),
            _item("https://library.xujc.com/a/page.htm", "notice"),
        ]
        assert svc._dedupe_by_url(items)[0]["category"] == "latest"

    def test_order_is_preserved(self):
        """测试order判断preserved信息"""
        items = [
            _item("https://library.xujc.com/1/page.htm", "latest"),
            _item("https://library.xujc.com/2/page.htm", "latest"),
            _item("https://library.xujc.com/3/page.htm", "notice"),
        ]
        urls = [i["source_url"] for i in svc._dedupe_by_url(items)]
        assert urls == [i["source_url"] for i in items], "去重不该打乱顺序"

    def test_empty_is_fine(self):
        """测试空值判断fine信息"""
        assert svc._dedupe_by_url([]) == []

    def test_sync_actually_calls_it(self):
        """同步流程必须真的调用 `_dedupe_by_url`"""
        source = inspect.getsource(svc.sync_news)
        assert "_dedupe_by_url(listed)" in source, "sync_news 没有调用 _dedupe_by_url"


class TestSyncSchema:
    """`/admin/status` 读的是 ORM 对象，schema 必须接受它们"""

    def test_sync_out_accepts_orm_objects(self):
        """`from_attributes` 漏了时 Pydantic 会拒绝 ORM 对象"""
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
        """`last_sync` 直接标注模型类型，调用方不必手工 `model_dump()`"""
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
        """端点要返回对象而不是字符串 —— 前端按字段读"""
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
        """没有任何同步记录时也必须能构造统计"""
        from app.schemas.latest_news import LatestNewsStatsOut

        stats = LatestNewsStatsOut(total=0, published=0, pending=0, withdrawn=0, rejected=0, last_sync=None)
        assert stats.last_sync is None


class TestAiReviewWiring:
    """AI 审核必须调用 `document_service` 的模块级 `generate_text`，写成方法会在每次审核时抛 `AttributeError` 且被吞掉"""

    def test_generate_text_is_a_module_function(self):
        """测试generate文本判断modulefunction信息"""
        from app.services import document_service

        assert callable(getattr(document_service, "generate_text", None)), (
            "document_service.generate_text 不存在了 —— latest_news_service 依赖它"
        )
        assert not hasattr(document_service.DocumentService, "generate_text"), (
            "generate_text 变成类方法了？那就得同步改调用处"
        )

    def test_review_batch_uses_the_module_function(self):
        """源码断言只看代码，不看注释"""
        # 回归绊线：直接对整段源码做子串检查会读到 `_review_batch` docstring 里的示例写法，断言测到了注释
        func = svc._review_batch
        code = inspect.getsource(func).replace(func.__doc__ or "", "")
        code = "\n".join(line for line in code.splitlines() if not line.strip().startswith("#"))
        assert "DocumentService.generate_text" not in code, (
            "又写成 DocumentService.generate_text 了 —— 那会在每次审核时抛 AttributeError"
        )
        assert "generate_text(prompt" in code


class TestSourceUrlValidation:
    """只接受图书馆官网的文章页"""

    def test_accepts_official_article(self):
        """测试接受official文章信息"""
        url = svc._official_url("/2026/0914/c5024a172765/page.htm", "https://library.xujc.com/zxzx/list.htm")
        assert url == "https://library.xujc.com/2026/0914/c5024a172765/page.htm"

    def test_rejects_other_hosts(self):
        """测试拒绝otherhosts信息"""
        assert svc._official_url("https://evil.example.com/a/page.htm", "https://library.xujc.com/") is None

    def test_rejects_http(self):
        """测试拒绝HTTP信息"""
        assert svc._official_url("http://library.xujc.com/a/page.htm", "https://library.xujc.com/") is None

    def test_rejects_non_article_paths(self):
        """测试拒绝non文章paths信息"""
        for path in (
            "/index.html",
            "/zxzx/list.htm",
            "/2026/0914/c1/",
            "/2026/0914/c1/page.html",
        ):
            assert svc._official_url(path, "https://library.xujc.com/") is None, path

    def test_strips_fragment(self):
        """测试stripsfragment信息"""
        url = svc._official_url("/a/page.htm#section", "https://library.xujc.com/")
        assert url == "https://library.xujc.com/a/page.htm"

    def test_does_not_follow_redirects(self):
        """重定向能绕过地址检查 —— 抓取端必须显式关闭跟随"""
        source = inspect.getsource(svc.sync_news)
        assert "follow_redirects=False" in source, "抓取必须显式拒绝跟随重定向"


class TestArticleHtmlSanitizer:
    """详情页保留源网页的表格与图片，同时不能把脚本带进 `v-html`"""

    BASE = "https://library.xujc.com/2026/0914/c5024a172765/page.htm"

    def test_preserves_table_structure_and_images(self):
        """测试preservestablestructureimages信息"""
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
        """测试stripsscriptseventsjavascript链接信息"""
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
        """测试preferslazy图片attributes信息"""
        raw = '<img src="data:image/gif;base64,xx" data-src="/_upload/real.jpg" alt="图">'
        html = svc._sanitize_article_html(raw, self.BASE)
        assert "https://library.xujc.com/_upload/real.jpg" in html
        assert "data:image" not in html

    def test_image_forces_no_referrer_policy(self):
        """官网正文允许任意外链图片：清洗后必须强制 no-referrer， 不把站内 URL 泄露给图片服务器（与 markdown.js 的图片规则对齐）"""
        raw = "<p>正文</p><img src='https://img.example.com/tracking.png' alt='外链图'>"
        html = svc._sanitize_article_html(raw, self.BASE)
        assert 'src="https://img.example.com/tracking.png"' in html
        assert 'referrerpolicy="no-referrer"' in html

    def test_detail_schema_exposes_content_html(self):
        """测试详情模型暴露内容html信息"""
        from app.schemas.latest_news import LatestNewsOut

        assert "content_html" in LatestNewsOut.model_fields


class TestDateParsing:
    def test_parses_common_formats(self):
        """测试parsescommonformats信息"""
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
        """测试返回空日期信息"""
        assert svc._parse_date("没有日期的一句话") is None
        assert svc._parse_date("") is None

    def test_rejects_impossible_dates(self):
        """测试拒绝impossibledates信息"""
        assert svc._parse_date("2026-13-45") is None


class TestPendingNeverPublic:
    """待审内容绝不能泄露给学生"""

    def test_list_defaults_to_published(self):
        """`list_news` 的默认 status 必须是 published"""
        signature = inspect.signature(svc.list_news)
        assert signature.parameters["status"].default == "published"

    def test_router_gates_include_unpublished_on_admin(self):
        """查询参数不能成为绕过发布流程的入口"""
        from app.routers import latest_news

        source = inspect.getsource(latest_news.get_news)
        assert "_admin(current_user)" in source, "列表接口没有做管理员判定"
        assert "_resolve_status(" in source, "状态参数必须经过管理员判定"

    def test_router_hides_review_fields_from_guests(self):
        """测试routerhidesreview字段guests信息"""
        from app.routers import latest_news

        source = inspect.getsource(latest_news.get_news)
        assert "review_reason" in source and "reviewed_at" in source, "游客不该看到审核理由与审核时间"

    def test_single_item_returns_404_not_403(self):
        """403 会泄露“这条资源存在”"""
        from app.routers import latest_news

        source = inspect.getsource(latest_news.get_news_item)
        assert "status_code=404" in source, "非发布内容对游客应返回 404 而不是 403"


class TestAdminStatusFilter:
    """管理员可按状态筛选；学生不能通过 status 参数绕过发布流程"""

    def test_student_status_is_forced_to_published(self):
        """测试学生状态判断forcedpublished信息"""
        from app.routers.latest_news import _resolve_status

        assert _resolve_status(False, "withdrawn", True) == "published"
        assert _resolve_status(False, "pending", True) == "published"

    def test_admin_can_request_withdrawn(self):
        """测试管理员判断请求withdrawn信息"""
        from app.routers.latest_news import _resolve_status

        assert _resolve_status(True, "withdrawn", True) == "withdrawn"

    def test_admin_default_all_and_published(self):
        """测试管理员默认值allpublished信息"""
        from app.routers.latest_news import _resolve_status

        assert _resolve_status(True, "", True) == ""
        assert _resolve_status(True, "", False) == "published"

    def test_router_exposes_status_filter(self):
        """测试router暴露状态过滤信息"""
        from app.routers import latest_news

        source = inspect.getsource(latest_news.get_news)
        assert "_resolve_status(" in source
        assert "_admin(current_user)" in source


class TestStatusFilterApi:
    """状态筛选的端点行为，防止“只改了帮助函数、路由没用上”"""

    def test_admin_can_list_withdrawn(self, client, admin):
        """测试管理员判断列出withdrawn信息

        Args:
            client: 客户端参数
            admin: 管理员参数
        """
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
        """测试学生cannot过滤unpublished信息

        Args:
            client: 客户端参数
            student: 学生参数
        """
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
    """Agent 工具只能检索已发布内容，并且要带原文链接"""

    @staticmethod
    def _tool_code() -> str:
        """取工具函数的源码并去掉 docstring 与注释行"""
        # 回归绊线：`@tool` 装饰异步函数时函数体在 `.coroutine` 上，`.func` 是 `None`，取错了会抛 `TypeError`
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
        """测试工具filterspublished信息"""
        code = self._tool_code()
        assert 'LatestNews.status == "published"' in code, "工具没有过滤已发布内容"

    def test_tool_emits_markdown_links(self):
        """测试工具emitsmarkdownlinks信息"""
        code = self._tool_code()
        assert "[{row.title}]({row.source_url})" in code, (
            "引用必须保留原题名与官方链接 —— 这是这个需求的原始要求"
        )

    def test_unknown_category_is_reported_not_raised(self):
        """栏目参数写错要给模型一句可读提示，而不是抛异常中断整轮对话"""
        code = self._tool_code()
        assert "参数错误" in code
        assert "`category` 可取" in code


class TestToolKeywordFallback:
    async def test_fallback_is_labeled_as_unmatched(self):
        """关键词零命中时不能把最近消息伪装成命中结果"""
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
    """工具必须把收集器分配的编号写回给模型的文本"""

    async def test_tool_output_carries_global_index(self):
        """测试工具输出carriesglobal索引信息"""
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


def _run_async(coro):
    """运行async信息"""
    kwargs = {"loop_factory": asyncio.SelectorEventLoop} if sys.platform == "win32" else {}
    return asyncio.run(coro, **kwargs)


class TestManualSyncBackgroundTask:
    """DB-06：手动同步改为后台任务 —— 202 受理、按 task_id 轮询，运行中再触发 409"""

    @staticmethod
    def _fake_run(trigger: str = "manual"):
        """fake运行信息"""
        from app.database.models import LatestNewsSyncRun
        from app.utils.datetimes import now_local_naive

        run = LatestNewsSyncRun(trigger=trigger, status="completed", started_at=now_local_naive())
        run.id = 1
        run.fetched, run.added, run.published = 6, 3, 2
        run.pending, run.rejected = 1, 0
        return run

    def test_manual_sync_requires_admin(self, client):
        """测试manual同步requires管理员信息"""
        assert client.post("/api/v1/latest-news/sync").status_code in {401, 403}

    @staticmethod
    def _allow_online(monkeypatch):
        """conftest 强制 off；这些用例验证 on 模式下的既有行为，按仓库先例 （test_official_content.py）改路由模块的 ONLINE_DATA_ENABLED"""
        from app.routers import latest_news as latest_news_router

        monkeypatch.setattr(latest_news_router, "ONLINE_DATA_ENABLED", True)

    def test_manual_sync_returns_202_with_task_id(self, client, admin, monkeypatch, wait_for_task):
        """测试manual同步返回202任务标识信息

        Args:
            client: 客户端参数
            admin: 管理员参数
            monkeypatch: 参数值
            wait_for_task: 参数值

        Returns:
            处理结果
        """
        from app.services import latest_news_service as svc

        async def fake_sync(session_factory, trigger="manual"):
            """fake同步信息"""
            return self._fake_run(trigger)

        self._allow_online(monkeypatch)
        monkeypatch.setattr(svc, "sync_news", fake_sync)
        response = client.post("/api/v1/latest-news/sync", headers=admin)
        assert response.status_code == 202, response.text
        body = response.json()
        assert body["task_id"]
        assert body["location"] == f"/api/v1/admin/tasks/{body['task_id']}"
        task = wait_for_task(client, admin, body["task_id"])
        assert task["status"] == "done", task
        # 同步摘要在任务结果里，计数经 LatestNewsSyncOut 归一
        assert task["result"]["added"] == 3
        assert task["result"]["published"] == 2

    def test_manual_sync_is_single_flight(self, client, admin, monkeypatch, wait_for_task):
        """同一时间只允许一个手动同步；重复触发 409 并带回占用中的 task_id"""
        from app.services import latest_news_service as svc

        async def slow_sync(session_factory, trigger="manual"):
            """slow同步信息"""
            await asyncio.sleep(0.5)
            return self._fake_run(trigger)

        self._allow_online(monkeypatch)
        monkeypatch.setattr(svc, "sync_news", slow_sync)
        first = client.post("/api/v1/latest-news/sync", headers=admin)
        assert first.status_code == 202, first.text
        second = client.post("/api/v1/latest-news/sync", headers=admin)
        assert second.status_code == 409, second.text
        assert second.json()["task_id"] == first.json()["task_id"]
        wait_for_task(client, admin, first.json()["task_id"])

    def test_manual_sync_conflicts_while_a_run_is_in_progress(self, client, admin, monkeypatch):
        """定时同步或同步面板正在跑（运行记录 running）时同样 409，与改前契约一致"""
        from sqlalchemy import delete

        from app.database.models import LatestNewsSyncRun
        from app.database.session import async_session
        from app.services import latest_news_service as svc
        from app.utils.datetimes import now_local_naive

        async def never(session_factory, trigger="manual"):  # pragma: no cover
            """never信息"""
            raise AssertionError("运行中不应受理第二次同步")

        self._allow_online(monkeypatch)
        monkeypatch.setattr(svc, "sync_news", never)

        async def seed_running():
            """播种running信息"""
            async with async_session() as session:
                session.add(
                    LatestNewsSyncRun(
                        trigger="scheduled",
                        status="running",
                        started_at=now_local_naive(),
                    )
                )
                await session.commit()

        _run_async(seed_running())
        try:
            response = client.post("/api/v1/latest-news/sync", headers=admin)
            assert response.status_code == 409, response.text
            assert "正在进行" in response.json()["detail"]
        finally:

            async def cleanup():
                """cleanup信息"""
                async with async_session() as session:
                    await session.execute(delete(LatestNewsSyncRun))
                    await session.commit()

            _run_async(cleanup())


class TestManualSyncOnlineDataGate:
    """AGENTS §3.1 在线数据总开关：off 模式下手动同步端点必须拒绝，不能静默联网"""

    def test_off_mode_returns_503_with_fixed_copy(self, client, admin):
        # conftest 强制 ONLINE_DATA_MODE=off，这里直接测的就是 off 路径
        """测试off模式返回503fixedcopy信息"""
        response = client.post("/api/v1/latest-news/sync", headers=admin)
        assert response.status_code == 503, response.text
        assert response.json()["detail"] == (
            "在线数据模式已关闭，无法手动同步最新消息；可在配置中将 ONLINE_DATA_MODE 设为 on 后重试"
        )

    def test_off_mode_does_not_start_a_task(self, client, admin):
        """503 必须发生在受理之前：off 下不能新增一条注定失败的同步任务"""
        # 任务注册表是进程级的，断言只针对本次请求新增的任务
        before = {task["id"] for task in client.get("/api/v1/admin/tasks", headers=admin).json()}
        response = client.post("/api/v1/latest-news/sync", headers=admin)
        assert response.status_code == 503
        after = {task["id"] for task in client.get("/api/v1/admin/tasks", headers=admin).json()}
        assert not (after - before), "off 模式的手动同步不应受理任何后台任务"

    def test_on_mode_still_accepts(self, client, admin, monkeypatch, wait_for_task):
        """on 模式行为逐字节不变：202 受理并按 task_id 出结果"""
        from app.routers import latest_news as latest_news_router
        from app.services import latest_news_service as svc

        async def fake_sync(session_factory, trigger="manual"):
            """fake同步信息"""
            return TestManualSyncBackgroundTask._fake_run(trigger)

        monkeypatch.setattr(latest_news_router, "ONLINE_DATA_ENABLED", True)
        monkeypatch.setattr(svc, "sync_news", fake_sync)
        response = client.post("/api/v1/latest-news/sync", headers=admin)
        assert response.status_code == 202, response.text
        task = wait_for_task(client, admin, response.json()["task_id"])
        assert task["status"] == "done", task


class TestLatestNewsAudit:
    """SE-01：管理员更新/发布/撤下要有审计（动作+主键+操作者），不记标题与正文"""

    def test_update_publish_and_withdraw_are_audited(self, client, admin, caplog):
        """测试更新publishwithdraw判断audited信息

        Args:
            client: 客户端参数
            admin: 管理员参数
            caplog: 参数值
        """
        import logging

        caplog.set_level(logging.INFO, logger="app.audit")
        news_id = _insert_news("pending", f"审计消息{uuid.uuid4().hex[:8]}")
        try:
            published = client.put(
                f"/api/v1/latest-news/{news_id}",
                json={"status": "published"},
                headers=admin,
            )
            assert published.status_code == 200, published.text
            edited = client.put(
                f"/api/v1/latest-news/{news_id}",
                json={"summary": "更新后的摘要"},
                headers=admin,
            )
            assert edited.status_code == 200, edited.text
            withdrawn = client.put(
                f"/api/v1/latest-news/{news_id}",
                json={"status": "withdrawn"},
                headers=admin,
            )
            assert withdrawn.status_code == 200, withdrawn.text
        finally:
            _delete_news([news_id])

        messages = [record.getMessage() for record in caplog.records]
        for action in (
            "latest_news_publish",
            "latest_news_update",
            "latest_news_withdraw",
        ):
            assert any(
                f"action={action}" in message and f"target={news_id}" in message for message in messages
            ), messages


class TestHourlySyncLoop:
    """BE-11：循环骨架收口到 `configurable_sync_loop` 后行为仍等价"""

    async def test_enabled_round_triggers_scheduled_sync_and_disabled_round_skips(self, monkeypatch):
        """测试enabledroundtriggersscheduled同步disabledround跳过信息

        Args:
            monkeypatch: 参数值

        Returns:
            处理结果

        Raises:
            asyncio.CancelledError: 异常情形
        """
        from app.database.session import async_session
        from app.services import sync_admin_service as sas

        monkeypatch.setattr(sas, "DISABLED_POLL_SECONDS", 0.01)
        triggers = []

        async def fake_sync_news(session_factory, trigger="manual"):
            """fake同步资讯信息"""
            triggers.append(trigger)

        monkeypatch.setattr(svc, "sync_news", fake_sync_news)

        rounds = [
            {"enabled": True, "interval_hours": 0.00001},
            {"enabled": False, "interval_hours": 6.0},
        ]

        async def fake_get_loop_setting(session_factory, task):
            """fake获取loopsetting信息"""
            assert task == "latest_news"
            if not rounds:
                # 用 CancelledError 结束循环，与进程关闭时一致
                raise asyncio.CancelledError
            return rounds.pop(0)

        monkeypatch.setattr(sas, "get_loop_setting", fake_get_loop_setting)

        with pytest.raises(asyncio.CancelledError):
            await svc.hourly_sync_loop(async_session)

        assert triggers == ["scheduled"]
