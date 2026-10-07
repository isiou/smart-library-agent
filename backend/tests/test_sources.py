"""RAG citation collection tests.

The important one is `TestPropagation`: the whole feature depends on a mutation
made inside the agent's task being visible to the HTTP handler that created the
collector. `current_user_id` relies on the same propagation in the other
direction, so a regression here would silently produce empty citation lists.
"""

import asyncio

import pytest

from app.utils.context import (
    SourcesCollector,
    current_sources,
    get_sources_collector,
)


class TestSourcesCollector:
    def test_renumbers_sequentially(self):
        collector = SourcesCollector()
        collector.add([{"index": 5, "title": "a"}, {"index": 9, "title": "b"}])
        assert [item["index"] for item in collector.items] == [1, 2]

    def test_deduplicates_across_calls(self):
        collector = SourcesCollector()
        source = {"entry_id": 1, "title": "t", "source": "pdf", "category": "c"}
        collector.add([source])
        collector.add([dict(source)])
        assert len(collector) == 1

    def test_accepts_same_entry_from_different_collections(self):
        collector = SourcesCollector()
        collector.add([{"entry_id": 1, "title": "t", "source": "pdf", "category": "a"}])
        collector.add([{"entry_id": 1, "title": "t", "source": "pdf", "category": "b"}])
        assert len(collector) == 2

    def test_items_returns_a_copy(self):
        collector = SourcesCollector()
        collector.add([{"entry_id": 1, "title": "t"}])
        collector.items[0]["title"] = "mutated"
        assert collector.items[0]["title"] == "t"

    def test_empty_collector(self):
        assert SourcesCollector().items == []

    def test_carries_title_through(self):
        collector = SourcesCollector()
        collector.add([{"entry_id": 1, "title": "借阅规则", "score": 0.9}])
        assert collector.items[0]["title"] == "借阅规则"


class TestPropagation:
    """The collector must be reachable AND mutable from a child task."""

    @pytest.mark.asyncio
    async def test_child_task_can_append_and_parent_sees_it(self):
        collector = SourcesCollector()
        token = current_sources.set(collector)
        try:

            async def simulated_agent_task():
                # Mirrors what search_knowledge_base does: look the collector up
                # from within the agent's own task, then mutate it.
                found = get_sources_collector()
                assert found is collector
                found.add([{"entry_id": 7, "title": "馆藏规则", "score": 0.88}])

            await asyncio.create_task(simulated_agent_task())

            # Visible in the parent context even though a child task did the write.
            assert [item["title"] for item in collector.items] == ["馆藏规则"]
        finally:
            current_sources.reset(token)

    @pytest.mark.asyncio
    async def test_no_collector_outside_a_request(self):
        assert get_sources_collector() is None

    @pytest.mark.asyncio
    async def test_thread_worker_can_see_the_collector(self):
        """ChromaDB work runs in a worker thread; it inherits the contextvar.

        The tool still performs its `add()` back on the event loop, because a
        mutation made inside a worker thread would land in the thread's own copy
        of the context and never reach the handler.
        """
        import threading

        collector = SourcesCollector()
        token = current_sources.set(collector)
        try:
            observed = {}

            def probe():
                observed["collector"] = get_sources_collector()
                observed["is_worker"] = threading.current_thread() is not threading.main_thread()

            await asyncio.to_thread(probe)

            assert observed["collector"] is collector
            assert observed["is_worker"] is True

            # Mutation on the event loop reaches the parent, as the tool does it.
            collector.add([{"entry_id": 1, "title": "t"}])
            assert len(collector) == 1
        finally:
            current_sources.reset(token)


class TestToolPublishesSources:
    @pytest.mark.asyncio
    async def test_tool_adds_sources_to_active_collector(self, monkeypatch):
        from app.services import rag_service
        from app.tools import knowledge_search

        fake_result = {
            "context": "[参考 1] 内容",
            "sources": [{"index": 1, "title": "借阅规则", "score": 0.9, "entry_id": 3, "source": "pdf"}],
        }
        monkeypatch.setattr(
            rag_service.RAGService, "retrieve_multi", staticmethod(lambda *a, **k: fake_result)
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
        """Direct tool invocation (e.g. in tests or another caller) must not crash."""
        from app.services import rag_service
        from app.tools import knowledge_search

        monkeypatch.setattr(
            rag_service.RAGService,
            "retrieve_multi",
            staticmethod(lambda *a, **k: {"context": "ctx", "sources": [{"title": "t"}]}),
        )
        assert current_sources.get() is None
        output = await knowledge_search.search_knowledge_base.ainvoke({"query": "q"})
        assert output == "ctx"

    @pytest.mark.asyncio
    async def test_invalid_scope_reports_error(self):
        from app.tools import knowledge_search

        output = await knowledge_search.search_knowledge_base.ainvoke({"query": "q", "scope": "bogus"})
        assert "scope 参数无效" in output

    @pytest.mark.asyncio
    async def test_empty_result_does_not_add_sources(self, monkeypatch):
        from app.services import rag_service
        from app.tools import knowledge_search

        monkeypatch.setattr(
            rag_service.RAGService,
            "retrieve_multi",
            staticmethod(lambda *a, **k: {"context": "", "sources": []}),
        )
        collector = SourcesCollector()
        token = current_sources.set(collector)
        try:
            output = await knowledge_search.search_knowledge_base.ainvoke({"query": "q"})
        finally:
            current_sources.reset(token)

        assert "未找到" in output or "未在" in output
        assert len(collector) == 0


class TestRagServiceSourceMapping:
    """The mapping from ChromaDB metadata to the citation payload.

    This is the link that turns stored vector metadata into what the UI renders,
    so it is worth pinning down. `title` was already written into vector metadata
    by `embed_one_entry`, so exposing it needs no re-indexing.
    """

    @staticmethod
    def _patch(monkeypatch, per_collection, *, rerank=True):
        """Fake ChromaDB with per-collection results.

        The reranker stub keeps the order it receives, so the assertions can see
        how candidates were assembled (interleaving, capping) before reranking.
        """
        from app.database import chroma
        from app.services import rag_service
        from app.services.embedding_service import EmbeddingService

        def make(name):
            docs, metas = per_collection.get(name, ([], []))

            class FakeCollection:
                def query(self, query_embeddings, n_results, include):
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

    def test_title_is_surfaced_from_metadata(self, monkeypatch):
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

        result = RAGService.retrieve_multi("超期罚款", ["knowledge_entries"])
        source = result["sources"][0]

        assert source["title"] == "借阅规则"
        assert source["entry_id"] == 12  # string metadata coerced to int
        assert source["source"] == "pdf"
        assert source["category"] == "规则"
        assert source["index"] == 1
        assert result["context"].startswith("[参考 1]")

    def test_missing_title_falls_back_to_empty(self, monkeypatch):
        """Legacy chunks written without a title must not crash the UI."""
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

        source = RAGService.retrieve_multi("q", ["knowledge_entries"])["sources"][0]
        assert source["title"] == ""
        assert source["entry_id"] == 3

    def test_collections_are_interleaved(self, monkeypatch):
        """Round-robin, so a cap never starves the second collection.

        Plain concatenation would put every regulation first and, once capped,
        drop all knowledge entries entirely.
        """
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

        # Raise the cap so interleaving order is visible in full.
        monkeypatch.setattr("app.services.rag_service.RAG_RERANK_MAX_CANDIDATES", 99)
        result = RAGService.retrieve_multi("q", ["regulations", "knowledge_entries"])
        titles = [s["title"] for s in result["sources"]]

        assert titles[:4] == ["R1", "K1", "R2", "K2"], titles

    def test_candidate_cap_is_applied_after_interleaving(self, monkeypatch):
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

        result = RAGService.retrieve_multi("q", ["regulations", "knowledge_entries"])
        titles = [s["title"] for s in result["sources"]]

        # Only 4 candidates reached the reranker, and both collections appear.
        assert titles == ["R1", "K1", "R2", "K2"], titles

    def test_rerank_can_be_disabled(self, monkeypatch):
        """With reranking off, results keep vector-search order and skip the model."""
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

        result = RAGService.retrieve_multi("q", ["knowledge_entries"])

        assert called == [], "reranker must not be invoked when disabled"
        assert [s["title"] for s in result["sources"]] == ["D1", "D2"]
        # Synthetic descending relevance so the UI still has a percentage.
        assert [s["score"] for s in result["sources"]] == [1.0, 0.9]

    def test_empty_collection_returns_no_sources(self, monkeypatch):
        from app.services.rag_service import RAGService

        self._patch(monkeypatch, {})
        result = RAGService.retrieve_multi("q", ["knowledge_entries"])
        assert result == {"context": "", "sources": []}

    def test_failing_collection_is_skipped(self, monkeypatch):
        """One broken collection must not take down the whole retrieval."""
        from app.database import chroma
        from app.services import rag_service
        from app.services.embedding_service import EmbeddingService
        from app.services.rag_service import RAGService

        class Good:
            def query(self, query_embeddings, n_results, include):
                return {
                    "documents": [["ok"]],
                    "metadatas": [[{"title": "OK"}]],
                    "distances": [[0.0]],
                }

        def make(name):
            if name == "broken":
                raise RuntimeError("collection unavailable")
            return Good()

        monkeypatch.setattr(chroma, "get_or_create_collection", make)
        monkeypatch.setattr(rag_service, "get_or_create_collection", make)

        class FakeEmbedder:
            def embed(self, _):
                return [0.0] * 4

        monkeypatch.setattr(EmbeddingService, "get_instance", staticmethod(FakeEmbedder))
        monkeypatch.setattr(
            rag_service.RerankerService,
            "rerank_with_indices",
            staticmethod(lambda q, docs, top_k: [(d, 1.0, i) for i, d in enumerate(docs)]),
        )

        result = RAGService.retrieve_multi("q", ["broken", "knowledge_entries"])
        assert [s["title"] for s in result["sources"]] == ["OK"]


class TestSseContract:
    def test_sources_event_payload_shape(self):
        """The frontend reads `data.items`; keep that shape stable."""
        from app.utils.sse import sse_event

        collector = SourcesCollector()
        collector.add([{"entry_id": 1, "title": "t", "score": 0.5}])
        raw = sse_event("sources", {"items": collector.items})
        assert raw.startswith("event: sources")
        assert '"items"' in raw
        assert '"title"' in raw


class TestRouterIntegration:
    """Drive the real POST /chat/messages SSE endpoint.

    The agent is stubbed (no LLM in tests), but everything else is real: the
    router's collector wiring, the SSE framing, and the ordering the frontend
    depends on.
    """

    @staticmethod
    def _stub_agent(monkeypatch, published_sources):
        # `**kwargs` on purpose: the router gained `use_reader_profile` (and will gain
        # more), and a stub with a fixed signature turns each such addition into a
        # `TypeError` that the router's `except Exception` swallows into an error frame.
        # That is not hypothetical — it made all three tests below assert against the
        # *failure* branch while still passing, so nothing guarded "`sources` is emitted
        # before `done`", the one contract the frontend's citation panel depends on.
        async def fake_run_stream(messages, **kwargs):
            # Exactly what search_knowledge_base does: look the collector up
            # inside the agent's execution and publish citations to it.
            collector = get_sources_collector()
            assert collector is not None, "router must install a collector"
            collector.add(published_sources)
            yield {
                "type": "tool_result",
                "data": {"tool": "search_knowledge_base", "content": "[参考 1] 借阅规则"},
            }
            yield {"type": "token", "data": {"text": "借阅规则是……"}}
            yield {"type": "done", "data": {}}

        from app.routers import chat as chat_router

        monkeypatch.setattr(chat_router.AgentService, "run_stream", staticmethod(fake_run_stream))

    @staticmethod
    def _frames(body: str) -> list[tuple[str, dict]]:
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
        self._stub_agent(monkeypatch, [])

        response = client.post(
            "/api/v1/chat/messages",
            json={"session_id": "guest-test-session", "content": "你好"},
        )
        events = [name for name, _ in self._frames(response.text)]

        # An empty list would render as "参考 0 条来源".
        assert "sources" not in events, f"unexpected empty sources frame; got {events}"
        assert "done" in events

    def test_collector_does_not_leak_between_requests(self, client, monkeypatch):
        sid = "guest-leak-check-0001"
        self._stub_agent(monkeypatch, [{"index": 1, "entry_id": 1, "title": "A", "score": 0.5}])
        client.post("/api/v1/chat/messages", json={"session_id": sid, "content": "q1"})

        self._stub_agent(monkeypatch, [{"index": 1, "entry_id": 2, "title": "B", "score": 0.6}])
        response = client.post("/api/v1/chat/messages", json={"session_id": sid, "content": "q2"})
        payload = dict(self._frames(response.text))["sources"]

        assert [item["title"] for item in payload["items"]] == ["B"]

    def test_openapi_exposes_sources_on_message_response(self, client):
        spec = client.get("/openapi.json").json()
        props = spec["components"]["schemas"]["MessageResponse"]["properties"]
        assert "sources" in props


class TestSessionIdHardening:
    """Guests must not be able to name an arbitrary conversation thread.

    The session id becomes the LangGraph checkpoint thread id, so an unvalidated
    value let an unauthenticated caller address another user's conversation state.
    """

    @pytest.mark.parametrize(
        "sid",
        [
            "short",  # below the 8-char floor
            "has spaces here",
            "../../etc/passwd",
            "a" * 65,  # above the 64-char cap
            "guest-/../x",
            "",
        ],
    )
    def test_malformed_session_id_rejected(self, client, sid):
        response = client.post("/api/v1/chat/messages", json={"session_id": sid, "content": "hi"})
        assert response.status_code in (400, 422), f"{sid!r} -> {response.status_code}"

    def test_guest_cannot_use_a_non_guest_session_id(self, client):
        """A real UUID-shaped id (i.e. another user's session) must be refused."""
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
        from app.routers.chat import _checkpoint_thread_id

        class FakeUser:
            id = 7

        assert _checkpoint_thread_id("guest-abc12345", None) == "guest:guest-abc12345"
        assert _checkpoint_thread_id("abc12345-xyz", FakeUser()) == "user:7:abc12345-xyz"
        # The two namespaces can never collide on the same raw id.
        assert _checkpoint_thread_id("x", None) != _checkpoint_thread_id("x", FakeUser())
