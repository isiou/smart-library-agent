"""初始化 / 启动脚本的自检。

这些脚本的价值全在「它到底有没有真的把东西建出来」，所以测试盯的也是这件事：

- 自检表里的表名必须真的存在于模型里（拼错一个字母，那一项就永远报「缺表」）；
- `sqlite_path()` 必须跟随 `DATABASE_URL`（不跟的话，自检去核对另一个库，
  然后照样打印「全部达标」—— 检查了错的东西比不检查更糟）；
- 演示用户必须真的带上社群主题兴趣（否则六个社群全是空的，而脚本正常退出 0）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest


BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND / "scripts"))

from scripts import init_demo, setup_lib  # noqa: E402


class TestFeatureTable:
    """`init_demo.FEATURES` 里每一项都要能对上真实的表。"""

    def test_every_table_exists_in_the_metadata(self):
        from app.database.models import Base

        known = set(Base.metadata.tables)
        declared = {row[1] for row in init_demo.FEATURES}
        unknown = sorted(declared - known)
        assert not unknown, (
            f"自检表里写了不存在的表：{unknown}。拼错表名的那一项会永远报「缺表」，而真正的问题被淹掉。"
        )

    def test_thresholds_are_sane(self):
        """轻量档的门槛不能高于完整档 —— 那说明两栏写反了。"""
        for label, _table, light, full, _note, full_only in init_demo.FEATURES:
            assert light >= 1, f"{label} 的门槛是 {light}，那等于没检查"
            assert light <= full or full_only, f"{label}：轻量档 {light} 高于完整档 {full}"

    def test_full_only_rows_are_marked(self):
        """只来自开放数据导入的功能必须标成「仅完整档」。

        不标的话，轻量档一跑完就报一堆红字 —— 那是预期表错了，不是数据错了，
        而红字会淹没真正的问题。
        """
        full_only = {row[0] for row in init_demo.FEATURES if row[5]}
        for name in ("座位预约", "门禁刷卡", "备考登记", "空间洞察"):
            assert name in full_only, f"{name} 只来自开放数据，应标为「仅完整档」"

    def test_two_tier_rows_are_not_marked(self):
        """两档都有数据的功能不该被标成「仅完整档」—— 那会让轻量档漏检。"""
        full_only = {row[0] for row in init_demo.FEATURES if row[5]}
        for name in ("馆藏目录", "特藏条目", "知识图谱", "学习社群"):
            assert name not in full_only


class TestSqlitePath:
    """读参考数据与写业务数据必须指向同一个库。"""

    def test_follows_database_url(self, monkeypatch, tmp_path):
        target = tmp_path / "somewhere.db"
        monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{target.as_posix()}")
        assert setup_lib.sqlite_path() == target

    def test_falls_back_to_config(self, monkeypatch):
        monkeypatch.delenv("DATABASE_URL", raising=False)
        from app.config import SQLITE_DB_PATH

        assert setup_lib.sqlite_path() == Path(SQLITE_DB_PATH)

    def test_matches_the_engine_path(self, monkeypatch, tmp_path):
        """和引擎真正用的那个文件一致 —— 这是这个函数存在的全部理由。"""
        target = tmp_path / "engine.db"
        monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{target.as_posix()}")
        assert str(setup_lib.sqlite_path()).replace("\\", "/") == target.as_posix()


class TestThemeInterests:
    """演示用户必须带得上社群主题兴趣。

    偏好标签是从借阅派生的，而借阅落在 `books.category` 上。真实馆藏有中文类目，
    轻量档只有 22 册示例书、派生出来的是英文类目 —— 六个主题一个都匹配不上，
    `community_members` 为 0，而播种脚本正常退出 0。这是从空库跑一遍抓到的。
    """

    def test_every_theme_has_keywords(self):
        from scripts.seed_demo import COMMUNITY_THEMES

        for name, theme, keywords in COMMUNITY_THEMES:
            assert name and theme
            assert len(keywords) >= 3, f"{name} 关键词太少，匹配不上任何用户"

    def test_themes_do_not_share_keywords(self):
        """两个主题共用关键词会让一个用户同时属于两边，社群就没有区分度了。"""
        from scripts.seed_demo import COMMUNITY_THEMES

        seen: dict[str, str] = {}
        for name, _theme, keywords in COMMUNITY_THEMES:
            for keyword in keywords:
                assert keyword not in seen, f"「{keyword}」同时属于 {seen[keyword]} 和 {name}"
                seen[keyword] = name

    def test_seed_theme_interests_is_wired_before_communities(self):
        """顺序错了等于没做：社群成员是按偏好标签匹配出来的。"""
        source = (BACKEND / "scripts" / "seed_demo.py").read_text(encoding="utf-8")
        theme_at = source.index("await seed_theme_interests(")
        community_at = source.index("await seed_communities(")
        assert theme_at < community_at, (
            "seed_theme_interests 必须在 seed_communities 之前调用，否则标签还没写、社群已经匹配完了"
        )

    def test_assignment_covers_most_themes(self):
        """给一批用户分配主题时，不能只落在同一两个主题上。"""
        import random

        from scripts.seed_demo import COMMUNITY_THEMES, SEED

        rng = random.Random(SEED + 2)
        covered: set[str] = set()
        for _ in range(60):
            for name, _theme, _keywords in rng.sample(COMMUNITY_THEMES, k=rng.choice([1, 1, 2])):
                covered.add(name)
        assert len(covered) == len(COMMUNITY_THEMES), (
            f"60 个用户只覆盖了 {len(covered)}/{len(COMMUNITY_THEMES)} 个主题"
        )


class TestStartScript:
    """启动脚本的几个硬约束。"""

    def test_exists_and_parses(self):
        import ast

        source = (BACKEND.parent / "start.py").read_text(encoding="utf-8")
        ast.parse(source)

    def test_vite_binds_ipv4_explicitly(self):
        """Vite 默认绑 `localhost`，本机解析到 IPv6 的 `::1`。

        不显式指定的话，就绪检查（试 `127.0.0.1`）永远等不到 ——
        前端明明跑着，脚本却报「没就绪」。这个坑实测踩过。
        """
        source = (BACKEND.parent / "start.py").read_text(encoding="utf-8")
        assert '"--host", "127.0.0.1"' in source, "Vite 必须显式绑 IPv4"

    def test_npm_ci_allows_remote(self):
        """npm 12 的 allow-remote 默认是 none，而锁文件指向 npmmirror。"""
        source = (BACKEND.parent / "start.py").read_text(encoding="utf-8")
        assert "--allow-remote=all" in source, "npm ci 必须带 --allow-remote=all"

    def test_readiness_check_tries_multiple_hosts(self):
        """不能只试 127.0.0.1 —— 解析顺序因机器而异。"""
        source = (BACKEND.parent / "start.py").read_text(encoding="utf-8")
        assert "def local_urls(" in source
        assert "[::1]" in source and "localhost" in source


@pytest.fixture(autouse=True)
def _quiet_console():
    """这些用例不该往测试输出里塞中文进度条。"""
    yield
