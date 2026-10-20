"""知识图谱筛选、统计与批量重建索引的测试。

图谱有约 40 万条边，而单次响应上限 1000 —— 筛选是让图可读的主要手段，
不是可选装饰。这些测试锁住四件事：

1) 筛选真的下推到 SQL，且返回的边数与库里的行数一致；
2) 统计端点暴露了筛选项。回归绊线：`GraphStatsOut` 缺 `by_predicate` 声明时，
   Pydantic 会把它静默丢弃，下拉框永远是空的而端点仍返回 200；
3) 一个实体只能有一个节点，否则图谱会静默断成几簇；
4) 批量重建索引能补齐导入数据缺失的向量 —— 这条路径必须存在，
   否则导入的学人档案根本进不了语义检索。

断言的行来自 `graph_corpus` fixture，不依赖开放数据导入。
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.database.models import KnowledgeTriple
from app.database.session import async_session
from app.services import special_collection_service as scs


class TestGraphFilters:
    """`load_graph` 的筛选必须走 SQL，不能在 Python 里过滤 40 万行。"""

    async def test_predicate_filter_narrows_results(self, graph_corpus):
        async with async_session() as session:
            all_edges = await scs.load_graph(session, limit=50)
            filtered = await scs.load_graph(session, predicate="任职于", limit=50)
            expected = (
                await session.execute(
                    select(func.count(KnowledgeTriple.id)).where(KnowledgeTriple.predicate == "任职于")
                )
            ).scalar() or 0
        assert filtered["edges"], "按关系类型筛选后不应为空"
        for edge in filtered["edges"]:
            assert edge["label"] == "任职于"
        # 边数必须与库里的行数吻合（受 limit 限制），只断言"非空"会漏掉多筛/少筛
        assert len(filtered["edges"]) == min(expected, 50)
        assert len(filtered["edges"]) <= len(all_edges["edges"])

    async def test_subject_filter_returns_ego_network(self, graph_corpus):
        """以某实体为中心时，它应出现在每条边的某一端，且边数等于库里的行数。"""
        async with async_session() as session:
            stats = await scs.graph_stats(session)
            target = stats["top_subjects"][0]["name"]
            net = await scs.load_graph(session, subject=target, limit=60)
            expected = (
                await session.execute(
                    select(func.count(KnowledgeTriple.id)).where(
                        (KnowledgeTriple.subject == target) | (KnowledgeTriple.object == target)
                    )
                )
            ).scalar() or 0
        assert net["edges"], f"{target} 的自我网络不应为空"
        for edge in net["edges"]:
            # 节点 id 带类型前缀（`person:Lin, Boqiang`），比较时只取名字那一段。
            endpoints = {
                edge["source"].split(":", 1)[-1],
                edge["target"].split(":", 1)[-1],
            }
            assert target in endpoints, "自我网络里出现了与该实体无关的边"
        assert len(net["edges"]) == min(expected, 60)

    async def test_limit_is_respected(self, graph_corpus):
        async with async_session() as session:
            small = await scs.load_graph(session, limit=10)
            large = await scs.load_graph(session, limit=40)
        assert len(small["edges"]) <= 10
        assert len(large["edges"]) <= 40
        assert len(large["edges"]) >= len(small["edges"])

    async def test_filters_combine(self, graph_corpus):
        async with async_session() as session:
            combined = await scs.load_graph(session, predicate="发表", limit=20)
        assert combined["edges"], "发表 关系应有边"
        for edge in combined["edges"]:
            assert edge["label"] == "发表"

    async def test_nonexistent_predicate_returns_empty_not_error(self):
        async with async_session() as session:
            result = await scs.load_graph(session, predicate="这个关系不存在", limit=10)
        assert result["edges"] == []
        assert result["nodes"] == []


class TestGraphStatsExposesFilterOptions:
    """统计端点必须给出关系类型分布，否则前端筛选下拉框是空的。

    回归绊线：service 返回了 `by_predicate`，但 `GraphStatsOut` 没有这个字段，
    Pydantic 静默丢弃，前端拿到的永远是空列表。
    """

    async def test_stats_include_predicate_breakdown(self, graph_corpus):
        async with async_session() as session:
            stats = await scs.graph_stats(session)
            distinct = (
                await session.execute(select(func.count(func.distinct(KnowledgeTriple.predicate))))
            ).scalar() or 0
        assert "by_predicate" in stats
        assert stats["by_predicate"], "关系类型分布为空，前端的筛选下拉框会没有选项"
        total = sum(item["count"] for item in stats["by_predicate"])
        assert total == stats["triples"], f"各关系类型求和 {total:,} 与总数 {stats['triples']:,} 不一致"
        assert len(stats["by_predicate"]) == distinct, "分布少了一类关系，下拉框会缺选项"

    async def test_stats_schema_round_trips_the_service_output(self, graph_corpus, assert_schema_covers):
        """锁住 schema —— 服务层产出的每个键都必须声明，漏了会被 Pydantic 悄悄丢掉。"""
        from app.schemas.special_collection import GraphStatsOut

        async with async_session() as session:
            stats = await scs.graph_stats(session)
        assert_schema_covers(GraphStatsOut, stats, "graph_stats")
        # 未声明的键会被丢弃，因此"原样往返"同时覆盖了字段缺失与丢弃
        assert GraphStatsOut(**stats).model_dump() == stats

    async def test_top_subjects_are_people(self, graph_corpus):
        """`subject` 也装论文题名，不过滤会让人名榜被巨型论文淹没。"""
        async with async_session() as session:
            stats = await scs.graph_stats(session)
            people = (
                (
                    await session.execute(
                        select(KnowledgeTriple.subject)
                        .where(KnowledgeTriple.subject_type == "person")
                        .distinct()
                    )
                )
                .scalars()
                .all()
            )
        assert stats["top_subjects"], "高频主体为空，无法判断是否混入了论文题名"
        for item in stats["top_subjects"]:
            assert item["name"] in people, f"{item['name']} 不是 person 主体"
            assert not item["name"].lower().startswith(("the ", "a ")), "高频主体里出现了论文题名"


class TestGraphApiFilters:
    """HTTP 层的参数校验与认证。"""

    def test_graph_is_browsable_by_guests_but_rejects_bad_credentials(self, client):
        assert client.get("/api/v1/special-collections/graph").status_code == 200
        assert (
            client.get(
                "/api/v1/special-collections/graph",
                headers={"Authorization": "Bearer invalid-token"},
            ).status_code
            == 401
        )

    def test_limit_bounds_are_enforced(self, client, login_headers):
        headers = login_headers(client, "admin")
        assert client.get("/api/v1/special-collections/graph?limit=0", headers=headers).status_code == 422
        assert client.get("/api/v1/special-collections/graph?limit=5000", headers=headers).status_code == 422

    def test_predicate_and_subject_params_accepted(self, client, login_headers, graph_corpus):
        headers = login_headers(client, "admin")
        resp = client.get(
            "/api/v1/special-collections/graph?predicate=任职于&limit=5",
            headers=headers,
        )
        assert resp.status_code == 200
        edges = resp.json()["edges"]
        assert edges, "按关系类型筛选后 HTTP 响应为空"
        for edge in edges:
            assert edge["label"] == "任职于"

    def test_stats_endpoint_returns_predicates(self, client, login_headers, graph_corpus):
        """HTTP 层不得丢掉 `by_predicate` —— 必须与服务层逐项一致。"""
        import asyncio

        headers = login_headers(client)
        body = client.get("/api/v1/special-collections/graph/stats", headers=headers).json()

        async def service_stats() -> dict:
            async with async_session() as session:
                return await scs.graph_stats(session)

        service = asyncio.run(service_stats())
        assert body["by_predicate"], "HTTP 响应里丢掉了 by_predicate"
        assert body["by_predicate"] == service["by_predicate"]
        assert body["indexed"] == service["indexed"]


class TestBulkReindexExists:
    """导入的学人档案必须能被批量重建索引 —— 缺了它，语义检索一条都搜不到。"""

    async def test_bulk_reindex_delegates_granularity_to_item_type(self, graph_corpus, monkeypatch):
        """批量路径不覆盖 `chunked`，粒度交给 `index_item` 按 `collection_type` 决定。

        分块学人会击穿向量库（见 `test_special_collection_indexing`），但非学人长文需要尾部
        也可检索 —— 所以学人走单向量 + 截断，其余走分块 + 不截断。
        """
        seen: dict = {}

        def fake_index_item(item, *, chunked=None):
            seen["chunked_arg"] = chunked  # 批量路径不应显式传 chunked
            seen["item_id"] = item.id
            return 1

        monkeypatch.setattr(scs, "index_item", fake_index_item)
        async with async_session() as session:
            stats = await scs.reindex_items(session, limit=1, force=True)

        assert seen["chunked_arg"] is None, "批量路径应让 index_item 按类型决定粒度，而不是强制 chunked"
        # 统计口径也要对得上，否则管理员看到的「已索引 N 条」是假的
        assert stats == {
            "total": 1,
            "indexed": 1,
            "skipped": 0,
            "errors": 0,
            "vectors": 1,
        }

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
    导入的学人档案对语义检索完全不可见（知识库与规章都有 reindex-all）。
    """

    def test_endpoint_is_registered(self, client):
        from app.main import app

        paths = {getattr(route, "path", "") for route in app.routes}
        assert "/api/v1/special-collections/reindex" in paths

    def test_guest_is_rejected(self, client):
        assert client.post("/api/v1/special-collections/reindex").status_code == 401

    def test_non_admin_is_rejected(self, client, login_headers):
        resp = client.post(
            "/api/v1/special-collections/reindex",
            headers=login_headers(client, "student1"),
        )
        assert resp.status_code == 403

    def test_admin_gets_stats(self, client, login_headers, graph_corpus):
        resp = client.post("/api/v1/special-collections/reindex?limit=1", headers=login_headers(client))
        assert resp.status_code == 200
        body = resp.json()
        assert set(body) >= {"total", "indexed", "skipped", "errors", "vectors"}
        assert body["total"] <= 1
        # 三个分项必须闭合，否则管理员按这个数字判断"还差多少条未索引"就是错的
        assert body["total"] == body["indexed"] + body["skipped"] + body["errors"]

    def test_limit_is_bounded(self, client, login_headers):
        headers = login_headers(client)
        assert client.post("/api/v1/special-collections/reindex?limit=0", headers=headers).status_code == 422
        assert (
            client.post("/api/v1/special-collections/reindex?limit=999999", headers=headers).status_code
            == 422
        )

    def test_failed_embed_does_not_delete_existing_vectors(self, monkeypatch, fake_collection):
        """`replace_entry_vectors` 先算嵌入再删旧向量 —— 嵌入失败不能把条目从检索里抹掉。

        回归绊线：这个用例一度只断言源码里出现 `replace_entry_vectors` 字样，
        任何注释都能满足，等于没有守卫。现在真的让它失败一次：顺序只要被改成
        「先删后嵌」，`deleted` 就不为空。
        """
        from app.database import chroma
        from app.services import rag_service
        from app.services.embedding_service import EmbeddingService
        from app.services.rag_service import RAGService

        collection = fake_collection(["旧向量"])
        monkeypatch.setattr(chroma, "get_or_create_collection", lambda name: collection)
        monkeypatch.setattr(rag_service, "get_or_create_collection", lambda name: collection)

        class BrokenEmbedder:
            def embed_batch(self, texts):
                raise RuntimeError("嵌入后端不可用")

        monkeypatch.setattr(EmbeddingService, "get_instance", staticmethod(BrokenEmbedder))

        with pytest.raises(RuntimeError):
            RAGService.replace_entry_vectors(
                entry_id=1,
                content="正文",
                collection_name=scs.SPECIAL_COLLECTION_CHROMA,
            )
        assert collection.deleted == [], "嵌入失败却删除了向量，条目会从检索里静默消失"
        assert collection.added == [], "嵌入失败却写入了向量"


class TestPredicateNormalisation:
    """LLM 抽取会产生近义谓词，让图谱筛选出现重复选项。

    实测修正前有 12 类谓词，其中 8 类其实是同一批关系的不同写法
    （发表于 / 发表论文于 / 发表期刊为 / 发表年份 …）。
    """

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("发表于", "发表"),
            ("发表论文于", "发表"),
            ("发表期刊为", "刊载于"),
            ("刊载", "刊载于"),
            ("刊登于", "刊载于"),
            ("任职", "任职于"),
            ("就职于", "任职于"),
            ("著作有", "著有"),
            ("撰写", "著有"),
            ("发表年份", "发表日期"),
            ("年份为", "发表日期"),
            ("收录", "收录于"),
            ("类别为", "特藏类别为"),
        ],
    )
    def test_synonyms_collapse(self, raw, expected):
        assert scs.normalize_predicate(raw) == expected

    @pytest.mark.parametrize("canonical", ["发表", "发表日期", "刊载于", "任职于", "著有", "收录于"])
    def test_canonical_forms_are_untouched(self, canonical):
        """确定性生成的三元组已经是规范写法，归一化不得改写它们。"""
        assert scs.normalize_predicate(canonical) == canonical

    def test_unknown_predicates_pass_through(self):
        assert scs.normalize_predicate("某个新关系") == "某个新关系"

    def test_blank_is_blank(self):
        assert scs.normalize_predicate("") == ""
        assert scs.normalize_predicate("   ") == ""

    def test_parser_applies_normalisation(self):
        """归一化必须在解析时生效，否则新抽取的数据又会写出近义谓词。"""
        raw = (
            '[{"subject":"甲","predicate":"发表于","object":"某刊",'
            '"subject_type":"person","object_type":"work","evidence":"原文"}]'
        )
        triples = scs._parse_triples(raw)
        assert len(triples) == 1
        assert triples[0].predicate == "发表"

    async def test_existing_data_is_normalised(self, graph_corpus):
        """库里不应再残留近义谓词，否则筛选下拉框会出现重复选项。"""
        async with async_session() as session:
            rows = (await session.execute(select(KnowledgeTriple.predicate).distinct())).scalars().all()
        assert rows, "没有任何三元组，这条检查会永远通过"
        leftovers = [p for p in rows if p and scs.normalize_predicate(p) != p]
        assert not leftovers, f"仍存在未归一的谓词：{leftovers}"


class TestEntityIdentity:
    """同一个实体只能有一个节点。

    节点 id 是 `{kind}:{name}`，而同一个名字在不同三元组里可能带着不同类型 ——
    「厦门大学嘉庚学院」作为主语时是 `org`，作为「图书馆 所属机构为 …」的宾语时是
    `concept`。于是同一实体裂成两个节点，图谱被静默切成两簇，看起来毫无关系。
    用户看到的现象是「信息怎么这么离散」。

    名字本身就是这个图谱的身份：三元组里存的是字符串，没有实体表。
    所以这些用例盯着「一个名字 = 一个节点」。
    """

    async def test_no_duplicate_labels_in_ego_network(self, graph_corpus):
        async with async_session() as session:
            net = await scs.load_graph(session, subject=graph_corpus["hub"], limit=60)
        labels = [n["label"] for n in net["nodes"]]
        duplicates = sorted({label for label in labels if labels.count(label) > 1})
        assert not duplicates, f"同一实体裂成了多个节点：{duplicates}"

    async def test_ego_network_is_one_connected_component(self, graph_corpus):
        """裂成两个节点时图谱会变成互不相连的两块 —— 这是最直观的症状。"""
        async with async_session() as session:
            net = await scs.load_graph(session, subject=graph_corpus["hub"], limit=60)
        assert net["nodes"], "枢纽实体的自我网络是空的"

        adjacency: dict[str, set[str]] = {n["id"]: set() for n in net["nodes"]}
        for edge in net["edges"]:
            adjacency[edge["source"]].add(edge["target"])
            adjacency[edge["target"]].add(edge["source"])

        seen: set[str] = set()
        stack = [next(iter(adjacency))]
        while stack:
            node_id = stack.pop()
            if node_id in seen:
                continue
            seen.add(node_id)
            stack.extend(adjacency[node_id] - seen)

        isolated = set(adjacency) - seen
        assert not isolated, f"有 {len(isolated)} 个节点与主体不相连：{sorted(isolated)[:5]}"

    async def test_specific_kind_wins_over_concept(self, graph_corpus):
        """合并时保留最具体的类型，不要被默认的 `concept` 覆盖。"""
        async with async_session() as session:
            net = await scs.load_graph(session, subject=graph_corpus["hub"], limit=60)
        hub = [n for n in net["nodes"] if n["label"] == graph_corpus["hub"]]
        assert len(hub) == 1, "枢纽实体应该有且只有一个节点"
        assert hub[0]["kind"] == "org", (
            f"类型应为 org（更具体），实际是 {hub[0]['kind']} —— 合并时没有按具体程度取类型"
        )

    async def test_every_node_has_a_kind_prefix(self, graph_corpus):
        """前端 `kindOf()` 靠 `kind:name` 取类型上色，格式不能变。"""
        async with async_session() as session:
            net = await scs.load_graph(session, limit=50)
        assert net["nodes"], "图谱为空，这条检查会永远通过"
        for node in net["nodes"]:
            assert ":" in node["id"], f"节点 id 缺少类型前缀：{node['id']}"
            prefix, _, name = node["id"].partition(":")
            assert prefix == node["kind"], f"{node['id']} 的前缀与 kind 不一致"
            assert name == node["label"], f"{node['id']} 的名称部分与 label 不一致"
