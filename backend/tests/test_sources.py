"""RAG 参考来源收集的守卫"""

# 回归绊线：agent 任务内部对收集器的修改必须能让创建它的 HTTP 处理器看到，否则不会报错，只是引用列表静默变空

import asyncio

import pytest

from app.utils.context import (
    SourcesCollector,
    current_sources,
    get_sources_collector,
)


class TestSourcesCollector:
    def test_renumbers_sequentially(self):
        """引用编号由收集器统一重排，不沿用检索结果自带的下标"""
        collector = SourcesCollector()
        collector.add([{"index": 5, "title": "a"}, {"index": 9, "title": "b"}])
        assert [item["index"] for item in collector.items] == [1, 2]

    def test_deduplicates_across_calls(self):
        """同一条目跨多次调用只出现一次，否则用户看到重复来源"""
        collector = SourcesCollector()
        source = {"entry_id": 1, "title": "t", "source": "pdf", "category": "c"}
        collector.add([source])
        collector.add([dict(source)])
        assert len(collector) == 1

    def test_accepts_same_entry_from_different_collections(self):
        """去重键包含 collection，同名条目来自不同库时各算一条"""
        collector = SourcesCollector()
        collector.add([{"entry_id": 1, "title": "t", "source": "pdf", "category": "a"}])
        collector.add([{"entry_id": 1, "title": "t", "source": "pdf", "category": "b"}])
        assert len(collector) == 2

    def test_items_returns_a_copy(self):
        """`items` 返回副本：调用方改它不能污染收集器内部状态"""
        collector = SourcesCollector()
        collector.add([{"entry_id": 1, "title": "t"}])
        collector.items[0]["title"] = "mutated"
        assert collector.items[0]["title"] == "t"

    def test_empty_collector(self):
        """没有检索时为空列表，而不是 None"""
        assert SourcesCollector().items == []

    def test_carries_title_through(self):
        """题名必须原样带到引用项里，前端来源列表显示的就是它"""
        collector = SourcesCollector()
        collector.add([{"entry_id": 1, "title": "借阅规则", "score": 0.9}])
        assert collector.items[0]["title"] == "借阅规则"


class TestPropagation:
    """收集器既要被子任务读到，也要能被它改"""

    @pytest.mark.asyncio
    async def test_child_task_can_append_and_parent_sees_it(self):
        """测试child任务判断appendparentseesit信息"""
        collector = SourcesCollector()
        token = current_sources.set(collector)
        try:

            async def simulated_agent_task():
                # 与 `search_knowledge_base` 的做法一致：在 agent 自己的任务里取到收集器，然后直接改它
                """simulatedagent任务信息"""
                found = get_sources_collector()
                assert found is collector
                found.add([{"entry_id": 7, "title": "馆藏规则", "score": 0.88}])

            await asyncio.create_task(simulated_agent_task())

            # 写发生在子任务里，父上下文仍然看得到
            assert [item["title"] for item in collector.items] == ["馆藏规则"]
        finally:
            current_sources.reset(token)

    @pytest.mark.asyncio
    async def test_no_collector_outside_a_request(self):
        """请求之外取不到收集器，工具走的是“没有收集器”那条分支"""
        assert get_sources_collector() is None

    @pytest.mark.asyncio
    async def test_thread_worker_can_see_the_collector(self):
        """在 worker 线程里执行的 ChromaDB 调用能继承这个 contextvar，但工具的 `add()` 仍要回到事件循环上执行"""
        import threading

        collector = SourcesCollector()
        token = current_sources.set(collector)
        try:
            observed = {}

            def probe():
                """probe信息"""
                observed["collector"] = get_sources_collector()
                observed["is_worker"] = threading.current_thread() is not threading.main_thread()

            await asyncio.to_thread(probe)

            assert observed["collector"] is collector
            assert observed["is_worker"] is True

            # 在事件循环上做的修改能回到父上下文，工具就是这么写的
            collector.add([{"entry_id": 1, "title": "t"}])
            assert len(collector) == 1
        finally:
            current_sources.reset(token)


class TestToolPublishesSources:
    @pytest.mark.asyncio
    async def test_tool_adds_sources_to_active_collector(self, monkeypatch):
        """工具返回给模型的仍是纯文本，引用元数据同时进收集器"""
        from app.services import rag_service
        from app.tools import knowledge_search

        fake_result = {
            "context": "[参考 1] 内容",
            "sources": [
                {
                    "index": 1,
                    "title": "借阅规则",
                    "score": 0.9,
                    "entry_id": 3,
                    "source": "pdf",
                }
            ],
        }

        # retrieve_multi 已是 async（DB-09 拆池后内部自带 run_rag/run_rerank），桩同样要 async
        async def fake_retrieve_multi(*args, **kwargs):
            """fakeretrievemulti信息"""
            return fake_result

        monkeypatch.setattr(
            rag_service.RAGService,
            "retrieve_multi",
            staticmethod(fake_retrieve_multi),
        )

        collector = SourcesCollector()
        token = current_sources.set(collector)
        try:
            output = await knowledge_search.search_knowledge_base.ainvoke(
                {"query": "借阅规则", "scope": "regulations"}
            )
        finally:
            current_sources.reset(token)

        assert output == "[参考 1] 内容"
        assert [item["title"] for item in collector.items] == ["借阅规则"]

    @pytest.mark.asyncio
    async def test_tool_works_without_a_collector(self, monkeypatch):
        """没有收集器时（测试内直接调用工具，或其它调用方）不得崩"""
        from app.services import rag_service
        from app.tools import knowledge_search

        async def fake_retrieve_multi(*args, **kwargs):
            """fakeretrievemulti信息"""
            return {"context": "ctx", "sources": [{"title": "t"}]}

        monkeypatch.setattr(
            rag_service.RAGService,
            "retrieve_multi",
            staticmethod(fake_retrieve_multi),
        )
        assert current_sources.get() is None
        output = await knowledge_search.search_knowledge_base.ainvoke({"query": "q"})
        assert output == "ctx"

    @pytest.mark.asyncio
    async def test_invalid_scope_reports_error(self):
        """`scope` 取值非法时明确报错，而不是静默返回空结果"""
        from app.tools import knowledge_search

        output = await knowledge_search.search_knowledge_base.ainvoke({"query": "q", "scope": "bogus"})
        assert "参数错误" in output and "`scope` 可取" in output

    @pytest.mark.asyncio
    async def test_empty_result_does_not_add_sources(self, monkeypatch):
        """检索为空时不能往收集器里塞东西，否则引用列表与回答不符"""
        from app.services import rag_service
        from app.tools import knowledge_search

        async def fake_retrieve_multi(*args, **kwargs):
            """fakeretrievemulti信息"""
            return {"context": "", "sources": []}

        monkeypatch.setattr(
            rag_service.RAGService,
            "retrieve_multi",
            staticmethod(fake_retrieve_multi),
        )
        collector = SourcesCollector()
        token = current_sources.set(collector)
        try:
            output = await knowledge_search.search_knowledge_base.ainvoke({"query": "q"})
        finally:
            current_sources.reset(token)

        assert "未找到" in output or "未在" in output
        assert len(collector) == 0


class TestSpecialCollectionCitationNumbering:
    """特藏工具也要把全局编号写回给模型的文本"""

    @pytest.mark.asyncio
    async def test_tool_output_carries_global_index(self, monkeypatch, graph_corpus):
        """测试工具输出carriesglobal索引信息

        Args:
            monkeypatch: 参数值
            graph_corpus: 参数值
        """
        from app.services import special_collection_service as scs
        from app.tools import special_collection

        active_id = graph_corpus["item_ids"][0]
        monkeypatch.setattr(
            scs,
            "retrieve_special",
            lambda *args, **kwargs: [
                {
                    "item_id": str(active_id),
                    "title": "闽南地方文献",
                    "collection_type": "minnan",
                    "snippet": "摘要",
                    "score": 0.9,
                }
            ],
        )

        collector = SourcesCollector()
        collector.add([{"collection": "knowledge_entries", "entry_id": 1, "title": "已有资料"}])
        token = current_sources.set(collector)
        try:
            output = await special_collection.search_special_collections.ainvoke({"query": "闽南"})
        finally:
            current_sources.reset(token)

        assert "[参考 2]" in output, "编号必须接着本轮已有来源排，不能从 1 重新开始"
        assert [item["index"] for item in collector.items] == [1, 2]


class TestRagServiceSourceMapping:
    """ChromaDB 的 metadata 到引用载荷的映射"""

    @staticmethod
    def _patch(monkeypatch, per_collection, *, rerank=True):
        """用假 ChromaDB 按 collection 返回预定结果，重排桩保持收到的顺序"""
        from app.database import chroma
        from app.services import rag_service
        from app.services.embedding_service import EmbeddingService

        def make(name):
            """构造信息

            Args:
                name: 名称参数

            Returns:
                处理结果
            """
            docs, metas = per_collection.get(name, ([], []))

            class FakeCollection:
                def query(self, query_embeddings, n_results, include):
                    """查询信息"""
                    return {
                        "documents": [docs],
                        "metadatas": [metas],
                        "distances": [[0.0] * len(docs)],
                    }

            return FakeCollection()

        monkeypatch.setattr(chroma, "get_or_create_collection", make)
        monkeypatch.setattr(rag_service, "get_or_create_collection", make)

        class FakeEmbedder:
            def embed(self, _):
                """embed信息"""
                return [0.0] * 4

        monkeypatch.setattr(EmbeddingService, "get_instance", staticmethod(FakeEmbedder))
        monkeypatch.setattr(rag_service, "RAG_RERANK_ENABLED", rerank)
        monkeypatch.setattr(
            rag_service.RerankerService,
            "rerank_with_indices",
            staticmethod(
                lambda query, docs, top_k: [(doc, 1.0 - i * 0.1, i) for i, doc in enumerate(docs)][:top_k]
            ),
        )

    @pytest.mark.asyncio
    async def test_title_is_surfaced_from_metadata(self, monkeypatch):
        """向量 metadata 里的题名要出现在引用项上"""
        from app.services.rag_service import RAGService

        self._patch(
            monkeypatch,
            {
                "knowledge_entries": (
                    ["[借阅规则]\n超期每册每天 0.2 元……"],
                    [
                        {
                            "entry_id": "12",
                            "source": "pdf",
                            "category": "规则",
                            "title": "借阅规则",
                            "vectorization_version": "1",
                        }
                    ],
                )
            },
        )

        result = await RAGService.retrieve_multi("超期罚款", ["knowledge_entries"])
        source = result["sources"][0]

        assert source["title"] == "借阅规则"
        assert source["entry_id"] == 12  # 字符串 metadata 要强制转成 int
        assert source["source"] == "pdf"
        assert source["category"] == "规则"
        assert source["index"] == 1
        assert result["context"].startswith("[参考 1]")

    @pytest.mark.asyncio
    async def test_missing_title_falls_back_to_empty(self, monkeypatch):
        """早于题名入库的旧分块不能让前端崩"""
        from app.services.rag_service import RAGService

        self._patch(
            monkeypatch,
            {
                "knowledge_entries": (
                    ["legacy chunk"],
                    [{"entry_id": 3, "source": "manual", "category": "general"}],
                )
            },
        )

        result = await RAGService.retrieve_multi("q", ["knowledge_entries"])
        source = result["sources"][0]
        assert source["title"] == ""
        assert source["entry_id"] == 3

    @pytest.mark.asyncio
    async def test_collections_are_interleaved(self, monkeypatch):
        """候选按 collection 轮流取，上限才不会饿死第二个库"""
        from app.services.rag_service import RAGService

        self._patch(
            monkeypatch,
            {
                "regulations": (
                    ["r1", "r2", "r3"],
                    [{"title": "R1"}, {"title": "R2"}, {"title": "R3"}],
                ),
                "knowledge_entries": (
                    ["k1", "k2", "k3"],
                    [{"title": "K1"}, {"title": "K2"}, {"title": "K3"}],
                ),
            },
        )

        # 抬高上限，让完整的交错顺序可见
        monkeypatch.setattr("app.services.rag_service.RAG_RERANK_MAX_CANDIDATES", 99)
        result = await RAGService.retrieve_multi("q", ["regulations", "knowledge_entries"])
        titles = [s["title"] for s in result["sources"]]

        assert titles[:4] == ["R1", "K1", "R2", "K2"], titles

    @pytest.mark.asyncio
    async def test_candidate_cap_is_applied_after_interleaving(self, monkeypatch):
        """测试candidatecap判断appliedafterinterleaving信息

        Args:
            monkeypatch: 参数值
        """
        from app.services.rag_service import RAGService

        self._patch(
            monkeypatch,
            {
                "regulations": (
                    ["r1", "r2", "r3", "r4"],
                    [{"title": f"R{i}"} for i in range(1, 5)],
                ),
                "knowledge_entries": (
                    ["k1", "k2", "k3", "k4"],
                    [{"title": f"K{i}"} for i in range(1, 5)],
                ),
            },
        )
        monkeypatch.setattr("app.services.rag_service.RAG_RERANK_MAX_CANDIDATES", 4)
        monkeypatch.setattr("app.services.rag_service.RAG_RERANK_TOP_K", 4)

        result = await RAGService.retrieve_multi("q", ["regulations", "knowledge_entries"])
        titles = [s["title"] for s in result["sources"]]

        # 只有 4 个候选进入重排，且两个 collection 都还在
        assert titles == ["R1", "K1", "R2", "K2"], titles

    @pytest.mark.asyncio
    async def test_rerank_can_be_disabled(self, monkeypatch):
        """关掉重排时保持向量检索顺序，并且完全不碰模型"""
        from app.services.rag_service import RAGService

        self._patch(
            monkeypatch,
            {"knowledge_entries": (["d1", "d2"], [{"title": "D1"}, {"title": "D2"}])},
            rerank=False,
        )

        called = []
        monkeypatch.setattr(
            "app.services.rag_service.RerankerService.rerank_with_indices",
            staticmethod(lambda *a, **k: called.append(1) or []),
        )

        result = await RAGService.retrieve_multi("q", ["knowledge_entries"])

        assert called == [], "reranker must not be invoked when disabled"
        assert [s["title"] for s in result["sources"]] == ["D1", "D2"]
        # 关闭重排时给出递减的占位相关度，前端仍能看到百分比
        assert [s["score"] for s in result["sources"]] == [1.0, 0.9]

    @pytest.mark.asyncio
    async def test_empty_collection_returns_no_sources(self, monkeypatch):
        """向量库为空时返回空 context 与空引用，而不是报错"""
        from app.services.rag_service import RAGService

        self._patch(monkeypatch, {})
        result = await RAGService.retrieve_multi("q", ["knowledge_entries"])
        assert result == {"context": "", "sources": []}

    @pytest.mark.asyncio
    async def test_failing_collection_is_skipped(self, monkeypatch):
        """一个坏掉的 collection 不能把整次检索带崩"""
        from app.database import chroma
        from app.services import rag_service
        from app.services.embedding_service import EmbeddingService
        from app.services.rag_service import RAGService

        class Good:
            def query(self, query_embeddings, n_results, include):
                """查询信息"""
                return {
                    "documents": [["ok"]],
                    "metadatas": [[{"title": "OK"}]],
                    "distances": [[0.0]],
                }

        def make(name):
            """构造信息"""
            if name == "broken":
                raise RuntimeError("collection unavailable")
            return Good()

        monkeypatch.setattr(chroma, "get_or_create_collection", make)
        monkeypatch.setattr(rag_service, "get_or_create_collection", make)

        class FakeEmbedder:
            def embed(self, _):
                """embed信息"""
                return [0.0] * 4

        monkeypatch.setattr(EmbeddingService, "get_instance", staticmethod(FakeEmbedder))
        monkeypatch.setattr(
            rag_service.RerankerService,
            "rerank_with_indices",
            staticmethod(lambda q, docs, top_k: [(d, 1.0, i) for i, d in enumerate(docs)]),
        )

        result = await RAGService.retrieve_multi("q", ["broken", "knowledge_entries"])
        assert [s["title"] for s in result["sources"]] == ["OK"]


class TestSseContract:
    def test_sources_event_payload_shape(self):
        """前端读的是 `data.items`，这个形状要稳住"""
        from app.utils.sse import sse_event

        collector = SourcesCollector()
        collector.add([{"entry_id": 1, "title": "t", "score": 0.5}])
        raw = sse_event("sources", {"items": collector.items})
        assert raw.startswith("event: sources")
        assert '"items"' in raw
        assert '"title"' in raw


class TestRouterIntegration:
    """打真实的 `POST /chat/messages` SSE 端点，只有 agent 是桩"""

    @staticmethod
    def _stub_agent(monkeypatch, published_sources):
        # 桩签名必须是 `**kwargs`，路由新增参数时才不会失效
        """stubagent信息

        Args:
            monkeypatch: 参数值
            published_sources: 参数值
        """

        async def fake_run_stream(messages, **kwargs):
            # 与 `search_knowledge_base` 的做法一致：在 agent 执行期间取到收集器，把引用发布进去
            """fake运行流信息

            Args:
                messages: 参数值
                kwargs: 参数参数
            """
            collector = get_sources_collector()
            assert collector is not None, "router must install a collector"
            collector.add(published_sources)
            yield {
                "type": "tool_result",
                "data": {
                    "tool": "search_knowledge_base",
                    "content": "[参考 1] 借阅规则",
                },
            }
            yield {"type": "token", "data": {"text": "借阅规则是……"}}
            yield {"type": "done", "data": {}}

        from app.routers import chat as chat_router

        monkeypatch.setattr(chat_router.AgentService, "run_stream", staticmethod(fake_run_stream))

    @staticmethod
    def _frames(body: str) -> list[tuple[str, dict]]:
        """frames信息

        Args:
            body: 文本结果

        Returns:
            处理结果
        """
        import json

        frames: list[tuple[str, dict]] = []
        for block in body.split("\n\n"):
            event, payload = None, None
            for line in block.splitlines():
                if line.startswith("event: "):
                    event = line[len("event: ") :]
                elif line.startswith("data: "):
                    payload = json.loads(line[len("data: ") :])
            if event:
                frames.append((event, payload))
        return frames

    def test_sources_frame_is_emitted_before_done(self, client, monkeypatch):
        """测试来源frame判断emittedbeforedone信息

        Args:
            client: 客户端参数
            monkeypatch: 参数值
        """
        self._stub_agent(
            monkeypatch,
            [
                {
                    "index": 1,
                    "entry_id": 12,
                    "title": "借阅规则",
                    "score": 0.91,
                    "source": "pdf",
                    "category": "规则",
                }
            ],
        )

        response = client.post(
            "/api/v1/chat/messages",
            json={"session_id": "guest-test-session", "content": "借阅规则是什么"},
        )
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")

        frames = self._frames(response.text)
        events = [name for name, _ in frames]

        assert "sources" in events, f"sources frame missing; got {events}"
        assert events.index("sources") < events.index("done"), (
            "sources must arrive before done: the client attaches them to the "
            "assistant message it builds on done"
        )

        assert dict(frames)["sources"]["items"] == [
            {
                "index": 1,
                "entry_id": 12,
                "title": "借阅规则",
                "score": 0.91,
                "source": "pdf",
                "category": "规则",
            }
        ]

    def test_no_sources_frame_when_nothing_retrieved(self, client, monkeypatch):
        """测试来源framenothingretrieved信息

        Args:
            client: 客户端参数
            monkeypatch: 参数值
        """
        self._stub_agent(monkeypatch, [])

        response = client.post(
            "/api/v1/chat/messages",
            json={"session_id": "guest-test-session", "content": "你好"},
        )
        events = [name for name, _ in self._frames(response.text)]

        # 空列表会渲染成“参考 0 条来源”，所以没有检索时根本不该发这一帧
        assert "sources" not in events, f"unexpected empty sources frame; got {events}"
        assert "done" in events

    def test_collector_does_not_leak_between_requests(self, client, monkeypatch):
        """收集器不能跨请求存活，否则上一个用户的引用会挂到下一个人的回答上"""
        sid = "guest-leak-check-0001"
        self._stub_agent(monkeypatch, [{"index": 1, "entry_id": 1, "title": "A", "score": 0.5}])
        client.post("/api/v1/chat/messages", json={"session_id": sid, "content": "q1"})

        self._stub_agent(monkeypatch, [{"index": 1, "entry_id": 2, "title": "B", "score": 0.6}])
        response = client.post("/api/v1/chat/messages", json={"session_id": sid, "content": "q2"})
        payload = dict(self._frames(response.text))["sources"]

        assert [item["title"] for item in payload["items"]] == ["B"]

    def test_openapi_exposes_sources_on_message_response(self, client):
        """测试openapi暴露来源消息响应信息"""
        spec = client.get("/openapi.json").json()
        props = spec["components"]["schemas"]["MessageResponse"]["properties"]
        assert "sources" in props


class TestSessionIdHardening:
    """游客不能自己指定任意会话线程"""

    @pytest.mark.parametrize(
        "sid",
        [
            "short",  # 短于 8 字符下限
            "has spaces here",
            "../../etc/passwd",
            "a" * 65,  # 长过 64 字符上限
            "guest-/../x",
            "",
        ],
    )
    def test_malformed_session_id_rejected(self, client, sid):
        """测试malformed会话标识rejected信息"""
        response = client.post("/api/v1/chat/messages", json={"session_id": sid, "content": "hi"})
        assert response.status_code in (400, 422), f"{sid!r} -> {response.status_code}"

    def test_guest_cannot_use_a_non_guest_session_id(self, client):
        """形状像真 UUID 的 id（也就是别人的会话）必须被拒"""
        response = client.post(
            "/api/v1/chat/messages",
            json={
                "session_id": "113a1b5d-0000-4000-8000-000000000000",
                "content": "hi",
            },
        )
        assert response.status_code == 403
        assert "guest-" in response.json()["detail"]

    def test_thread_id_is_namespaced_by_principal(self):
        """测试线程标识判断namespacedprincipal信息"""
        from app.routers.chat import _checkpoint_thread_id

        class FakeUser:
            id = 7

        assert _checkpoint_thread_id("guest-abc12345", None) == "guest:guest-abc12345"
        assert _checkpoint_thread_id("abc12345-xyz", FakeUser()) == "user:7:abc12345-xyz"
        # 两个命名空间在同一个裸 id 上也不可能相撞
        assert _checkpoint_thread_id("x", None) != _checkpoint_thread_id("x", FakeUser())


class TestGlobalCitationNumbering:
    """一轮里多次检索的编号必须连续，工具要把局部编号改写成全局编号"""

    def test_collector_returns_global_indices_and_reuses_deduped_entries(self):
        """测试collector返回globalindicesreusesdeduped条目信息"""
        from app.utils.context import SourcesCollector

        collector = SourcesCollector()
        first = {
            "collection": "knowledge_entries",
            "entry_id": 1,
            "title": "借阅规则",
            "source": "pdf",
            "category": "规则",
        }
        second = {
            "collection": "regulations",
            "entry_id": 2,
            "title": "开放时间",
            "source": "manual",
            "category": "规章",
        }

        assert collector.add([first]) == [1]
        # 重复来源复用原编号，新来源接着往后排
        assert collector.add([first, second]) == [1, 2]
        assert [item["index"] for item in collector.items] == [1, 2]

    def test_tool_rewrites_local_indices_to_global(self, monkeypatch):
        """测试工具rewrites本地indicesglobal信息

        Args:
            monkeypatch: 参数值

        Returns:
            处理结果
        """
        from app.services.rag_service import RAGService
        from app.tools.knowledge_search import search_knowledge_base
        from app.utils import context as ctx

        calls = {"n": 0}

        async def fake_retrieve_multi(query, collections, top_k=None, rerank_top_k=None):
            """fakeretrievemulti信息

            Args:
                query: 查询参数
                collections: 参数值
                top_k: 参数值
                rerank_top_k: 参数值

            Returns:
                处理结果
            """
            calls["n"] += 1
            return {
                "context": f"[参考 1] (相关度: 0.90)\n第 {calls['n']} 次检索的内容",
                "sources": [
                    {
                        "index": 1,
                        "collection": "knowledge_entries",
                        "entry_id": calls["n"],
                        "title": f"条目 {calls['n']}",
                        "source": "pdf",
                        "category": "规则",
                        "score": 0.9,
                    }
                ],
            }

        monkeypatch.setattr(RAGService, "retrieve_multi", staticmethod(fake_retrieve_multi))

        collector = ctx.SourcesCollector()
        token = ctx.current_sources.set(collector)
        try:
            first = asyncio.run(search_knowledge_base.ainvoke({"query": "借阅规则"}))
            second = asyncio.run(search_knowledge_base.ainvoke({"query": "开放时间"}))
        finally:
            ctx.current_sources.reset(token)

        assert "[参考 1]" in first
        # 第二次检索的局部编号 1 必须变成全局编号 2
        assert "[参考 2]" in second
        assert "[参考 1]" not in second
        assert [item["index"] for item in collector.items] == [1, 2]

    def test_tool_renumbers_overlapping_local_indices_in_one_pass(self, monkeypatch):
        """局部编号撞上已有全局编号时，不能发生级联改写"""
        from app.services.rag_service import RAGService
        from app.tools.knowledge_search import search_knowledge_base
        from app.utils import context as ctx

        collector = ctx.SourcesCollector()
        collector.add(
            [
                {
                    "collection": "knowledge_entries",
                    "entry_id": 1,
                    "title": "已有 1",
                    "source": "pdf",
                    "category": "规则",
                },
                {
                    "collection": "knowledge_entries",
                    "entry_id": 2,
                    "title": "已有 2",
                    "source": "pdf",
                    "category": "规则",
                },
            ]
        )

        async def fake_retrieve_multi(query, collections, top_k=None, rerank_top_k=None):
            """fakeretrievemulti信息

            Args:
                query: 查询参数
                collections: 参数值
                top_k: 参数值
                rerank_top_k: 参数值

            Returns:
                处理结果
            """
            return {
                "context": "[参考 1] A\n[参考 2] B\n[参考 3] C",
                "sources": [
                    {
                        "index": local,
                        "collection": "knowledge_entries",
                        "entry_id": 10 + local,
                        "title": f"新条目 {local}",
                        "source": "pdf",
                        "category": "规则",
                        "score": 0.9,
                    }
                    for local in (1, 2, 3)
                ],
            }

        monkeypatch.setattr(RAGService, "retrieve_multi", staticmethod(fake_retrieve_multi))
        token = ctx.current_sources.set(collector)
        try:
            output = asyncio.run(search_knowledge_base.ainvoke({"query": "规则"}))
        finally:
            ctx.current_sources.reset(token)

        assert "[参考 3] A" in output
        assert "[参考 4] B" in output
        assert "[参考 5] C" in output
        assert "[参考 1]" not in output
        assert "[参考 2]" not in output


class TestRerankRunsOnDedicatedPool:
    """DB-09：重排与 Chroma 查询分池 —— Chroma 查询留在 rag 池，重排独占 rerank 池"""

    @staticmethod
    def _patch_with_recording(monkeypatch, *, record_rerank_thread=None, record_query_thread=None):
        """按集合返回固定结果，并按需记录 Chroma 查询与重排各自所在的工作线程"""
        import threading

        from app.database import chroma
        from app.services import rag_service
        from app.services.embedding_service import EmbeddingService

        class RecordingCollection:
            def query(self, query_embeddings, n_results, include):
                """查询信息"""
                if record_query_thread is not None:
                    record_query_thread(threading.current_thread().name)
                return {
                    "documents": [["doc 1", "doc 2"]],
                    "metadatas": [[{"title": "D1"}, {"title": "D2"}]],
                    "distances": [[0.0, 0.0]],
                }

        monkeypatch.setattr(chroma, "get_or_create_collection", lambda name: RecordingCollection())
        monkeypatch.setattr(rag_service, "get_or_create_collection", lambda name: RecordingCollection())

        class FakeEmbedder:
            def embed(self, _):
                """embed信息"""
                return [0.0] * 4

        monkeypatch.setattr(EmbeddingService, "get_instance", staticmethod(FakeEmbedder))
        monkeypatch.setattr(rag_service, "RAG_RERANK_ENABLED", True)

        def fake_rerank(query, docs, top_k):
            """fakererank信息"""
            if record_rerank_thread is not None:
                record_rerank_thread(threading.current_thread().name)
            return [(doc, 1.0 - i * 0.1, i) for i, doc in enumerate(docs)][:top_k]

        monkeypatch.setattr(
            rag_service.RerankerService,
            "rerank_with_indices",
            staticmethod(fake_rerank),
        )

    @pytest.mark.asyncio
    async def test_chroma_query_stays_on_rag_pool(self, monkeypatch):
        """Chroma 查询仍必须经 run_rag 下放，不能因为拆池回到事件循环"""
        from app.services.rag_service import RAGService

        threads = []
        self._patch_with_recording(monkeypatch, record_query_thread=threads.append)

        await RAGService.retrieve_multi("q", ["knowledge_entries"])

        assert threads, "chroma query did not run"
        assert all(name.startswith("rag") for name in threads), threads

    @pytest.mark.asyncio
    async def test_rerank_runs_on_rerank_pool(self, monkeypatch):
        """重排必须落在独立的 rerank 池上，不再占用 RAG 池线程做 CPU 计算"""
        from app.services.rag_service import RAGService

        threads = []
        self._patch_with_recording(monkeypatch, record_rerank_thread=threads.append)

        await RAGService.retrieve_multi("q", ["knowledge_entries"])

        assert threads, "rerank did not run"
        assert all(name.startswith("rerank") for name in threads), threads

    def test_rerank_pool_is_single_worker(self):
        """单线程即天然串行：并发多份重排只会互相抢核，不会更快"""
        from app.utils.executors import _RERANK_EXECUTOR

        assert _RERANK_EXECUTOR._max_workers == 1
        assert _RERANK_EXECUTOR._thread_name_prefix == "rerank"
