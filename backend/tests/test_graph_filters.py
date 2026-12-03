"""知识图谱的筛选、统计与批量重建索引"""

# GraphStatsOut 必须声明 by_predicate，否则 Pydantic 会静默丢弃

from __future__ import annotations

import pytest
from sqlalchemy import delete, func, or_, select

from app.database.models import (
    KnowledgeEntityAlias,
    KnowledgeTriple,
    SpecialCollectionItem,
)
from app.database.session import async_session
from app.services import special_collection_service as scs
from app.services.special_collection import indexing as sc_indexing


class TestGraphFilters:
    """load_graph 的筛选在 SQL 层完成并核对行数"""

    async def test_predicate_filter_narrows_results(self, graph_corpus):
        """按关系类型筛选且边数与库中行数吻合"""
        async with async_session() as session:
            all_edges = await scs.load_graph(session, limit=50)
            filtered = await scs.load_graph(session, predicate="任职于", limit=50)
            expected = (
                await session.execute(
                    select(func.count(KnowledgeTriple.id)).where(
                        KnowledgeTriple.predicate == "任职于"
                    )
                )
            ).scalar() or 0
        assert filtered["edges"], "按关系类型筛选后不应为空"
        for edge in filtered["edges"]:
            assert edge["label"] == "任职于"
        # 边数必须与库里的行数吻合（受 limit 限制），只断言非空会漏掉多筛或少筛
        assert len(filtered["edges"]) == min(expected, 50)
        assert len(filtered["edges"]) <= len(all_edges["edges"])

    async def test_subject_filter_returns_ego_network(self, graph_corpus):
        """自我网络只含与该实体相关的边且边数等于行数"""
        async with async_session() as session:
            stats = await scs.graph_stats(session)
            target = stats["top_subjects"][0]["name"]
            net = await scs.load_graph(session, subject=target, limit=60)
            expected = (
                await session.execute(
                    select(func.count(KnowledgeTriple.id)).where(
                        (KnowledgeTriple.subject == target)
                        | (KnowledgeTriple.object == target)
                    )
                )
            ).scalar() or 0
        assert net["edges"], f"{target} 的自我网络不应为空"
        for edge in net["edges"]:
            # 节点 id 带类型前缀（`person:Lin, Boqiang`），比较时只取名字那一段
            endpoints = {
                edge["source"].split(":", 1)[-1],
                edge["target"].split(":", 1)[-1],
            }
            assert target in endpoints, "自我网络里出现了与该实体无关的边"
        assert len(net["edges"]) == min(expected, 60)

    async def test_limit_is_respected(self, graph_corpus):
        """limit 真正截断边数"""
        # fixture 只有 9 条边，用 5/10 才能真正证明 limit 被应用，而不是 10 和 40 都大于 9 所以看起来都通过
        async with async_session() as session:
            small = await scs.load_graph(session, limit=5)
            large = await scs.load_graph(session, limit=10)
        assert len(small["edges"]) == 5
        assert len(large["edges"]) == min(10, graph_corpus["triples"])
        assert len(large["edges"]) > len(small["edges"])

    async def test_filters_combine(self, graph_corpus):
        """按发表关系筛选命中"""
        async with async_session() as session:
            combined = await scs.load_graph(session, predicate="发表", limit=20)
        assert combined["edges"], "发表 关系应有边"
        for edge in combined["edges"]:
            assert edge["label"] == "发表"

    async def test_unfiltered_total_matches_stats_triples(self, graph_corpus):
        """无筛选的 total 走 graph_stats 同口径快路径，截断判定必须一致"""
        async with async_session() as session:
            stats = await scs.graph_stats(session)
            small = await scs.load_graph(session, limit=5)
            full = await scs.load_graph(session, limit=stats["triples"] + 1)
        # fixture（加上演示数据）的活跃非自环三元组必然多于 5 条
        assert small["triple_count"] == 5
        assert small["truncated"] is True
        assert full["triple_count"] == stats["triples"]
        assert full["truncated"] is False

    async def test_nonexistent_predicate_returns_empty_not_error(self):
        """不存在的关系返回空图而不报错"""
        async with async_session() as session:
            result = await scs.load_graph(session, predicate="这个关系不存在", limit=10)
        assert result["edges"] == []
        assert result["nodes"] == []

    async def test_self_loop_is_neither_drawn_nor_counted(self, graph_corpus):
        """自环是抽取噪声，图谱与页头统计都不能包含它"""
        async with async_session() as session:
            item = SpecialCollectionItem(
                title="自环测试条目",
                collection_type="minnan",
                source_url="test:graph:self-loop",
            )
            session.add(item)
            await session.flush()
            session.add(
                KnowledgeTriple(
                    item_id=item.id,
                    subject="自环测试实体",
                    predicate="刊载于",
                    object="自环测试实体",
                    subject_type="work",
                    object_type="work",
                    confidence="high",
                    source_span="自环测试依据",
                )
            )
            await session.commit()
            try:
                result = await scs.load_graph(session, subject="自环测试实体", limit=10)
                stats = await scs.graph_stats(session)
                expected = (
                    await session.execute(
                        select(func.count(KnowledgeTriple.id))
                        .join(
                            SpecialCollectionItem,
                            SpecialCollectionItem.id == KnowledgeTriple.item_id,
                        )
                        .where(
                            or_(
                                SpecialCollectionItem.status.is_(None),
                                SpecialCollectionItem.status != "archived",
                            ),
                            KnowledgeTriple.subject != KnowledgeTriple.object,
                        )
                    )
                ).scalar() or 0
            finally:
                await session.execute(
                    delete(KnowledgeTriple).where(KnowledgeTriple.item_id == item.id)
                )
                await session.execute(
                    delete(SpecialCollectionItem).where(
                        SpecialCollectionItem.id == item.id
                    )
                )
                await session.commit()
        assert result["edges"] == []
        assert result["triple_count"] == 0
        assert stats["triples"] == expected
        assert (
            sum(row["count"] for row in stats["by_predicate"]) == stats["triples"]
        ), "关系类型分布与总数必须同时排除自环"


class TestGraphStatsExposesFilterOptions:
    """统计端点暴露关系类型分布"""

    async def test_stats_include_predicate_breakdown(self, graph_corpus):
        """关系类型分布齐全且求和等于总数"""
        async with async_session() as session:
            stats = await scs.graph_stats(session)
            distinct = (
                await session.execute(
                    select(func.count(func.distinct(KnowledgeTriple.predicate)))
                )
            ).scalar() or 0
        assert "by_predicate" in stats
        assert stats["by_predicate"], "关系类型分布为空，前端的筛选下拉框会没有选项"
        total = sum(item["count"] for item in stats["by_predicate"])
        assert (
            total == stats["triples"]
        ), f"各关系类型求和 {total:,} 与总数 {stats['triples']:,} 不一致"
        assert (
            len(stats["by_predicate"]) == distinct
        ), "分布少了一类关系，下拉框会缺选项"

    async def test_stats_schema_round_trips_the_service_output(
        self, graph_corpus, assert_schema_covers
    ):
        """schema 声明服务层产出的每个键"""
        from app.schemas.special_collection import GraphStatsOut

        async with async_session() as session:
            stats = await scs.graph_stats(session)
        assert_schema_covers(GraphStatsOut, stats, "graph_stats")
        # 未声明的键会被丢弃，因此原样往返同时覆盖了字段缺失与丢弃
        assert GraphStatsOut(**stats).model_dump() == stats

    async def test_top_subjects_are_people(self, graph_corpus):
        """高频主体榜只含 person 实体"""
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
            assert (
                not item["name"].lower().startswith(("the ", "a "))
            ), "高频主体里出现了论文题名"


class TestGraphApiFilters:
    """图谱 HTTP 端点的参数校验与认证"""

    def test_graph_is_browsable_by_guests_but_rejects_bad_credentials(self, client):
        """游客可浏览图谱，坏凭据返回 401"""
        assert client.get("/api/v1/special-collections/graph").status_code == 200
        assert (
            client.get(
                "/api/v1/special-collections/graph",
                headers={"Authorization": "Bearer invalid-token"},
            ).status_code
            == 401
        )

    def test_limit_bounds_are_enforced(self, client, login_headers):
        """超出范围的 limit 返回 422"""
        headers = login_headers(client, "admin")
        assert (
            client.get(
                "/api/v1/special-collections/graph?limit=0", headers=headers
            ).status_code
            == 422
        )
        assert (
            client.get(
                "/api/v1/special-collections/graph?limit=5000", headers=headers
            ).status_code
            == 422
        )

    def test_predicate_and_subject_params_accepted(
        self, client, login_headers, graph_corpus
    ):
        """端点接受 predicate 筛选"""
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

    def test_stats_endpoint_returns_predicates(
        self, client, login_headers, graph_corpus
    ):
        """HTTP 层返回的 by_predicate 与服务层一致"""
        import asyncio

        headers = login_headers(client)
        body = client.get(
            "/api/v1/special-collections/graph/stats", headers=headers
        ).json()

        async def service_stats() -> dict:
            """读取服务层统计的协程"""
            async with async_session() as session:
                return await scs.graph_stats(session)

        service = asyncio.run(service_stats())
        assert body["by_predicate"], "HTTP 响应里丢掉了 by_predicate"
        assert body["by_predicate"] == service["by_predicate"]
        assert body["indexed"] == service["indexed"]


class TestBulkReindexExists:
    """批量重建索引的粒度与文本构造"""

    async def test_bulk_reindex_delegates_granularity_to_item_type(
        self, graph_corpus, monkeypatch
    ):
        """批量路径让 index_item 按类型决定向量粒度"""
        seen: dict = {}

        def fake_index_item(item, *, chunked=None):
            """记录 chunked 参数的索引桩"""
            seen["chunked_arg"] = chunked  # 批量路径不应显式传 chunked
            seen["item_id"] = item.id
            return 1

        monkeypatch.setattr(sc_indexing, "index_item", fake_index_item)
        async with async_session() as session:
            stats = await scs.reindex_items(session, limit=1, force=True)

        assert (
            seen["chunked_arg"] is None
        ), "批量路径应让 index_item 按类型决定粒度，而不是强制 chunked"
        # 统计口径也要对得上，否则管理员看到的“已索引 N 条”是假的
        assert stats == {
            "total": 1,
            "indexed": 1,
            "skipped": 0,
            "errors": 0,
            "vectors": 1,
        }

    def test_build_item_text_truncates_only_when_asked(self):
        """显式传入上限时才截断正文"""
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
        """元数据前缀不被截断"""
        from app.database.models import SpecialCollectionItem

        item = SpecialCollectionItem(
            id=1, title="某手稿", creator="某人", era="民国", collection_type="hongshu"
        )
        text = scs.build_item_text(item, max_content_chars=10)
        assert "题名：某手稿" in text
        assert "责任者：某人" in text
        assert "年代：民国" in text


class TestReindexEndpoint:
    """批量重建索引端点的权限与统计"""

    def test_endpoint_is_registered(self, client):
        """重建端点已注册进 OpenAPI"""
        from app.main import app

        paths = set(app.openapi()["paths"])
        assert "/api/v1/special-collections/reindex" in paths

    def test_guest_is_rejected(self, client):
        """游客重建索引返回 401"""
        assert client.post("/api/v1/special-collections/reindex").status_code == 401

    def test_non_admin_is_rejected(self, client, login_headers):
        """非管理员重建索引返回 403"""
        resp = client.post(
            "/api/v1/special-collections/reindex",
            headers=login_headers(client, "student1"),
        )
        assert resp.status_code == 403

    def test_admin_gets_stats(self, client, login_headers, graph_corpus, wait_for_task):
        """管理员触发重建返回闭合的统计"""
        headers = login_headers(client)
        resp = client.post(
            "/api/v1/special-collections/reindex?limit=1", headers=headers
        )
        assert resp.status_code == 202
        task = wait_for_task(client, headers, resp.json()["task_id"])
        assert task["status"] == "done", task
        body = task["result"]
        assert set(body) >= {"total", "indexed", "skipped", "errors", "vectors"}
        assert body["total"] <= 1
        # 三个分项必须闭合，否则管理员按这个数字判断还差多少条未索引就是错的
        assert body["total"] == body["indexed"] + body["skipped"] + body["errors"]

    def test_limit_is_bounded(self, client, login_headers):
        """超出范围的 limit 返回 422"""
        headers = login_headers(client)
        assert (
            client.post(
                "/api/v1/special-collections/reindex?limit=0", headers=headers
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/v1/special-collections/reindex?limit=999999", headers=headers
            ).status_code
            == 422
        )

    def test_failed_embed_does_not_delete_existing_vectors(
        self, monkeypatch, fake_collection
    ):
        """嵌入失败时不删除旧向量"""
        from app.database import chroma
        from app.services import rag_service
        from app.services.embedding_service import EmbeddingService
        from app.services.rag_service import RAGService

        collection = fake_collection(["旧向量"])
        monkeypatch.setattr(chroma, "get_or_create_collection", lambda name: collection)
        monkeypatch.setattr(
            rag_service, "get_or_create_collection", lambda name: collection
        )

        class BrokenEmbedder:
            """必然失败的嵌入替身"""

            def embed_batch(self, texts):
                """抛出嵌入异常"""
                raise RuntimeError("嵌入后端不可用")

        monkeypatch.setattr(
            EmbeddingService, "get_instance", staticmethod(BrokenEmbedder)
        )

        with pytest.raises(RuntimeError):
            RAGService.replace_entry_vectors(
                entry_id=1,
                content="正文",
                collection_name=scs.SPECIAL_COLLECTION_CHROMA,
            )
        assert collection.deleted == [], "嵌入失败却删除了向量，条目会从检索里静默消失"
        assert collection.added == [], "嵌入失败却写入了向量"


class TestPredicateNormalisation:
    """近义谓词归一"""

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
        """近义谓词归并到规范形式"""
        assert scs.normalize_predicate(raw) == expected

    @pytest.mark.parametrize(
        "canonical", ["发表", "发表日期", "刊载于", "任职于", "著有", "收录于"]
    )
    def test_canonical_forms_are_untouched(self, canonical):
        """规范谓词原样保留"""
        assert scs.normalize_predicate(canonical) == canonical

    def test_unknown_predicates_pass_through(self):
        """未知谓词原样透传"""
        assert scs.normalize_predicate("某个新关系") == "某个新关系"

    def test_blank_is_blank(self):
        """空白谓词归一为空串"""
        assert scs.normalize_predicate("") == ""
        assert scs.normalize_predicate("   ") == ""

    def test_parser_applies_normalisation(self):
        """解析时即应用谓词归一"""
        raw = (
            '[{"subject":"甲","predicate":"发表于","object":"某刊",'
            '"subject_type":"person","object_type":"work","evidence":"原文"}]'
        )
        triples = scs._parse_triples(raw)
        assert len(triples) == 1
        assert triples[0].predicate == "发表"

    async def test_existing_data_is_normalised(self, graph_corpus):
        """库里不残留近义谓词"""
        async with async_session() as session:
            rows = (
                (await session.execute(select(KnowledgeTriple.predicate).distinct()))
                .scalars()
                .all()
            )
        assert rows, "没有任何三元组，这条检查会永远通过"
        leftovers = [p for p in rows if p and scs.normalize_predicate(p) != p]
        assert not leftovers, f"仍存在未归一的谓词：{leftovers}"


class TestEntityIdentity:
    """实体唯一性与节点 id 格式"""

    async def test_no_duplicate_labels_in_ego_network(self, graph_corpus):
        """同一实体不裂成多个节点"""
        async with async_session() as session:
            net = await scs.load_graph(session, subject=graph_corpus["hub"], limit=60)
        labels = [n["label"] for n in net["nodes"]]
        duplicates = sorted({label for label in labels if labels.count(label) > 1})
        assert not duplicates, f"同一实体裂成了多个节点：{duplicates}"

    async def test_ego_network_is_one_connected_component(self, graph_corpus):
        """自我网络是单一连通分量"""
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
        assert (
            not isolated
        ), f"有 {len(isolated)} 个节点与主体不相连：{sorted(isolated)[:5]}"

    async def test_specific_kind_wins_over_concept(self, graph_corpus):
        """合并时保留最具体的类型"""
        async with async_session() as session:
            net = await scs.load_graph(session, subject=graph_corpus["hub"], limit=60)
        hub = [n for n in net["nodes"] if n["label"] == graph_corpus["hub"]]
        assert len(hub) == 1, "枢纽实体应该有且只有一个节点"
        assert (
            hub[0]["kind"] == "org"
        ), f"类型应为 org（更具体），实际是 {hub[0]['kind']} —— 合并时没有按具体程度取类型"

    async def test_every_node_has_a_kind_prefix(self, graph_corpus):
        """节点 id 带与 kind 一致的类型前缀"""
        async with async_session() as session:
            net = await scs.load_graph(session, limit=50)
        assert net["nodes"], "图谱为空，这条检查会永远通过"
        for node in net["nodes"]:
            assert ":" in node["id"], f"节点 id 缺少类型前缀：{node['id']}"
            prefix, _, name = node["id"].partition(":")
            assert prefix == node["kind"], f"{node['id']} 的前缀与 kind 不一致"
            assert name == node["label"], f"{node['id']} 的名称部分与 label 不一致"


class TestListItemPayload:
    """列表卡片不返回完整正文"""

    def test_search_omits_content_by_default(self, client, graph_corpus):
        """检索默认省略正文"""
        body = client.get(
            "/api/v1/special-collections/search", params={"size": 5}
        ).json()
        assert body["items"]
        assert all(item["content"] is None for item in body["items"])

    def test_search_can_explicitly_include_content(self, client, graph_corpus):
        """可显式要求携带正文"""
        body = client.get(
            "/api/v1/special-collections/search",
            params={"size": 5, "include_content": True},
        ).json()
        assert any(item["content"] for item in body["items"])


class TestKeywordNormalisation:
    """关键词的展平与去重"""

    def test_json_string_from_raw_sql_is_flattened(self):
        """JSON 字符串形式的 keywords 被解析展平"""
        assert scs.flatten_keywords('["陈嘉庚", "人类"]') == ["陈嘉庚", "人类"]
        assert scs.flatten_keywords('{"journals": ["Wetlands"], "paper_count": 3}') == [
            "Wetlands"
        ]

    def test_duplicate_keywords_are_removed_in_order(self):
        """重复关键词按原序去除"""
        assert scs.flatten_keywords(["闽南", "闽南", "嘉庚"]) == ["闽南", "嘉庚"]


class TestKeywordFocus:
    """关键词聚焦子图"""

    async def test_keyword_focus_returns_keyword_node_and_relations(self, graph_corpus):
        """关键词聚焦返回关键词节点与命中资料"""
        async with async_session() as session:
            result = await scs.load_graph(session, keyword="嘉庚", limit=60)
        ids = {node["id"] for node in result["nodes"]}
        assert "keyword:嘉庚" in ids, "关键词本身没有成为节点"
        keyword_node = next(
            node for node in result["nodes"] if node["id"] == "keyword:嘉庚"
        )
        assert keyword_node["label"].startswith(
            "#"
        ), "关键词节点必须与同名实体在视觉上区分"
        assert result["edges"], "关键词聚焦返回了空关系"
        assert result["focus"]["type"] == "keyword"
        assert result["focus"]["matched"] is True
        assert result["focus"]["item_count"] >= 1
        # 命中的资料必须包含“嘉庚沿革”这条 fixture，而不是只返回关键词节点
        assert any(
            item["title"] == "图谱语料：嘉庚沿革" for item in result["focus"]["items"]
        )

    async def test_keyword_focus_links_item_creator_and_triples(self, graph_corpus):
        """关键词聚焦连接资料责任者与三元组"""
        async with async_session() as session:
            result = await scs.load_graph(session, keyword="嘉庚", limit=60)
        # fixture 里的条目 creator 是“测试”，关键词应有一条“关联资料”边指向它
        labels = {node["label"] for node in result["nodes"]}
        assert "测试" in labels
        assert any(edge["label"] == "关联资料" for edge in result["edges"])
        assert any(
            edge["label"] == "创办" for edge in result["edges"]
        ), "命中资料的三元组没有进入关键词图，跨资料关系仍然断裂"

    async def test_keyword_items_respect_collection_type(self, graph_corpus):
        """关键词命中的资料也要服从类别筛选，否则图中会出现被筛掉的类别"""
        async with async_session() as session:
            hongshu = await scs.load_graph(
                session, keyword="红树", collection_type="hongshu", limit=60
            )
            minnan = await scs.load_graph(
                session, keyword="红树", collection_type="minnan", limit=60
            )
        assert hongshu["focus"]["item_count"] >= 1
        assert all(
            item["collection_type"] == "hongshu" for item in hongshu["focus"]["items"]
        )
        assert (
            minnan["focus"]["item_count"] == 0
        ), "类别筛选没有作用到关键词命中的资料上"
        assert [node["id"] for node in minnan["nodes"]] == ["keyword:红树"]

    async def test_unknown_keyword_still_returns_the_keyword_node(self, graph_corpus):
        """未命中资料时仍返回关键词节点与说明"""
        async with async_session() as session:
            result = await scs.load_graph(
                session, keyword="完全不存在的关键词", limit=60
            )
        assert [node["id"] for node in result["nodes"]] == [
            "keyword:完全不存在的关键词"
        ]
        assert result["focus"]["matched"] is False
        assert result["focus"]["note"]

    def test_keyword_and_subject_are_mutually_exclusive(self, client):
        """keyword 与 subject 同时给出返回 422"""
        resp = client.get(
            "/api/v1/special-collections/graph",
            params={"keyword": "嘉庚", "subject": "陈嘉庚"},
        )
        assert resp.status_code == 422

    def test_keyword_endpoint_returns_focus_payload(self, client, graph_corpus):
        """端点返回关键词聚焦摘要"""
        resp = client.get(
            "/api/v1/special-collections/graph",
            params={"keyword": "嘉庚", "limit": 20},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["focus"]["type"] == "keyword"
        assert body["focus"]["node_id"] == "keyword:嘉庚"
        assert body["edge_count"] >= 1


class TestKeywordEntityCollision:
    """关键词与实体同名时按实体自我网络处理"""

    async def test_same_name_keyword_matches_entity_ego_network(self, graph_corpus):
        """同名关键词与实体聚焦得到同一张自我网络"""
        async with async_session() as session:
            by_keyword = await scs.load_graph(
                session, keyword="厦门大学嘉庚学院", limit=60
            )
            by_subject = await scs.load_graph(
                session, subject="厦门大学嘉庚学院", limit=60
            )

        labels = [node["label"] for node in by_keyword["nodes"]]
        assert labels.count("厦门大学嘉庚学院") == 1, "同名关键词与实体各建了一个节点"
        assert not any(
            node["id"].startswith("keyword:") for node in by_keyword["nodes"]
        )
        anchor = next(
            n for n in by_keyword["nodes"] if n["label"] == "厦门大学嘉庚学院"
        )
        assert anchor["kind"] == "org"
        assert by_keyword["focus"]["node_id"] == anchor["id"]
        assert (
            by_keyword["focus"]["type"] == "entity"
        ), "同名关键词必须走实体聚焦，不能只取命中资料的三元组"
        assert by_keyword["focus"]["requested"] == "厦门大学嘉庚学院"
        assert "已有实体" in by_keyword["focus"]["note"]
        # 两种入口必须得到同一张自我网络；只断言节点数会漏掉“边被关键词资料截断”
        assert {node["id"] for node in by_keyword["nodes"]} == {
            node["id"] for node in by_subject["nodes"]
        }
        assert {
            (edge["source"], edge["label"], edge["target"])
            for edge in by_keyword["edges"]
        } == {
            (edge["source"], edge["label"], edge["target"])
            for edge in by_subject["edges"]
        }
        assert by_keyword["focus"]["edge_count"] == len(
            by_keyword["edges"]
        ), "聚焦摘要的关系数必须与画布一致"

    async def test_alias_keyword_reuses_the_canonical_entity(self, graph_corpus):
        """别名关键词命中规范实体"""
        async with async_session() as session:
            session.add(
                KnowledgeEntityAlias(alias="嘉庚", canonical="陈嘉庚", note="简称别名")
            )
            await session.commit()
            try:
                result = await scs.load_graph(session, keyword="嘉庚", limit=60)
            finally:
                await session.execute(
                    delete(KnowledgeEntityAlias).where(
                        KnowledgeEntityAlias.alias == "嘉庚"
                    )
                )
                await session.commit()
        assert not any(node["id"].startswith("keyword:") for node in result["nodes"])
        assert any(node["id"] == "person:陈嘉庚" for node in result["nodes"])
        assert result["focus"]["node_id"] == "person:陈嘉庚"
        assert result["focus"]["type"] == "entity"
        assert result["focus"]["requested"] == "嘉庚"

    async def test_entity_outside_the_collection_filter_keeps_keyword_mode(
        self, graph_corpus
    ):
        """实体不在当前类别筛选内时保持关键词模式"""
        async with async_session() as session:
            result = await scs.load_graph(
                session, keyword="陈嘉庚", collection_type="hongshu", limit=60
            )
        assert result["focus"]["type"] == "keyword"
        assert result["focus"]["node_id"] == "keyword:陈嘉庚"
        assert not any(node["id"] == "person:陈嘉庚" for node in result["nodes"])

    async def test_prefix_keyword_is_not_fuzzy_promoted_to_entity(self, graph_corpus):
        """前缀关键词不被模糊提升为实体"""
        async with async_session() as session:
            result = await scs.load_graph(session, keyword="厦门大", limit=60)
        assert result["focus"]["type"] == "keyword"
        assert result["focus"]["node_id"] == "keyword:厦门大"
        assert not any(
            node["label"] == "厦门大学" for node in result["nodes"]
        ), "前缀关键词被模糊提升成了实体，模式判定必须只认精确存在"


class TestEntityAlignmentAndFusion:
    """实体对齐与关系融合"""

    async def test_alias_table_merges_surface_forms(self, graph_corpus):
        """别名写法的主体边合并到规范实体"""
        async with async_session() as session:
            session.add(
                KnowledgeEntityAlias(
                    alias="嘉庚先生", canonical="陈嘉庚", note="敬称别名"
                )
            )
            session.add(
                KnowledgeTriple(
                    item_id=graph_corpus["item_ids"][0],
                    subject="嘉庚先生",
                    predicate="创办",
                    object="集美学校",
                    subject_type="person",
                    object_type="org",
                    confidence="high",
                    source_span="测试别名依据",
                )
            )
            await session.commit()
            try:
                result = await scs.load_graph(session, subject="陈嘉庚", limit=60)
                assert any(node["label"] == "陈嘉庚" for node in result["nodes"])
                assert not any(node["label"] == "嘉庚先生" for node in result["nodes"])
            finally:
                await session.execute(
                    delete(KnowledgeTriple).where(
                        KnowledgeTriple.item_id == graph_corpus["item_ids"][0],
                        KnowledgeTriple.subject == "嘉庚先生",
                    )
                )
                await session.execute(
                    delete(KnowledgeEntityAlias).where(
                        KnowledgeEntityAlias.alias == "嘉庚先生"
                    )
                )
                await session.commit()

    async def test_duplicate_relations_are_fused(self, graph_corpus):
        """同一关系的多条三元组融合为一条边"""
        async with async_session() as session:
            rows = [
                KnowledgeTriple(
                    item_id=graph_corpus["item_ids"][index],
                    subject="融合测试人物",
                    predicate="任职于",
                    object="融合测试机构",
                    subject_type="person",
                    object_type="org",
                    confidence="high",
                    source_span=f"测试依据 {index}",
                )
                for index in (0, 1)
            ]
            session.add_all(rows)
            await session.commit()
            try:
                result = await scs.load_graph(session, subject="融合测试人物", limit=60)
                assert result["triple_count"] == 2
                assert result["edge_count"] == 1, "同一关系没有融合成一条边"
                edge = result["edges"][0]
                assert edge["count"] == 2
                assert len(edge["item_ids"]) == 2
                assert edge["evidence"]
            finally:
                await session.execute(
                    delete(KnowledgeTriple).where(
                        KnowledgeTriple.subject == "融合测试人物"
                    )
                )
                await session.commit()

    async def test_kind_override_stabilises_entity_across_queries(self, graph_corpus):
        """同一实体在不同聚焦方式下类型一致"""
        async with async_session() as session:
            by_subject = await scs.load_graph(session, subject="陈嘉庚", limit=60)
            by_keyword = await scs.load_graph(session, keyword="陈嘉庚", limit=60)
        subject_node = next(
            node for node in by_subject["nodes"] if node["label"] == "陈嘉庚"
        )
        keyword_nodes = [
            node for node in by_keyword["nodes"] if node["label"] == "陈嘉庚"
        ]
        assert keyword_nodes, "关键词图里没有陈嘉庚实体"
        assert subject_node["kind"] == keyword_nodes[0]["kind"] == "person"


class TestCrossDocumentFocus:
    """聚焦摘要的跨资料信息"""

    async def test_focus_summary_includes_items_keywords_and_categories(
        self, graph_corpus
    ):
        """聚焦摘要包含命中资料、关键词与类别"""
        async with async_session() as session:
            result = await scs.load_graph(session, subject="陈嘉庚", limit=60)
        focus = result["focus"]
        assert focus["type"] == "entity"
        assert focus["node_id"] == "person:陈嘉庚"
        assert focus["matched"] is True
        assert any(item["title"] == "图谱语料：嘉庚沿革" for item in focus["items"])
        keywords = {row["name"] for row in focus["keywords"]}
        assert {"陈嘉庚", "嘉庚", "闽南"} <= keywords
        assert any(row["type"] == "minnan" for row in focus["categories"])

    async def test_fuzzy_subject_resolves_to_a_real_entity(self, graph_corpus):
        """模糊主体解析到真实实体"""
        async with async_session() as session:
            result = await scs.load_graph(session, subject="厦门大", limit=60)
        assert result["focus"]["fuzzy"] is True
        assert result["focus"]["resolved"] == "厦门大学"
        assert result["edges"]

    async def test_archived_item_is_not_in_graph_or_suggestions(self, graph_corpus):
        """归档条目的三元组不进图谱与联想"""
        async with async_session() as session:
            item = SpecialCollectionItem(
                title="归档测试条目",
                collection_type="minnan",
                status="archived",
                source_url="test:archived:graph",
            )
            session.add(item)
            await session.flush()
            session.add(
                KnowledgeTriple(
                    item_id=item.id,
                    subject="归档测试实体",
                    predicate="位于",
                    object="测试地点",
                    subject_type="org",
                    object_type="place",
                )
            )
            await session.commit()
            try:
                graph = await scs.load_graph(session, subject="归档测试实体", limit=20)
                suggestions = await scs.entity_suggestions(session, "归档测试")
                assert graph["edges"] == []
                assert all(row["name"] != "归档测试实体" for row in suggestions)
            finally:
                await session.delete(item)
                await session.commit()

    async def test_stats_expose_keywords_and_archived_count(self, graph_corpus):
        """统计暴露热门关键词与归档计数"""
        async with async_session() as session:
            stats = await scs.graph_stats(session)
        names = {row["name"] for row in stats["top_keywords"]}
        assert {"陈嘉庚", "红树"} <= names
        assert "archived" in stats
