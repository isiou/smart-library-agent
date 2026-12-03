"""活动中心端点：权限与草稿保护、时间筛选、校验与公众号同步降级"""

# 没有结束时间的活动按当天结束兜底，避免被当作永远进行中

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.utils.datetimes import now_local_naive


def _headers(client, user: str) -> dict:
    """登录指定账号并返回认证请求头"""
    resp = client.post(
        "/api/v1/auth/login", data={"username": user, "password": "123456"}
    )
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.fixture
def admin(client):
    """管理员登录请求头"""
    return _headers(client, "admin")


@pytest.fixture
def student(client):
    """学生登录请求头"""
    return _headers(client, "student1")


@pytest.fixture
def cleanup(client, admin):
    """无论用例成败，都删掉本用例创建的每一条活动"""
    ids: list[int] = []
    yield ids
    for activity_id in ids:
        client.delete(f"/api/v1/activities/{activity_id}", headers=admin)


def _mk(client, admin, cleanup, **kwargs) -> dict:
    """创建活动并登记到清理列表"""
    payload = {"title": "测试活动", "kind": "其他", "status": "published"}
    payload.update(kwargs)
    resp = client.post("/api/v1/activities", json=payload, headers=admin)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    cleanup.append(body["id"])
    return body


# 权限


class TestPermissions:
    """游客、学生与管理员的活动读写权限"""

    def test_guest_cannot_read(self, client):
        """游客读取活动列表返回 401"""
        assert client.get("/api/v1/activities").status_code == 401

    def test_student_can_read(self, client, student):
        """学生可以读取活动列表"""
        assert client.get("/api/v1/activities", headers=student).status_code == 200

    def test_student_cannot_write(self, client, student):
        """学生创建、更新、删除活动均返回 403"""
        assert (
            client.post(
                "/api/v1/activities", json={"title": "x"}, headers=student
            ).status_code
            == 403
        )
        assert (
            client.put(
                "/api/v1/activities/1", json={"title": "x"}, headers=student
            ).status_code
            == 403
        )
        assert client.delete("/api/v1/activities/1", headers=student).status_code == 403

    def test_student_cannot_import_or_sync(self, client, student):
        """学生调用 URL 导入或公众号同步返回 403"""
        assert (
            client.post(
                "/api/v1/activities/import-urls",
                json={"urls": ["https://x"]},
                headers=student,
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/activities/sync-wechat", json={"limit": 1}, headers=student
            ).status_code
            == 403
        )

    def test_student_cannot_read_wechat_status(self, client, student):
        """公众号配置状态属运维信息，学生读取返回 403"""
        assert (
            client.get("/api/v1/activities/wechat-status", headers=student).status_code
            == 403
        )

    def test_admin_can_read_status(self, client, admin):
        """管理员可读取公众号同步的配置状态"""
        resp = client.get("/api/v1/activities/wechat-status", headers=admin)
        assert resp.status_code == 200
        assert "provider" in resp.json()


# 草稿保护


class TestDraftProtection:
    """草稿与已取消活动对学生不可见"""

    def test_draft_is_hidden_from_students(self, client, admin, student, cleanup):
        """草稿活动不出现在学生列表"""
        draft = _mk(client, admin, cleanup, title="草稿活动XYZ", status="draft")
        titles = [
            i["title"]
            for i in client.get("/api/v1/activities?size=100", headers=student).json()[
                "items"
            ]
        ]
        assert draft["title"] not in titles

    def test_cancelled_is_hidden_from_students(self, client, admin, student, cleanup):
        """已取消活动不出现在学生列表"""
        cancelled = _mk(
            client, admin, cleanup, title="已取消活动XYZ", status="cancelled"
        )
        titles = [
            i["title"]
            for i in client.get("/api/v1/activities?size=100", headers=student).json()[
                "items"
            ]
        ]
        assert cancelled["title"] not in titles

    def test_include_unpublished_is_ignored_for_students(
        self, client, admin, student, cleanup
    ):
        """include_unpublished 参数对学生不生效，不能绕过草稿保护"""
        draft = _mk(client, admin, cleanup, title="草稿绕过测试XYZ", status="draft")
        resp = client.get(
            "/api/v1/activities?include_unpublished=true&size=100", headers=student
        ).json()
        assert draft["title"] not in [i["title"] for i in resp["items"]]

    def test_admin_can_see_drafts_when_asked(self, client, admin, cleanup):
        """管理员通过 include_unpublished 可以看到草稿"""
        draft = _mk(client, admin, cleanup, title="管理员可见草稿XYZ", status="draft")
        resp = client.get(
            "/api/v1/activities?include_unpublished=true&size=100", headers=admin
        ).json()
        assert draft["title"] in [i["title"] for i in resp["items"]]

    def test_student_gets_404_not_403_for_a_draft(
        self, client, admin, student, cleanup
    ):
        """学生读取单条草稿返回 404 而非 403，避免泄露存在性"""
        draft = _mk(client, admin, cleanup, title="单条草稿XYZ", status="draft")
        assert (
            client.get(f"/api/v1/activities/{draft['id']}", headers=student).status_code
            == 404
        )
        assert (
            client.get(f"/api/v1/activities/{draft['id']}", headers=admin).status_code
            == 200
        )

    def test_stats_are_admin_only(self, client, admin, student):
        """stats 统计字段只对管理员返回"""
        assert client.get("/api/v1/activities", headers=student).json()["stats"] == {}
        assert (
            "total" in client.get("/api/v1/activities", headers=admin).json()["stats"]
        )

    def test_publishing_makes_it_visible(self, client, admin, student, cleanup):
        """草稿发布后对学生可见"""
        draft = _mk(client, admin, cleanup, title="待发布XYZ", status="draft")
        client.put(
            f"/api/v1/activities/{draft['id']}",
            json={"status": "published"},
            headers=admin,
        )
        titles = [
            i["title"]
            for i in client.get("/api/v1/activities?size=100", headers=student).json()[
                "items"
            ]
        ]
        assert draft["title"] in titles


# 时间筛选


class TestTimeFilters:
    """按时间状态与类型、关键词筛选活动"""

    def test_ongoing_and_past_do_not_overlap(self, client, admin, cleanup):
        """没有结束时间的活动只归入 past，ongoing 与 past 不重叠"""
        now = now_local_naive()
        _mk(
            client,
            admin,
            cleanup,
            title="进行中-有结束XYZ",
            start_at=(now - timedelta(days=1)).isoformat(),
            end_at=(now + timedelta(days=1)).isoformat(),
        )
        _mk(
            client,
            admin,
            cleanup,
            title="陈年-无结束XYZ",
            start_at="2020-05-01T14:00:00",
        )

        ongoing = {
            i["title"]
            for i in client.get(
                "/api/v1/activities?when=ongoing&include_unpublished=true&size=100",
                headers=admin,
            ).json()["items"]
        }
        past = {
            i["title"]
            for i in client.get(
                "/api/v1/activities?when=past&include_unpublished=true&size=100",
                headers=admin,
            ).json()["items"]
        }
        assert not (ongoing & past), "ongoing 与 past 出现重叠"
        assert "陈年-无结束XYZ" in past
        assert "陈年-无结束XYZ" not in ongoing

    def test_upcoming_only_returns_future(self, client, admin, cleanup):
        """upcoming 只返回未来开始的活动"""
        now = now_local_naive()
        _mk(
            client,
            admin,
            cleanup,
            title="未来活动XYZ",
            start_at=(now + timedelta(days=3)).isoformat(),
        )
        _mk(client, admin, cleanup, title="过去活动XYZ", start_at="2020-01-01T10:00:00")
        titles = [
            i["title"]
            for i in client.get(
                "/api/v1/activities?when=upcoming&include_unpublished=true&size=100",
                headers=admin,
            ).json()["items"]
        ]
        assert "未来活动XYZ" in titles
        assert "过去活动XYZ" not in titles

    def test_kind_and_keyword_filters(self, client, admin, cleanup):
        """按 kind 与关键词筛选各自命中目标活动"""
        _mk(client, admin, cleanup, title="古籍修复讲座XYZ", kind="讲座")
        _mk(client, admin, cleanup, title="摄影展XYZ", kind="展览")

        by_kind = client.get(
            "/api/v1/activities?kind=讲座&size=100", headers=admin
        ).json()
        assert all(i["kind"] == "讲座" for i in by_kind["items"])

        by_q = client.get(
            "/api/v1/activities?q=古籍修复&size=100", headers=admin
        ).json()
        assert any(i["title"] == "古籍修复讲座XYZ" for i in by_q["items"])


# 校验


class TestValidation:
    """活动字段与导入参数的校验"""

    def test_end_before_start_is_rejected(self, client, admin):
        """结束时间早于开始时间返回 422"""
        resp = client.post(
            "/api/v1/activities",
            json={
                "title": "时间颠倒",
                "start_at": "2099-05-01T10:00:00",
                "end_at": "2099-05-01T09:00:00",
            },
            headers=admin,
        )
        assert resp.status_code == 422

    @pytest.mark.parametrize("field,value", [("kind", "野餐"), ("status", "随便")])
    def test_invalid_enum_is_rejected(self, client, admin, field, value):
        """非法的 kind 或 status 枚举值返回 422"""
        resp = client.post(
            "/api/v1/activities", json={"title": "非法值", field: value}, headers=admin
        )
        assert resp.status_code == 422

    def test_blank_title_is_rejected(self, client, admin):
        """空标题返回 422"""
        assert (
            client.post(
                "/api/v1/activities", json={"title": ""}, headers=admin
            ).status_code
            == 422
        )

    def test_empty_url_list_is_rejected(self, client, admin):
        """空的导入 URL 列表返回 422"""
        resp = client.post(
            "/api/v1/activities/import-urls", json={"urls": []}, headers=admin
        )
        assert resp.status_code == 422

    def test_missing_activity_is_404(self, client, admin):
        """读取或删除不存在的活动返回 404"""
        assert (
            client.get("/api/v1/activities/99999999", headers=admin).status_code == 404
        )
        assert (
            client.delete("/api/v1/activities/99999999", headers=admin).status_code
            == 404
        )


# 公众号同步的降级


class TestWechatDegradation:
    """公众号凭据未配置时的降级行为"""

    def test_unconfigured_sync_returns_503_with_a_hint(self, client, admin):
        """未配置凭据时同步返回可操作的 503，提示配置或批量导入"""
        resp = client.post(
            "/api/v1/activities/sync-wechat",
            json={"account": "", "limit": 5},
            headers=admin,
        )
        assert resp.status_code == 503
        detail = resp.json()["detail"]
        assert "WECHAT_APP_ID" in detail
        assert "批量导入" in detail, "提示里必须给出零凭据的替代方案"

    def test_status_reports_unconfigured(self, client, admin):
        """未配置时状态端点返回提示信息"""
        body = client.get("/api/v1/activities/wechat-status", headers=admin).json()
        assert body["provider"] in ("none", "api")
        if not body["configured"]:
            assert body["hint"]


class TestWechatUrlImport:
    """URL 批量导入的去重与坏链接降级"""

    def test_duplicate_urls_are_fetched_and_inserted_once(
        self, client, admin, cleanup, monkeypatch, wait_for_task
    ):
        """同一次请求里的重复 URL 只抓一次、只入库一条"""
        # 先按 URL 清场，不依赖 cleanup fixture 的事后删除，避免残留数据干扰结果
        import asyncio

        from sqlalchemy import delete

        from app.database.models import Activity
        from app.database.session import async_session
        from app.services.activity import sync as activity_sync

        url = "https://example.com/activity"

        async def _purge() -> list[int]:
            """删除同 URL 的历史活动并返回其 id"""
            async with async_session() as session:
                ids = (
                    (
                        await session.execute(
                            select(Activity.id).where(Activity.source_url == url)
                        )
                    )
                    .scalars()
                    .all()
                )
                if ids:
                    await session.execute(
                        delete(Activity).where(Activity.source_url == url)
                    )
                    await session.commit()
                return list(ids)

        asyncio.run(_purge())  # 先清掉可能的历史残留

        calls = []

        async def fake_scrape(target):
            """记录被调用 URL 的抓取桩"""
            calls.append(target)
            return "图书馆讲座活动通知\n欢迎参加本周五举办的专题讲座，现场将介绍馆藏资源与学习方法。"

        monkeypatch.setattr(activity_sync, "_scrape", fake_scrape)
        response = client.post(
            "/api/v1/activities/import-urls",
            json={"urls": [url, url], "refine": False},
            headers=admin,
        )
        assert response.status_code == 202, response.text
        task = wait_for_task(client, admin, response.json()["task_id"])
        assert task["status"] == "done", task
        body = task["result"]

        # 清理登记放在断言之前：断言失败时也要把插进去的行删掉，否则这次的残留会让下一次运行继续失败
        for item in body.get("imported", []):
            cleanup.append(item["id"])

        assert len(calls) == 1, f"重复 URL 被抓取了 {len(calls)} 次"
        assert len(body["imported"]) == 1
        assert body["total"] == 1

    def test_import_urls_survives_a_bad_link(self, client, admin, wait_for_task):
        """坏链接记入 failed，而不是让整个任务失败"""
        resp = client.post(
            "/api/v1/activities/import-urls",
            json={"urls": ["https://example.com/definitely-not-wechat"]},
            headers=admin,
        )
        assert resp.status_code == 202, resp.text
        task = wait_for_task(client, admin, resp.json()["task_id"])
        assert task["status"] == "done", task
        body = task["result"]
        assert body["imported"] == []
        assert len(body["failed"]) == 1
        assert body["failed"][0]["url"]


# 抽取逻辑（纯函数，不碰数据库）


class TestExtraction:
    """从文章文本抽取时间、地点、主办方与类型的纯函数"""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("2025年3月15日 19:00 地点：报告厅", "2025-03-15 19:00"),
            ("2025-03-15 14:30", "2025-03-15 14:30"),
            ("3月15日 晚上7点", "2025-03-15 19:00"),
            ("2025年3月15日 上午9点半", "2025-03-15 09:30"),
        ],
    )
    def test_datetime_extraction(self, text, expected):
        """从多种日期表述抽出标准化的开始时间"""
        from app.services.activity_service import parse_datetime_hint

        got = parse_datetime_hint(text, today=datetime(2025, 1, 10))
        assert got is not None
        assert got.strftime("%Y-%m-%d %H:%M") == expected

    def test_returns_none_rather_than_guessing(self):
        """抽不到日期时返回 None，不做猜测"""
        from app.services.activity_service import parse_datetime_hint

        assert (
            parse_datetime_hint("这是一篇没有日期的通知", today=datetime(2025, 1, 10))
            is None
        )
        assert parse_datetime_hint("") is None

    def test_location_and_organizer(self):
        """从正文标记抽取地点与主办方"""
        from app.services.activity_service import parse_location, parse_organizer

        assert parse_location("活动地点：图书馆三楼报告厅") == "图书馆三楼报告厅"
        assert parse_organizer("主办单位：历史学院") == "历史学院"

    @pytest.mark.parametrize(
        ("title", "expected"),
        [
            ("学术讲座：人工智能前沿", "讲座"),
            ("读书会：共读红楼梦", "读书会"),
            ("摄影比赛通知", "竞赛"),
            ("古籍修复工作坊", "培训"),
            ("普通通知", "其他"),
        ],
    )
    def test_kind_guess(self, title, expected):
        """按标题推断活动类型"""
        from app.services.activity_service import guess_kind

        assert guess_kind(title) == expected

    def test_needs_review_lists_what_is_missing(self):
        """needs_review 列出缺失的时间、地点与主办方"""
        from app.services.activity_service import extract_activity_fields

        fields = extract_activity_fields(
            {"title": "无信息活动", "content": "正文没有时间地点", "url": "u"}
        )
        assert "时间" in fields["needs_review"]
        assert "地点" in fields["needs_review"]
        assert "主办方" in fields["needs_review"]


# Provider 工厂


class TestProviderFactory:
    """公众号 Provider 工厂与未配置时的可读错误"""

    def test_default_provider_explains_itself(self, monkeypatch):
        """默认 Provider 提供 fetch_articles 方法"""
        import app.services.wechat as wechat

        provider = wechat.get_provider()
        assert hasattr(provider, "fetch_articles")

    def test_unconfigured_provider_raises_a_readable_error(self):
        """未配置的 Provider 抛出指向配置或批量导入的可读错误"""
        import asyncio

        import app.services.wechat as wechat

        provider = wechat.get_provider()
        if provider.is_configured():
            pytest.skip("本环境已配置公众号凭据")
        with pytest.raises(wechat.WechatProviderError) as exc:
            asyncio.run(provider.fetch_articles("x", 1))
        assert "WECHAT_APP_ID" in str(exc.value) or "批量导入" in str(exc.value)


# 工具注册（三处同步）


class TestToolRegistration:
    """list_activities 工具的登录与草稿边界"""

    def test_tool_only_returns_published(self, client, admin, cleanup):
        """工具只返回已发布活动，草稿不可见"""
        import asyncio

        from app.tools.activity import list_activities
        from app.utils.context import current_user_id

        draft = _mk(
            client, admin, cleanup, title="草稿不可被工具读出XYZ", status="draft"
        )
        # CT-01：工具与 REST 端点同样要求登录，已登录上下文才能拿到目录
        token = current_user_id.set(1)
        try:
            output = asyncio.run(list_activities.ainvoke({"when": "all", "limit": 10}))
        finally:
            current_user_id.reset(token)
        assert draft["title"] not in output
        assert "需要登录" not in output

    def test_tool_prompts_login_for_guests(self):
        """CT-01：工具对游客返回登录提示而不是数据"""
        import asyncio

        from app.tools.activity import list_activities
        from app.utils.context import current_user_id

        # ContextVar 默认 None 即游客；显式置 None 以防外层用例残留登录上下文
        token = current_user_id.set(None)
        try:
            output = asyncio.run(list_activities.ainvoke({"when": "all", "limit": 5}))
        finally:
            current_user_id.reset(token)
        assert "需要登录后使用" in output


# 审计


class TestActivityAudit:
    """SE-01：面向学生内容的管理端写操作要有审计（动作+主键+操作者），不记标题正文"""

    def test_write_operations_are_audited(self, client, admin, caplog):
        """创建、更新、删除各记一条只含动作、主键与操作者的审计"""
        import logging

        caplog.set_level(logging.INFO, logger="app.audit")
        created = client.post(
            "/api/v1/activities",
            json={"title": "审计活动XYZ", "kind": "其他", "status": "published"},
            headers=admin,
        )
        assert created.status_code == 201, created.text
        activity_id = created.json()["id"]
        try:
            updated = client.put(
                f"/api/v1/activities/{activity_id}",
                json={"location": "审计厅"},
                headers=admin,
            )
            assert updated.status_code == 200, updated.text
        finally:
            deleted = client.delete(f"/api/v1/activities/{activity_id}", headers=admin)
            assert deleted.status_code == 200, deleted.text

        messages = [record.getMessage() for record in caplog.records]
        for action in ("activity_create", "activity_update", "activity_delete"):
            assert any(
                f"action={action}" in message and f"target={activity_id}" in message
                for message in messages
            ), messages
        # 标题不进审计日志
        assert not any("审计活动XYZ" in message for message in messages)

    def test_wechat_sync_is_audited(self, client, admin, monkeypatch, caplog):
        """SE-01：公众号批量同步成功路径记一条审计，target 记导入条数（含 0）"""
        import logging

        from app.routers import activities as activities_router

        async def fake_sync(session, account="", *, limit=10, user=None):
            """返回固定导入结果的同步桩"""
            return {
                "imported": [{"id": 901}, {"id": 902}],
                "skipped": [],
                "failed": [],
                "total": 2,
            }

        monkeypatch.setattr(activities_router.svc, "sync_from_wechat", fake_sync)
        caplog.set_level(logging.INFO, logger="app.audit")
        # refine 关掉：AI 整理是独立后台任务，这里只验证同步本身的审计
        response = client.post(
            "/api/v1/activities/sync-wechat", json={"refine": False}, headers=admin
        )
        assert response.status_code == 200, response.text

        messages = [record.getMessage() for record in caplog.records]
        assert any(
            "action=activity_sync_wechat" in message and "target=2" in message
            for message in messages
        ), messages

    def test_wechat_sync_with_nothing_imported_still_audited(
        self, client, admin, monkeypatch, caplog
    ):
        """零导入的同步仍记录 target 为 0 的审计"""
        import logging

        from app.routers import activities as activities_router

        async def fake_sync(session, account="", *, limit=10, user=None):
            """返回零导入结果的同步桩"""
            return {
                "imported": [],
                "skipped": [{"url": "x", "reason": "已导入过"}],
                "failed": [],
            }

        monkeypatch.setattr(activities_router.svc, "sync_from_wechat", fake_sync)
        caplog.set_level(logging.INFO, logger="app.audit")
        response = client.post(
            "/api/v1/activities/sync-wechat", json={"refine": False}, headers=admin
        )
        assert response.status_code == 200, response.text

        messages = [record.getMessage() for record in caplog.records]
        assert any(
            "action=activity_sync_wechat" in message and "target=0" in message
            for message in messages
        ), messages


# 时间边界与可清空字段


class TestActivityTimeBoundary:
    """时间字段的北京时间表示、可清空与链接校验"""

    def test_times_are_returned_as_beijing_wall_clock(self, client, admin, cleanup):
        """时间字段按北京时间墙钟返回并带 +08:00 后缀"""
        body = _mk(client, admin, cleanup, start_at="2026-10-21T09:00:00")
        assert body["start_at"].startswith("2026-10-21T09:00:00")
        assert body["start_at"].endswith("+08:00")
        assert body["created_at"].endswith("+08:00")

    def test_update_can_clear_times(self, client, admin, cleanup):
        """更新端点可把开始与结束时间清为 None"""
        body = _mk(
            client,
            admin,
            cleanup,
            start_at="2026-10-21T09:00:00",
            end_at="2026-10-21T10:00:00",
        )
        resp = client.put(
            f"/api/v1/activities/{body['id']}",
            json={"start_at": None, "end_at": None},
            headers=admin,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["start_at"] is None
        assert resp.json()["end_at"] is None

    def test_rejects_javascript_url(self, client, admin):
        """javascript: 伪协议的报名链接返回 422"""
        resp = client.post(
            "/api/v1/activities",
            json={"title": "链接校验XYZ", "registration_url": "javascript:alert(1)"},
            headers=admin,
        )
        assert resp.status_code == 422
