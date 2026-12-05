"""Phase 1 安全基线：部署保护、token_version、审计、健康检查与管理员工具门控"""

from __future__ import annotations

import asyncio
import logging
import uuid

import pytest

from app.logging_utils import StripQueryFilter
from app.utils.deployment import assert_safe_bind, is_loopback_host


class TestDeploymentGuard:
    @pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1", "[::1]"])
    def test_loopback_hosts_are_safe(self, host):
        """测试loopbackhosts判断safe信息"""
        assert is_loopback_host(host) is True

    @pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "example.com"])
    def test_non_loopback_hosts_are_not_safe(self, host):
        """测试nonloopbackhosts判断safe信息"""
        assert is_loopback_host(host) is False
        with pytest.raises(RuntimeError, match="non-loopback"):
            assert_safe_bind(host, False)

    def test_explicit_insecure_opt_in_allows_non_loopback(self):
        """测试explicitinsecureoptallowsnonloopback信息"""
        assert_safe_bind("0.0.0.0", True)


class TestDemoPasswordWarning:
    """SE-07：非 loopback 绑定被放行后，管理员仍是演示口令必须产生启动告警"""

    async def _collect_warnings(self, lookup, caplog) -> list[str]:
        """collectwarnings信息"""
        import run as run_module

        caplog.set_level(logging.WARNING, logger="app.startup")
        await run_module.warn_if_demo_admin_password(lookup=lookup)
        return [record.getMessage() for record in caplog.records]

    async def test_demo_password_produces_warning(self, caplog):
        """测试演示密码produceswarning信息"""
        from app.utils.auth import get_password_hash

        async def lookup():
            """lookup信息"""
            return get_password_hash("123456")

        messages = await self._collect_warnings(lookup, caplog)
        assert any("演示口令告警" in message for message in messages), messages

    async def test_changed_password_produces_no_warning(self, caplog):
        """测试changed密码produceswarning信息"""
        from app.utils.auth import get_password_hash

        async def lookup():
            """lookup信息"""
            return get_password_hash("correct-horse-9")

        messages = await self._collect_warnings(lookup, caplog)
        assert not any("演示口令告警" in message for message in messages), messages

    async def test_missing_account_produces_no_warning(self, caplog):
        """测试缺失accountproduceswarning信息"""

        async def lookup():
            """lookup信息"""
            return None

        messages = await self._collect_warnings(lookup, caplog)
        assert not any("演示口令告警" in message for message in messages)

    async def test_real_lookup_finds_seeded_demo_admin(self, caplog):
        """测试reallookupfindsseeded演示管理员信息"""
        import run as run_module

        caplog.set_level(logging.WARNING, logger="app.startup")
        await run_module.warn_if_demo_admin_password()
        messages = [record.getMessage() for record in caplog.records]
        assert any("演示口令告警" in message for message in messages), messages


class TestRequestIDFilter:
    def test_request_id_is_injected(self):
        """测试请求标识判断injected信息"""
        from app.logging_utils import RequestIDFilter
        from app.utils.context import request_id

        token = request_id.set("req-test-123")
        try:
            record = logging.LogRecord("t", logging.INFO, "", 0, "message", (), None)
            assert RequestIDFilter().filter(record) is True
            assert record.request_id == "req-test-123"
        finally:
            request_id.reset(token)

    def test_missing_request_id_uses_dash(self):
        """测试缺失请求标识使用dash信息"""
        from app.logging_utils import RequestIDFilter

        record = logging.LogRecord("t", logging.INFO, "", 0, "message", (), None)
        RequestIDFilter().filter(record)
        assert record.request_id == "-"


class TestExecutorContextPropagation:
    """专用线程池里的日志必须仍能拿到 request_id"""

    @staticmethod
    def _probe(seen: dict) -> None:
        """probe信息"""
        from app.logging_utils import RequestIDFilter

        record = logging.LogRecord("t", logging.INFO, "", 0, "message", (), None)
        RequestIDFilter().filter(record)
        seen["request_id"] = record.request_id

    async def _assert_propagated(self, runner) -> None:
        """assertpropagated信息"""
        from app.utils.context import request_id

        seen: dict = {}
        token = request_id.set("req-pool-123")
        try:
            await runner(self._probe, seen)
        finally:
            request_id.reset(token)
        assert seen["request_id"] == "req-pool-123"

    async def test_run_rag_sees_request_id(self):
        """测试运行ragsees请求标识信息"""
        from app.utils.executors import run_rag

        await self._assert_propagated(run_rag)

    async def test_run_llm_sees_request_id(self):
        """测试运行llmsees请求标识信息"""
        from app.utils.executors import run_llm

        await self._assert_propagated(run_llm)


class TestStripQueryFilter:
    def test_query_is_removed_from_access_log(self):
        """测试查询判断removedaccesslog信息"""
        record = logging.LogRecord(
            "uvicorn.access",
            logging.INFO,
            __file__,
            1,
            '%s - "%s %s HTTP/%s" %s',
            ("127.0.0.1:1", "GET", "/books/search?q=secret", "1.1", 200),
            None,
        )
        assert StripQueryFilter().filter(record) is True
        assert record.args[2] == "/books/search"

    def test_path_without_query_is_unchanged(self):
        """测试路径查询判断unchanged信息"""
        record = logging.LogRecord(
            "uvicorn.access",
            logging.INFO,
            __file__,
            1,
            '%s - "%s %s HTTP/%s" %s',
            ("127.0.0.1:1", "GET", "/health", "1.1", 200),
            None,
        )
        StripQueryFilter().filter(record)
        assert record.args[2] == "/health"


class TestTokenVersion:
    def test_password_reset_invalidates_existing_token(self, client, admin):
        """测试密码重置invalidatesexisting令牌信息

        Args:
            client: 客户端参数
            admin: 管理员参数
        """
        username = f"token-version-{uuid.uuid4().hex[:8]}"
        created = client.post(
            "/api/v1/admin/users",
            json={"username": username, "password": "old-pass-123", "role": "student"},
            headers=admin,
        )
        assert created.status_code == 201, created.text
        user_id = created.json()["id"]

        login = client.post(
            "/api/v1/auth/login",
            data={"username": username, "password": "old-pass-123"},
        )
        assert login.status_code == 200, login.text
        old_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        assert client.get("/api/v1/memory/profile", headers=old_headers).status_code == 200

        reset = client.post(
            f"/api/v1/admin/users/{user_id}/reset-password",
            json={"new_password": "new-pass-456"},
            headers=admin,
        )
        assert reset.status_code == 200, reset.text
        assert client.get("/api/v1/memory/profile", headers=old_headers).status_code == 401

        relogin = client.post(
            "/api/v1/auth/login",
            data={"username": username, "password": "new-pass-456"},
        )
        assert relogin.status_code == 200, relogin.text

    def test_token_without_version_is_still_valid_for_version_zero(self, client):
        """测试令牌版本判断still有效版本zero信息"""
        from app.utils.auth import create_access_token

        token = create_access_token({"sub": "admin"})
        response = client.get(
            "/api/v1/memory/profile",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 200, response.text


class TestAuditLog:
    def test_login_failure_is_audited(self, client, caplog):
        """测试登录失败判断audited信息"""
        caplog.set_level(logging.INFO, logger="app.audit")
        response = client.post(
            "/api/v1/auth/login",
            data={"username": "no-such-user", "password": "wrong-password"},
        )
        assert response.status_code == 401
        assert any(
            "action=login" in record.getMessage() and "result=failure" in record.getMessage()
            for record in caplog.records
        )


class TestAdminToolGate:
    def test_student_cannot_call_get_collection_insights(self):
        """测试学生cannotcall获取馆藏insights信息"""
        from app.tools.collection_management import get_collection_insights
        from app.utils.context import current_user_id, current_user_role

        token_user = current_user_id.set(1)
        token_role = current_user_role.set("student")
        try:
            message = asyncio.run(get_collection_insights.ainvoke({}))
        finally:
            current_user_role.reset(token_role)
            current_user_id.reset(token_user)
        assert "仅管理员可用" in message

    def test_student_cannot_call_get_space_utilization(self):
        """测试学生cannotcall获取空间utilization信息"""
        from app.tools.space_usage import get_space_utilization
        from app.utils.context import current_user_id, current_user_role

        token_user = current_user_id.set(1)
        token_role = current_user_role.set("student")
        try:
            message = asyncio.run(get_space_utilization.ainvoke({}))
        finally:
            current_user_role.reset(token_role)
            current_user_id.reset(token_user)
        assert "仅管理员可用" in message


class TestHealthReady:
    @staticmethod
    def _patch_checks(monkeypatch, *, checks, external):
        """patchchecks信息

        Args:
            monkeypatch: 参数值
            checks: 参数值
            external: 参数值

        Returns:
            处理结果
        """
        from app.routers import health

        async def fake_database():
            """fake数据库信息"""
            return checks["database"]

        async def fake_chroma():
            """fakechroma信息"""
            return checks["chroma"]

        async def fake_external():
            """fakeexternal信息"""
            return external

        monkeypatch.setattr(health, "_check_database", fake_database)
        monkeypatch.setattr(health, "_check_chroma", fake_chroma)
        monkeypatch.setattr(
            health,
            "_check_embedding",
            lambda: checks.get("embedding", health._check("ok", 0)),
        )
        monkeypatch.setattr(health, "_external_checks", fake_external)

    def test_core_ok_external_failure_is_degraded_200(self, client, monkeypatch):
        """测试coreokexternal失败判断degraded200信息

        Args:
            client: 客户端参数
            monkeypatch: 参数值
        """
        from app.routers import health

        self._patch_checks(
            monkeypatch,
            checks={
                "database": health._check("ok", 1),
                "chroma": health._check("ok", 1),
                "embedding": health._check("ok", 0),
            },
            external={
                "deepseek": health._check("error", 2, "timeout"),
                "opac": health._check("disabled", 0),
            },
        )
        response = client.get("/api/v1/health/ready")
        assert response.status_code == 200
        assert response.json()["status"] == "degraded"

    def test_embedding_failure_is_degraded_200(self, client, monkeypatch):
        """DB-08：Ollama 未就绪不算核心故障 —— 只读浏览与检索仍然可用，整站 503 会误导编排层重启"""
        from app.routers import health

        self._patch_checks(
            monkeypatch,
            checks={
                "database": health._check("ok", 1),
                "chroma": health._check("ok", 1),
                "embedding": health._check("error", 0, "嵌入模型未就绪"),
            },
            external={
                "deepseek": health._check("disabled", 0),
                "opac": health._check("disabled", 0),
            },
        )
        response = client.get("/api/v1/health/ready")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "degraded"
        # `embedding_status` 字段语义保留：消费方仍能看到嵌入是否就绪
        assert body["checks"]["embedding"]["status"] == "error"

    def test_core_failure_is_unavailable_503(self, client, monkeypatch):
        """测试core失败判断unavailable503信息

        Args:
            client: 客户端参数
            monkeypatch: 参数值
        """
        from app.routers import health

        self._patch_checks(
            monkeypatch,
            checks={
                "database": health._check("error", 1, "db down"),
                "chroma": health._check("ok", 1),
                "embedding": health._check("ok", 0),
            },
            external={
                "deepseek": health._check("disabled", 0),
                "opac": health._check("disabled", 0),
            },
        )
        response = client.get("/api/v1/health/ready")
        assert response.status_code == 503
        assert response.json()["status"] == "unavailable"

    def test_chroma_failure_is_unavailable_503(self, client, monkeypatch):
        """向量库仍在核心组：语义检索与对话 RAG 没有它不能服务"""
        from app.routers import health

        self._patch_checks(
            monkeypatch,
            checks={
                "database": health._check("ok", 1),
                "chroma": health._check("error", 1, "向量库不可用"),
                "embedding": health._check("ok", 0),
            },
            external={
                "deepseek": health._check("disabled", 0),
                "opac": health._check("disabled", 0),
            },
        )
        response = client.get("/api/v1/health/ready")
        assert response.status_code == 503
        assert response.json()["status"] == "unavailable"

    def test_database_failure_detail_is_sanitized(self, monkeypatch):
        """测试数据库失败详情判断sanitized信息

        Args:
            monkeypatch: 参数值

        Returns:
            处理结果

        Raises:
            RuntimeError: 异常情形
        """
        from app.routers import health

        class BoomSession:
            async def __aenter__(self):
                """aenter信息"""
                raise RuntimeError("sqlite:///secret/path/library.db")

            async def __aexit__(self, *args):
                """aexit信息"""
                return False

        monkeypatch.setattr(health, "async_session", lambda: BoomSession())
        result = asyncio.run(health._check_database())
        assert result["status"] == "error"
        assert result["detail"] == "数据库不可用"
        assert "secret" not in result["detail"]

    def test_embedding_failure_detail_is_sanitized(self, monkeypatch):
        """测试嵌入失败详情判断sanitized信息"""
        from app.routers import health

        monkeypatch.setattr(
            "app.utils.runtime_status.embedding_status",
            lambda: (False, "C:/Users/secret/hf_cache 加载失败"),
        )
        result = health._check_embedding()
        assert result["detail"] == "嵌入模型未就绪"
        assert "secret" not in result["detail"]

    def test_live_is_lightweight(self, client):
        """测试live判断lightweight信息"""
        response = client.get("/api/v1/health/live")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"
