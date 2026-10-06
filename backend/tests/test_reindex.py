"""图谱统计与索引入口。

`GraphStatsOut` 曾经漏掉 `by_predicate`，于是前端的筛选下拉框永远是空的 ——
接口返回 200、所有测试全绿，只是数据被 Pydantic 静默丢掉了。
这里把同一类问题盯住：**服务层产出的每个键都必须在响应模型里声明**。
"""

from __future__ import annotations

import inspect
import re

import pytest

from app.schemas.special_collection import GraphStatsOut
from app.services import special_collection_service as scs


def _headers(client, user: str) -> dict:
    resp = client.post("/api/v1/auth/login", data={"username": user, "password": "123456"})
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.fixture
def admin(client):
    return _headers(client, "admin")


class TestGraphStatsSchema:
    """服务层产出的键必须与 `GraphStatsOut` 对齐。"""

    def test_service_declares_every_key_it_returns(self):
        source = inspect.getsource(scs.graph_stats)
        keys = set(re.findall(r'"(\w+)":', source))
        # 嵌套结构里的键不属于顶层
        keys -= {"label", "type", "name", "count", "predicate"}
        declared = set(GraphStatsOut.model_fields)
        missing = keys - declared
        assert not missing, (
            f"graph_stats 返回了响应模型里没有的键，Pydantic 会静默丢弃它们：{sorted(missing)}"
        )

    def test_indexed_is_declared(self):
        """`indexed` 决定界面要不要提示「N 条未索引」。"""
        assert "indexed" in GraphStatsOut.model_fields

    def test_by_predicate_is_declared(self):
        """这一条曾经真的丢过，导致筛选下拉框永远是空的。"""
        assert "by_predicate" in GraphStatsOut.model_fields


class TestReindexEndpoint:
    """索引入口。

    导入只写 SQLite 行、`is_vectorized` 保持 False，索引必须**显式触发** ——
    而前端一度完全没有这个入口（`knowledge.js` / `regulations.js` 都有，
    特藏没有），于是新导入的条目永远停在「未索引」。
    """

    def test_reindex_requires_admin(self, client):
        """建立索引会写整个向量集合，必须限管理员。"""
        resp = client.post("/api/v1/special-collections/reindex")
        assert resp.status_code in (401, 403)

    def test_reindex_endpoint_is_registered(self):
        from app.main import app

        paths = {route.path for route in app.routes if hasattr(route, "path")}
        assert "/api/v1/special-collections/reindex" in paths

    def test_limit_is_validated(self, client, admin):
        """limit 越界应当被拒，而不是悄悄跑一次全量（那是 25 分钟）。"""
        resp = client.post("/api/v1/special-collections/reindex?limit=999999", headers=admin)
        assert resp.status_code == 422
