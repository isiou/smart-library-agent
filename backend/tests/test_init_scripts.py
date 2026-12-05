"""初始化与启动脚本的自检，覆盖自检表、库路径与演示数据"""

from __future__ import annotations

import ast
from pathlib import Path

from scripts import init as init_script

from app.cli import support


BACKEND = Path(__file__).resolve().parent.parent
START_PY = BACKEND.parent / "start.py"
SUPPORT_PY = BACKEND / "app" / "cli" / "support.py"


class TestFeatureTable:
    """`init_script.FEATURES` 里每一项都要能对上真实的表"""

    def test_every_table_exists_in_the_metadata(self):
        """测试everytableexistsmetadata信息"""
        from app.database.models import Base

        known = set(Base.metadata.tables)
        declared = {row[1] for row in init_script.FEATURES}
        unknown = sorted(declared - known)
        assert not unknown, (
            f"自检表里写了不存在的表：{unknown}。拼错表名的那一项会永远报「缺表」，而真正的问题被淹掉。"
        )

    def test_thresholds_are_sane(self):
        """轻量档的门槛不能高于完整档 —— 那说明两栏写反了"""
        for label, _table, light, full, _note, full_only in init_script.FEATURES:
            assert light >= 1, f"{label} 的门槛是 {light}，那等于没检查"
            assert light <= full or full_only, f"{label}：轻量档 {light} 高于完整档 {full}"

    def test_full_only_rows_are_marked(self):
        """只来自开放数据导入的功能必须标成仅完整档，否则红字会淹没真正的问题"""
        full_only = {row[0] for row in init_script.FEATURES if row[5]}
        for name in ("座位预约", "门禁刷卡", "备考登记", "空间洞察"):
            assert name in full_only, f"{name} 只来自开放数据，应标为「仅完整档」"

    def test_two_tier_rows_are_not_marked(self):
        """两档都有数据的功能不该被标成“仅完整档”—— 那会让轻量档漏检"""
        full_only = {row[0] for row in init_script.FEATURES if row[5]}
        for name in ("馆藏目录", "特藏条目", "知识图谱", "学习社群"):
            assert name not in full_only


class TestSqlitePath:
    """读参考数据与写业务数据必须指向同一个库"""

    def test_agrees_with_the_engine_path(self):
        """`support.sqlite_path()` 必须与引擎真正使用的库文件一致，不能自己重解析 `DATABASE_URL`"""
        from app.config import sqlite_file_path

        assert support.sqlite_path() == Path(sqlite_file_path())

    def test_config_follows_database_url(self, monkeypatch):
        """`DATABASE_URL` 指向哪里，配置就报哪里"""
        from app.config import sqlite_file_path

        monkeypatch.setattr(
            "app.config.DATABASE_URL",
            "sqlite+aiosqlite:///D:/tmp/override.db",
            raising=False,
        )
        assert Path(sqlite_file_path()) == Path("D:/tmp/override.db")

    def test_config_falls_back_when_database_url_is_empty(self, monkeypatch):
        """没有 `DATABASE_URL` 时退回 `SQLITE_DB_PATH`（配置里的默认位置）"""
        from app.config import SQLITE_DB_PATH, sqlite_file_path

        monkeypatch.setattr("app.config.DATABASE_URL", "", raising=False)
        assert Path(sqlite_file_path()) == Path(SQLITE_DB_PATH)


class TestThemeInterests:
    """演示用户必须带得上社群主题兴趣"""

    # 回归绊线：轻量档派生的是英文类目，六个主题一个都匹配不上而播种脚本仍正常退出 0，空库跑一遍才发现

    def test_every_theme_has_keywords(self):
        """测试everytheme判断keywords信息"""
        from scripts.seed_demo import COMMUNITY_THEMES

        for name, theme, keywords in COMMUNITY_THEMES:
            assert name and theme
            assert len(keywords) >= 3, f"{name} 关键词太少，匹配不上任何用户"

    def test_themes_do_not_share_keywords(self):
        """两个主题共用关键词会让一个用户同时属于两边，社群就没有区分度了"""
        from scripts.seed_demo import COMMUNITY_THEMES

        seen: dict[str, str] = {}
        for name, _theme, keywords in COMMUNITY_THEMES:
            for keyword in keywords:
                assert keyword not in seen, f"「{keyword}」同时属于 {seen[keyword]} 和 {name}"
                seen[keyword] = name

    def test_seed_theme_interests_is_wired_before_communities(self):
        """主题兴趣必须在社群之前播种，社群成员按偏好标签匹配出来"""
        source = (BACKEND / "scripts" / "seed_demo.py").read_text(encoding="utf-8")
        theme_at = source.index("await seed_theme_interests(")
        community_at = source.index("await seed_communities(")
        assert theme_at < community_at, (
            "seed_theme_interests 必须在 seed_communities 之前调用，否则标签还没写、社群已经匹配完了"
        )


class TestStartScript:
    """启动脚本的几个硬约束"""

    def test_declares_the_documented_flags(self):
        """`start.py` 必须可解析，且声明了文档里写的那几个开关"""
        tree = ast.parse(START_PY.read_text(encoding="utf-8"))
        flags = {
            node.args[0].value
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add_argument"
            and node.args
            and isinstance(node.args[0], ast.Constant)
        }
        expected = {
            "--reset",
            "--full",
            "--no-install",
            "--backend-only",
            "--frontend-only",
            "--port",
        }
        assert expected <= flags, f"start.py 缺少参数：{sorted(expected - flags)}"

    def test_vite_binds_ipv4_explicitly(self):
        """Vite 默认绑 localhost，本机解析到 IPv6 的 `::1` 时就绪检查永远等不到"""
        source = START_PY.read_text(encoding="utf-8")
        assert '"--host", "127.0.0.1"' in source, "Vite 必须显式绑 IPv4"

    def test_npm_ci_allows_remote(self):
        """`npm` 12 的 `allow-remote` 默认是 `none`，而锁文件指向 npmmirror"""
        source = START_PY.read_text(encoding="utf-8")
        assert "--allow-remote=all" in source, "npm ci 必须带 --allow-remote=all"

    def test_readiness_check_tries_multiple_hosts(self):
        """就绪检查不能只试 `127.0.0.1`，解析顺序因机器而异"""
        source = SUPPORT_PY.read_text(encoding="utf-8")
        assert "def local_urls(" in source
        assert "def any_http_ok(" in source
        assert "[::1]" in source and "localhost" in source


class TestNoProxyNormalization:
    """`NO_PROXY` 里的 IPv6 字面量会让 `ollama` 客户端在 import 阶段抛 `httpx.InvalidURL`"""

    def test_strips_ipv6_literals_and_keeps_the_rest_in_order(self):
        """测试stripsipv6literals保持restorder信息"""
        from app import normalize_no_proxy

        raw = "localhost,127.0.0.1,[::1],::1, .example.com "
        assert normalize_no_proxy(raw) == "localhost,127.0.0.1,.example.com"

    def test_leaves_ordinary_values_untouched(self):
        """测试leavesordinaryvaluesuntouched信息"""
        from app import normalize_no_proxy

        assert normalize_no_proxy("localhost,127.0.0.1") == "localhost,127.0.0.1"
        assert normalize_no_proxy("10.0.0.0/8,.internal") == "10.0.0.0/8,.internal"
        assert normalize_no_proxy("") == ""

    def test_applied_is_idempotent(self, monkeypatch):
        """测试applied判断idempotent信息

        Args:
            monkeypatch: 参数值
        """
        import os

        import app

        monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1,[::1]")
        monkeypatch.setenv("no_proxy", "localhost,127.0.0.1,[::1]")
        app.apply_no_proxy_normalization()
        first = os.environ["NO_PROXY"], os.environ["no_proxy"]
        app.apply_no_proxy_normalization()

        assert first == ("localhost,127.0.0.1", "localhost,127.0.0.1")
        assert (os.environ["NO_PROXY"], os.environ["no_proxy"]) == first


class TestRunServerExit:
    """uvicorn serve 提前返回时进程必须退出，不能永远等 Ctrl+C"""

    async def test_serve_returning_without_listening_is_nonzero(self):
        """测试servereturninglistening判断nonzero信息

        Returns:
            处理结果
        """
        import asyncio

        from run import _run_server

        class FakeServer:
            started = False

            async def serve(self):
                """serve信息"""
                return None

        assert await _run_server(FakeServer(), asyncio.Event()) == 1

    async def test_serve_exception_is_re_raised(self):
        """测试serveexception判断reraised信息

        Raises:
            RuntimeError: 异常情形
        """
        import asyncio

        import pytest
        from run import _run_server

        class FakeServer:
            started = False

            async def serve(self):
                """serve信息"""
                raise RuntimeError("port already in use")

        with pytest.raises(RuntimeError, match="port already in use"):
            await _run_server(FakeServer(), asyncio.Event())

    async def test_stop_event_exits_zero_and_cancels_serve(self):
        """测试停止eventexitszerocancelsserve信息"""
        import asyncio
        import contextlib

        from run import _run_server

        started = asyncio.Event()

        class FakeServer:
            started = True

            async def serve(self):
                """serve信息"""
                started.set()
                await asyncio.sleep(60)

        stop_event = asyncio.Event()

        async def set_stop():
            """设置停止信息"""
            await started.wait()
            stop_event.set()

        setter = asyncio.create_task(set_stop())
        try:
            assert await _run_server(FakeServer(), stop_event) == 0
        finally:
            setter.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await setter
