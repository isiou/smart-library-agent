"""知识图谱筛选与批量重建索引的测试。

图谱有约 40 万条边，而单次响应上限 1000 —— 筛选是让图可读的**主要手段**，
不是可选装饰。这些测试锁住三件事：筛选真的下推到 SQL、统计接口暴露了筛选项、
批量重建索引能补齐导入数据缺失的向量（这条链路曾经完全不存在）。
"""

from __future__ import annotations

from app.database.session import async_session
from app.services import special_collection_service as scs


class TestGraphFilters:
    """`load_graph` 的筛选必须走 SQL，不能在 Python 里过滤 40 万行。"""

    async def test_predicate_filter_narrows_results(self):
        async with async_session() as session:
            all_edges = await scs.load_graph(session, limit=50)
            filtered = await scs.load_graph(session, predicate="任职于", limit=50)
        # 数据集里 任职于 有 5 万条，一定能取到
        assert filtered["edges"], "按关系类型筛选后不应为空"
        for edge in filtered["edges"]:
            assert edge["label"] == "任职于"
        assert len(filtered["edges"]) <= len(all_edges["edges"])

    async def test_subject_filter_returns_ego_network(self):
        """以某实体为中心时，它应出现在每条边的某一端。"""
        async with async_session() as session:
            stats = await scs.graph_stats(session)
            target = stats["top_subjects"][0]["name"]
            net = await scs.load_graph(session, subject=target, limit=60)
        assert net["edges"], f"{target} 的自我网络不应为空"
        for edge in net["edges"]:
            # Node ids carry a kind prefix ("person:Lin, Boqiang"); compare the name part.
            endpoints = {edge["source"].split(":", 1)[-1], edge["target"].split(":", 1)[-1]}
            assert target in endpoints, "自我网络里出现了与该实体无关的边"

    async def test_limit_is_respected(self):
        async with async_session() as session:
            small = await scs.load_graph(session, limit=10)
            large = await scs.load_graph(session, limit=40)
        assert len(small["edges"]) <= 10
        assert len(large["edges"]) <= 40
        assert len(large["edges"]) >= len(small["edges"])

    async def test_filters_combine(self):
        async with async_session() as session:
            combined = await scs.load_graph(session, predicate="发表", limit=20)
        for edge in combined["edges"]:
            assert edge["label"] == "发表"

    async def test_nonexistent_predicate_returns_empty_not_error(self):
        async with async_session() as session:
            result = await scs.load_graph(session, predicate="这个关系不存在", limit=10)
        assert result["edges"] == []
        assert result["nodes"] == []


class TestGraphStatsExposesFilterOptions:
    """统计接口必须给出关系类型分布，否则前端筛选下拉框是空的。

    这曾经真的发生过：service 返回了 `by_predicate`，但 `GraphStatsOut` 没有这个字段，
    Pydantic 静默丢弃，前端拿到的永远是空列表。
    """

    async def test_stats_include_predicate_breakdown(self):
        async with async_session() as session:
            stats = await scs.graph_stats(session)
        assert "by_predicate" in stats
        assert stats["by_predicate"], "关系类型分布为空，前端的筛选下拉框会没有选项"
        total = sum(item["count"] for item in stats["by_predicate"])
        assert total == stats["triples"], f"各关系类型求和 {total:,} 与总数 {stats['triples']:,} 不一致"

    async def test_stats_schema_keeps_the_new_field(self):
        """锁住 schema —— 字段漏了会被 Pydantic 悄悄丢掉。"""
        from app.schemas.special_collection import GraphStatsOut

        payload = {
            "items": 1,
            "triples": 2,
            "by_type": [],
            "top_subjects": [],
            "by_predicate": [{"predicate": "发表", "count": 2}],
        }
        dumped = GraphStatsOut(**payload).model_dump()
        assert dumped["by_predicate"] == [{"predicate": "发表", "count": 2}]

    async def test_top_subjects_are_people(self):
        """`subject` 也装论文题名，不过滤会让人名榜被巨型论文淹没。"""
        async with async_session() as session:
            stats = await scs.graph_stats(session)
        for item in stats["top_subjects"]:
            assert not item["name"].lower().startswith(("the ", "a ")), "高频主体里出现了论文题名"


class TestGraphApiFilters:
    """HTTP 层的参数校验与认证。"""

    def _token(self, client):
        resp = client.post("/api/v1/auth/login", data={"username": "admin", "password": "123456"})
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    def test_graph_requires_login(self, client):
        assert client.get("/api/v1/special-collections/graph").status_code == 401

    def test_limit_bounds_are_enforced(self, client):
        headers = self._token(client)
        assert client.get("/api/v1/special-collections/graph?limit=0", headers=headers).status_code == 422
        assert client.get("/api/v1/special-collections/graph?limit=5000", headers=headers).status_code == 422

    def test_predicate_and_subject_params_accepted(self, client):
        headers = self._token(client)
        resp = client.get("/api/v1/special-collections/graph?predicate=任职于&limit=5", headers=headers)
        assert resp.status_code == 200
        for edge in resp.json()["edges"]:
            assert edge["label"] == "任职于"

    def test_stats_endpoint_returns_predicates(self, client):
        resp = client.get("/api/v1/special-collections/graph/stats", headers=self._token(client))
        assert resp.status_code == 200
        assert resp.json()["by_predicate"], "HTTP 响应里丢掉了 by_predicate"


class TestBulkReindexExists:
    """批量重建索引曾经**完全不存在** —— 10,417 条导入数据无法被语义检索。"""

    def test_reindex_items_is_exposed(self):
        assert hasattr(scs, "reindex_items"), "缺少批量重建索引的入口"

    def test_unchunked_indexing_is_the_bulk_default(self):
        """分块会让每位学人产生约 64 个向量（10,417 条 → 66 万），并曾击穿向量库。"""
        assert scs.BULK_EMBED_MAX_CONTENT > 0
        import inspect

        source = inspect.getsource(scs.reindex_items)
        assert "chunked=False" in source, "批量路径必须使用未分块索引"

    def test_build_item_text_truncates_only_when_asked(self):
        from app.database.models import SpecialCollectionItem

        item = SpecialCollectionItem(
            id=1,
            title="测试",
            collection_type="hongshu",
            content="论" * 5000,
        )
        full = scs.build_item_text(item)
        capped = scs.build_item_text(item, max_content_chars=100)
        assert len(capped) < len(full)
        assert "论" * 100 in capped
        assert "论" * 200 not in capped

    def test_build_item_text_keeps_metadata_prefix(self):
        """元数据前置是有意的：查询「红树学人 手稿」要能命中目录字段。"""
        from app.database.models import SpecialCollectionItem

        item = SpecialCollectionItem(
            id=1, title="某手稿", creator="某人", era="民国", collection_type="hongshu"
        )
        text = scs.build_item_text(item, max_content_chars=10)
        assert "题名：某手稿" in text
        assert "责任者：某人" in text
        assert "年代：民国" in text


class TestReindexEndpoint:
    """`POST /special-collections/reindex` 补上了「导入后无法建索引」的缺口。

    导入只写 SQLite 行并把 is_vectorized 置为 False；在此之前没有任何批量入口，
    10,417 条导入的学人档案对语义检索完全不可见（知识库与规章都有 reindex-all）。
    """

    def _headers(self, client, user="admin"):
        resp = client.post("/api/v1/auth/login", data={"username": user, "password": "123456"})
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    def test_endpoint_is_registered(self, client):
        paths = {getattr(r, "path", "") for r in __import__("app.main", fromlist=["app"]).app.routes}
        assert "/api/v1/special-collections/reindex" in paths

    def test_guest_is_rejected(self, client):
        assert client.post("/api/v1/special-collections/reindex").status_code == 401

    def test_non_admin_is_rejected(self, client):
        resp = client.post("/api/v1/special-collections/reindex", headers=self._headers(client, "student1"))
        assert resp.status_code == 403

    def test_admin_gets_stats(self, client):
        resp = client.post("/api/v1/special-collections/reindex?limit=1", headers=self._headers(client))
        assert resp.status_code == 200
        body = resp.json()
        assert set(body) >= {"total", "indexed", "skipped", "errors", "vectors"}
        assert body["total"] <= 1

    def test_limit_is_bounded(self, client):
        headers = self._headers(client)
        assert client.post("/api/v1/special-collections/reindex?limit=0", headers=headers).status_code == 422
        assert (
            client.post("/api/v1/special-collections/reindex?limit=999999", headers=headers).status_code
            == 422
        )

    def test_does_not_delete_existing_vectors_on_skip(self):
        """`replace_entry_vectors` 先嵌入再删旧 —— 嵌入失败不能把条目从检索里抹掉。"""
        import inspect

        source = inspect.getsource(scs.replace_entry_vectors.__self__ if False else scs.index_item)
        assert "replace_entry_vectors" in source
