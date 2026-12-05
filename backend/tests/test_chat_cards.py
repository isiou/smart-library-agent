"""对话结构化书目卡片的守卫"""

# 回归绊线：卡片字段少一层（工具不发布、路由不发帧、列不存在、响应不暴露）时对话照常回答，只是卡片与反馈整块静默消失

from __future__ import annotations

import json

import pytest
from sqlalchemy import delete

from app.database.models import Book
from app.database.session import async_session
from app.services.catalog_service import CatalogError, CatalogUnavailableError
from app.utils.context import CardCollector, current_cards, get_cards_collector


TEST_MARC = "TESTCARD00000000000000000000FF"
TEST_CALL = "ZZ998.88/TCARD"
TEST_TITLE = "卡片测试用书"


@pytest.fixture
async def sample_book():
    """插入一本编号已知的书，用完删掉"""
    async with async_session() as session:
        await session.execute(delete(Book).where(Book.marc_no == TEST_MARC))
        await session.commit()
        book = Book(
            marc_no=TEST_MARC,
            call_no=TEST_CALL,
            title=TEST_TITLE,
            author="卡片作者",
            publisher="卡片出版社",
            category="technology",
            status="available",
        )
        session.add(book)
        await session.commit()
        await session.refresh(book)
        book_id = book.id
    yield book_id
    async with async_session() as session:
        await session.execute(delete(Book).where(Book.id == book_id))
        await session.commit()


class TestCardCollector:
    def test_merges_same_group_and_deduplicates(self):
        """同一模式的多次工具调用合并成一组，重复书目只保留一次"""
        collector = CardCollector()
        first = {"book_id": 1, "title": "甲", "source": "db"}
        second = {"book_id": 2, "title": "乙", "source": "db"}

        collector.add("books", "recommend", [first, second])
        collector.add("books", "recommend", [second, {**second, "title": "乙（重复）"}])

        cards = collector.items
        assert len(cards) == 1
        assert cards[0]["kind"] == "books"
        assert cards[0]["mode"] == "recommend"
        assert [item["book_id"] for item in cards[0]["items"]] == [1, 2]

    def test_recommend_and_location_stay_separate(self):
        """推荐与馆藏位置是两张卡片，不能互相覆盖"""
        collector = CardCollector()
        collector.add("books", "recommend", [{"book_id": 1, "title": "甲", "source": "db"}])
        collector.add(
            "books",
            "location",
            [{"book_id": 1, "title": "甲", "source": "db", "location": "3F B区"}],
        )

        assert [card["mode"] for card in collector.items] == ["recommend", "location"]

    def test_items_returns_copy_including_holdings(self):
        """调用方改返回值不能污染收集器，嵌套的复本列表同样要复制"""
        collector = CardCollector()
        collector.add(
            "books",
            "location",
            [
                {
                    "marc_no": "M1",
                    "title": "甲",
                    "source": "opac",
                    "holdings": [{"location": "嘉庚书库", "status": "可借"}],
                }
            ],
        )

        copied = collector.items
        copied[0]["items"][0]["title"] = "被改坏"
        copied[0]["items"][0]["holdings"][0]["status"] = "已借出"

        fresh = collector.items[0]["items"][0]
        assert fresh["title"] == "甲"
        assert fresh["holdings"][0]["status"] == "可借"

    def test_empty_items_are_ignored(self):
        """测试空值条目判断ignored信息"""
        collector = CardCollector()
        collector.add("books", "recommend", [])
        assert collector.items == []
        assert len(collector) == 0

    def test_item_cap_is_enforced(self):
        """测试条目cap判断enforced信息"""
        collector = CardCollector()
        collector.add(
            "books",
            "recommend",
            [{"book_id": index, "title": str(index), "source": "db"} for index in range(20)],
        )
        assert len(collector.items[0]["items"]) == 12

    def test_no_collector_outside_a_request(self):
        """测试collectoroutside请求信息"""
        assert get_cards_collector() is None


class TestCitedBookOrdering:
    def test_reorders_recommend_cards_by_answer_citations(self):
        """正文提到的书置于候选卡片前部；其余候选保持原顺序"""
        from app.routers.chat import _prioritize_cited_books

        cards = [
            {
                "kind": "books",
                "mode": "recommend",
                "items": [{"title": "甲"}, {"title": "乙"}, {"title": "丙"}],
            }
        ]

        result = _prioritize_cited_books(cards, "推荐《丙》和《甲》，其余作为备选。")

        assert [item["title"] for item in result[0]["items"]] == ["丙", "甲", "乙"]
        assert result[0]["featured_count"] == 2

    def test_matches_answer_titles_with_different_punctuation_and_edition(self):
        """正文与卡片的冒号、版次写法不同时仍要按正文顺序前置"""
        from app.routers.chat import _prioritize_cited_books

        cards = [
            {
                "kind": "books",
                "mode": "recommend",
                "items": [
                    {"title": "Photoshop 2024中文版标准实例教程"},
                    {"title": "分布式计算、云计算与大数据.2版"},
                    {"title": "AI助力教学:备课、课件、教学、评学、科研全流程"},
                ],
            }
        ]
        answer = (
            "推荐《AI助力教学：备课、课件、教学、评学、科研全流程》和"
            "《分布式计算、云计算与大数据》（第 2 版）。"
        )

        result = _prioritize_cited_books(cards, answer)

        assert [item["title"] for item in result[0]["items"]] == [
            "AI助力教学:备课、课件、教学、评学、科研全流程",
            "分布式计算、云计算与大数据.2版",
            "Photoshop 2024中文版标准实例教程",
        ]
        assert result[0]["featured_count"] == 2

    def test_does_not_reorder_other_card_modes(self):
        """测试doesreorderother卡片modes信息"""
        from app.routers.chat import _prioritize_cited_books

        cards = [
            {
                "kind": "books",
                "mode": "search",
                "items": [{"title": "甲"}, {"title": "乙"}],
            },
            {
                "kind": "books",
                "mode": "location",
                "items": [{"title": "乙"}, {"title": "甲"}],
            },
        ]

        result = _prioritize_cited_books(cards, "《乙》")

        assert [item["title"] for item in result[0]["items"]] == ["甲", "乙"]
        assert [item["title"] for item in result[1]["items"]] == ["乙", "甲"]


class TestToolsPublishCards:
    async def test_recommend_publishes_card_and_notes_it(self, sample_book):
        """测试recommendpublishes卡片notesit信息

        Args:
            sample_book: 参数值
        """
        from app.tools.book_recommend import recommend_books

        collector = CardCollector()
        token = current_cards.set(collector)
        try:
            output = await recommend_books.ainvoke({"preferences": TEST_TITLE})
        finally:
            current_cards.reset(token)

        assert TEST_TITLE in output
        assert "界面以卡片呈现" in output
        card = collector.items[0]
        assert card["kind"] == "books"
        assert card["mode"] == "recommend"
        item = card["items"][0]
        assert item["book_id"] == sample_book
        assert item["title"] == TEST_TITLE
        assert item["source"] == "db"
        assert item["call_no"] == TEST_CALL
        assert item["status"] == "可借"

    async def test_recommend_without_collector_keeps_output_clean(self, sample_book):
        """脚本或测试直接调用工具时没有收集器，不能附加界面提示"""
        from app.tools.book_recommend import recommend_books

        assert get_cards_collector() is None
        output = await recommend_books.ainvoke({"preferences": TEST_TITLE})

        assert TEST_TITLE in output
        assert "界面以卡片呈现" not in output

    async def test_search_publishes_card_and_notes_it(self, sample_book):
        """推荐工具失败后模型会退回 search_books，这条路径同样必须有卡片"""
        from app.tools.book_search import search_books

        collector = CardCollector()
        token = current_cards.set(collector)
        try:
            output = await search_books.ainvoke({"query": TEST_TITLE})
        finally:
            current_cards.reset(token)

        assert TEST_TITLE in output
        assert "界面以卡片呈现" in output
        card = collector.items[0]
        assert card["mode"] == "search"
        item = card["items"][0]
        assert item["book_id"] == sample_book
        assert item["title"] == TEST_TITLE
        assert item["location"] == f"按索书号 {TEST_CALL} 排架"

    @pytest.mark.parametrize("error_type", [CatalogUnavailableError, CatalogError])
    async def test_online_search_retries_catalog_errors(self, monkeypatch, error_type):
        """瞬时超时与 OPAC 应用层错误都重试一次；参数错误不在此列"""
        from app.schemas.catalog import CatalogBook, CatalogSearchResult
        from app.services.catalog_service import CatalogService
        from app.tools import book_search

        calls: list[int] = []

        async def fake_search(*args, **kwargs):
            """fake检索信息"""
            calls.append(1)
            if len(calls) == 1:
                raise error_type("在线目录检索失败，请稍后重试")
            return CatalogSearchResult(
                items=[CatalogBook(id="M1", marc_no="M1", title="重试成功的检索书")],
                total=1,
            )

        monkeypatch.setattr(book_search, "is_online_mode", lambda: True)
        monkeypatch.setattr(book_search, "_ONLINE_RETRY_DELAY_SECONDS", 0)
        monkeypatch.setattr(CatalogService, "search_books", staticmethod(fake_search))

        output = await book_search.search_books.ainvoke({"query": "计算机"})

        assert "重试成功的检索书" in output
        assert len(calls) == 2

    async def test_online_recommend_sorts_by_accession_and_drops_periodicals(self, monkeypatch):
        """宽泛中文词按相关度会返回旧书与期刊；荐书必须按入藏日期并排除期刊"""
        from app.schemas.catalog import CatalogBook, CatalogSearchResult
        from app.services.catalog_service import CatalogService
        from app.tools import book_recommend

        calls: list[tuple[str, dict]] = []

        async def fake_search(keyword, **kwargs):
            """fake检索信息

            Args:
                keyword: 关键词参数
                kwargs: 参数参数

            Returns:
                处理结果
            """
            calls.append((keyword, kwargs))
            return CatalogSearchResult(
                items=[
                    CatalogBook(
                        id="M1",
                        marc_no="M1",
                        title="计算机导论",
                        author="作者",
                        publisher="出版社",
                        pub_year="2025",
                        call_no="TP3/1",
                        doc_type="中文图书",
                    ),
                    CatalogBook(
                        id="M2",
                        marc_no="M2",
                        title="计算机学报",
                        pub_year="2025",
                        doc_type="中文期刊",
                    ),
                ],
                total=2,
            )

        monkeypatch.setattr(book_recommend, "is_online_mode", lambda: True)
        monkeypatch.setattr(CatalogService, "search_books", staticmethod(fake_search))

        collector = CardCollector()
        token = current_cards.set(collector)
        try:
            output = await book_recommend.recommend_books.ainvoke({"preferences": "计算机"})
        finally:
            current_cards.reset(token)

        assert calls[0][0] == "计算机"
        assert calls[0][1]["sort_field"] == "cata_date"
        assert "在线目录候选（按入藏日期排序）" in output
        assert "计算机导论" in output
        assert "计算机学报" not in output
        assert [item["title"] for item in collector.items[0]["items"]] == ["计算机导论"]

    async def test_online_recommend_retries_a_timeout(self, monkeypatch):
        """外部目录的瞬时超时应重试一次，而不是立刻把失败交给模型"""
        from app.schemas.catalog import CatalogBook, CatalogSearchResult
        from app.services.catalog_service import CatalogService, CatalogUnavailableError
        from app.tools import book_recommend

        calls: list[str] = []

        async def fake_search(keyword, **kwargs):
            """fake检索信息"""
            calls.append(keyword)
            if len(calls) == 1:
                raise CatalogUnavailableError("在线目录请求超时，请稍后重试")
            return CatalogSearchResult(
                items=[CatalogBook(id="M1", marc_no="M1", title="重试成功的书", doc_type="中文图书")],
                total=1,
            )

        monkeypatch.setattr(book_recommend, "is_online_mode", lambda: True)
        monkeypatch.setattr(book_recommend, "_ONLINE_RETRY_DELAY_SECONDS", 0)
        monkeypatch.setattr(CatalogService, "search_books", staticmethod(fake_search))

        output = await book_recommend.recommend_books.ainvoke({"preferences": "计算机"})

        assert "重试成功的书" in output
        assert len(calls) == 2

    async def test_location_publishes_shelf_and_status(self, sample_book):
        """测试架位publishes书架状态

        Args:
            sample_book: 参数值
        """
        from app.tools.book_location import get_book_location

        collector = CardCollector()
        token = current_cards.set(collector)
        try:
            output = await get_book_location.ainvoke({"call_no": TEST_CALL})
        finally:
            current_cards.reset(token)

        assert "界面以卡片呈现" in output
        card = collector.items[0]
        assert card["mode"] == "location"
        item = card["items"][0]
        assert item["title"] == TEST_TITLE
        assert item["call_no"] == TEST_CALL
        assert item["status"] == "可借"
        assert item["location"] == f"按索书号 {TEST_CALL} 排架"

    async def test_online_location_publishes_holdings(self, monkeypatch):
        """测试在线架位publishesholdings信息

        Args:
            monkeypatch: 参数值

        Returns:
            处理结果
        """
        from app.schemas.catalog import CatalogBook, CatalogHolding
        from app.services.catalog_service import CatalogService
        from app.tools import book_location

        async def fake_detail(marc_no):
            """fake详情信息

            Args:
                marc_no: 参数值

            Returns:
                处理结果
            """
            return CatalogBook(
                id=marc_no,
                marc_no=marc_no,
                title="在线卡片测试书",
                author="在线作者",
                publisher="在线出版社",
                pub_year="2025",
                call_no="TP18/1",
                category="TP18",
                holdings=[
                    CatalogHolding(
                        location="嘉庚中文书库",
                        shelf="三楼12架",
                        status="可借",
                        call_no="TP18/1",
                        barcode="JG001",
                    ),
                    CatalogHolding(
                        location="嘉庚中文书库",
                        shelf="三楼12架",
                        status="已借出",
                        call_no="TP18/1",
                        barcode="JG002",
                    ),
                ],
            )

        monkeypatch.setattr(book_location, "is_online_mode", lambda: True)
        monkeypatch.setattr(CatalogService, "get_detail", staticmethod(fake_detail))

        collector = CardCollector()
        token = current_cards.set(collector)
        try:
            output = await book_location.get_book_location.ainvoke({"marc_no": "0004661997"})
        finally:
            current_cards.reset(token)

        assert "界面以卡片呈现" in output
        item = collector.items[0]["items"][0]
        assert item["source"] == "opac"
        assert item["location"] == "嘉庚中文书库 三楼12架"
        assert item["holdings_total"] == 2
        assert [holding["status"] for holding in item["holdings"]] == ["可借", "已借出"]

    async def test_online_miss_publishes_nothing(self, monkeypatch):
        """查询失败时不发布卡片，前端只应看到文字说明"""
        from app.services.catalog_service import CatalogService
        from app.tools import book_location

        async def fake_search(*args, **kwargs):
            """fake检索信息"""
            from app.schemas.catalog import CatalogSearchResult

            return CatalogSearchResult(items=[], total=0)

        monkeypatch.setattr(book_location, "is_online_mode", lambda: True)
        monkeypatch.setattr(CatalogService, "get_detail", staticmethod(lambda *a, **k: _none()))
        monkeypatch.setattr(CatalogService, "search_books", staticmethod(fake_search))

        collector = CardCollector()
        token = current_cards.set(collector)
        try:
            output = await book_location.get_book_location.ainvoke({"marc_no": "NOSUCH"})
        finally:
            current_cards.reset(token)

        assert "未找到" in output
        assert collector.items == []


async def _none():
    """空信息"""
    return None


def _frames(body: str) -> list[tuple[str, dict]]:
    """frames信息

    Args:
        body: 文本结果

    Returns:
        处理结果
    """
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


CARD_ITEM = {
    "book_id": 1,
    "marc_no": TEST_MARC,
    "title": TEST_TITLE,
    "author": "卡片作者",
    "category": "technology",
    "call_no": TEST_CALL,
    "year": None,
    "publisher": "卡片出版社",
    "status": "可借",
    "location": None,
    "source": "db",
    "holdings": [],
    "holdings_total": 0,
}


class TestCardsSseAndPersistence:
    def test_svg_tool_preview_survives_session_reload(self, client, student, monkeypatch):
        """经真实工具发布 SVG，验证流式帧与刷新后的会话返回一致"""
        from app.routers import chat as chat_router
        from app.services import chat_title_service
        from app.tools.svg_preview import render_svg

        async def fake_run_stream(messages, **kwargs):
            """fake运行流信息

            Args:
                messages: 参数值
                kwargs: 参数参数
            """
            output = await render_svg.ainvoke(
                {
                    "title": "借阅示意",
                    "svg": '<svg viewBox="0 0 100 50"><text x="5" y="20">借书</text></svg>',
                }
            )
            assert "已生成" in output
            yield {
                "type": "tool_result",
                "data": {"tool": "render_svg", "content": output},
            }
            yield {"type": "done", "data": {}}

        async def fake_title(content: str) -> str:
            """fake标题信息"""
            return "SVG 预览"

        monkeypatch.setattr(chat_router.AgentService, "run_stream", staticmethod(fake_run_stream))
        monkeypatch.setattr(chat_title_service, "generate_session_title", fake_title)
        created = client.post("/api/v1/chat/sessions", json={}, headers=student)
        assert created.status_code == 201
        session_id = created.json()["id"]
        try:
            response = client.post(
                "/api/v1/chat/messages",
                json={"session_id": session_id, "content": "用 SVG 画借阅示意"},
                headers=student,
            )
            assert response.status_code == 200
            frames = _frames(response.text)
            events = [name for name, _ in frames]
            assert events.index("cards") < events.index("done")
            cards = dict(frames)["cards"]["items"]
            assert cards[0]["kind"] == "svg"
            item = cards[0]["items"][0]
            assert item["title"] == "借阅示意"
            assert "借书" in item["svg"]
            history = client.get(f"/api/v1/chat/sessions/{session_id}/messages", headers=student)
            assert history.status_code == 200
            assistant = next(message for message in history.json() if message["role"] == "assistant")
            assert assistant["cards"] == cards
        finally:
            client.delete(f"/api/v1/chat/sessions/{session_id}", headers=student)

    @pytest.mark.parametrize(
        "svg",
        [
            '<svg viewBox="0 0 10 10"><script>void(0)</script></svg>',
            '<svg viewBox="0 0 10 10" onload="void(0)"><rect width="5" height="5"/></svg>',
            '<svg viewBox="0 0 10 10"><foreignObject><div>HTML</div></foreignObject></svg>',
            '<svg viewBox="0 0 10 10"><rect fill="url(https://example.test/p.svg#p)"/></svg>',
            '<!DOCTYPE svg [<!ENTITY name "书">]><svg viewBox="0 0 10 10"><text>&name;</text></svg>',
            '<svg viewBox="0 0 1e309 10"/>',
            '<svg viewBox="0 0 10 10">' + "<rect/>" * 256 + "</svg>",
            '<svg viewBox="0 0 10 10"><desc>' + "图" * 24000 + "</desc></svg>",
        ],
    )
    async def test_svg_tool_rejects_unsafe_or_oversized_input(self, svg):
        """拒绝主动内容、外部资源、XML 实体和超限输入，收集器保持为空"""
        from app.tools.svg_preview import render_svg

        collector = CardCollector()
        token = current_cards.set(collector)
        try:
            result = await render_svg.ainvoke({"title": "测试", "svg": svg})
        finally:
            current_cards.reset(token)

        assert "未生成" in result
        assert collector.items == []

    @staticmethod
    def _stub_agent(monkeypatch, *, fail_after_cards: bool = False):
        """stubagent信息

        Args:
            monkeypatch: 参数值
            fail_after_cards: 布尔结果

        Returns:
            处理结果
        """
        from app.tools.common import publish_books_card

        async def fake_run_stream(messages, **kwargs):
            """fake运行流信息

            Args:
                messages: 参数值
                kwargs: 参数参数
            """
            published = publish_books_card("recommend", [CARD_ITEM])
            assert published is True, "router must install a cards collector"
            yield {
                "type": "tool_result",
                "data": {
                    "tool": "recommend_books",
                    "content": f"- 《{TEST_TITLE}》 作者: 卡片作者",
                },
            }
            yield {"type": "token", "data": {"text": "为你推荐一本书。"}}
            if fail_after_cards:
                yield {"type": "error", "data": {"detail": "模型调用失败"}}
            else:
                yield {"type": "done", "data": {}}

        async def fake_title(content: str) -> str:
            """fake标题信息"""
            return "卡片测试会话"

        from app.routers import chat as chat_router
        from app.services import chat_title_service

        monkeypatch.setattr(chat_router.AgentService, "run_stream", staticmethod(fake_run_stream))
        monkeypatch.setattr(chat_title_service, "generate_session_title", fake_title)

    def test_cards_frame_arrives_before_done(self, client, monkeypatch):
        """测试cardsframearrivesbeforedone信息

        Args:
            client: 客户端参数
            monkeypatch: 参数值
        """
        self._stub_agent(monkeypatch)

        response = client.post(
            "/api/v1/chat/messages",
            json={"session_id": "guest-card-frame-0001", "content": "推荐一本书"},
        )
        assert response.status_code == 200
        frames = _frames(response.text)
        events = [name for name, _ in frames]

        assert "cards" in events, f"cards frame missing; got {events}"
        assert events.index("cards") < events.index("done")
        assert dict(frames)["cards"]["items"] == [
            {"kind": "books", "mode": "recommend", "items": [CARD_ITEM]}
        ]

    def test_cards_frame_survives_stream_error(self, client, monkeypatch):
        """工具成功但回答失败时，已经产出的卡片不能跟着丢掉"""
        self._stub_agent(monkeypatch, fail_after_cards=True)

        response = client.post(
            "/api/v1/chat/messages",
            json={"session_id": "guest-card-error-0001", "content": "推荐一本书"},
        )
        frames = _frames(response.text)
        events = [name for name, _ in frames]

        assert "cards" in events
        assert events.index("cards") < events.index("error")

    def test_title_frame_arrives_before_done(self, client, student, monkeypatch):
        """会话标题帧必须早于 done：前端在 onDone 里写回会话列表，晚到就丢（AGENTS §5）"""
        self._stub_agent(monkeypatch)
        created = client.post("/api/v1/chat/sessions", json={}, headers=student)
        assert created.status_code == 201, created.text
        session_id = created.json()["id"]

        try:
            response = client.post(
                "/api/v1/chat/messages",
                json={"session_id": session_id, "content": "推荐一本书"},
                headers=student,
            )
            assert response.status_code == 200
            frames = _frames(response.text)
            events = [name for name, _ in frames]

            assert "title" in events, f"title frame missing; got {events}"
            assert events.index("title") < events.index("done")
        finally:
            client.delete(f"/api/v1/chat/sessions/{session_id}", headers=student)

    def test_sources_frame_survives_stream_error(self, client, monkeypatch):
        """失败路径也必须发 sources：检索成功但回答失败时引用不能丢（AGENTS §5）"""
        from app.utils.context import get_sources_collector

        async def fake_run_stream(messages, **kwargs):
            """fake运行流信息

            Args:
                messages: 参数值
                kwargs: 参数参数
            """
            collector = get_sources_collector()
            assert collector is not None, "router must install a sources collector"
            collector.add(
                [
                    {
                        "entry_id": 7,
                        "title": "借阅规则",
                        "score": 0.9,
                        "source": "pdf",
                        "category": "规则",
                    }
                ]
            )
            yield {
                "type": "tool_result",
                "data": {"tool": "search_knowledge_base", "content": "[参考 1] 规则"},
            }
            yield {"type": "error", "data": {"detail": "模型调用失败"}}

        async def fake_title(content: str) -> str:
            """fake标题信息"""
            return "失败路径来源"

        from app.routers import chat as chat_router
        from app.services import chat_title_service

        monkeypatch.setattr(chat_router.AgentService, "run_stream", staticmethod(fake_run_stream))
        monkeypatch.setattr(chat_title_service, "generate_session_title", fake_title)

        response = client.post(
            "/api/v1/chat/messages",
            json={
                "session_id": "guest-sources-error-0001",
                "content": "借阅规则是什么",
            },
        )
        assert response.status_code == 200
        frames = _frames(response.text)
        events = [name for name, _ in frames]

        assert "sources" in events, f"sources frame missing on failure path; got {events}"
        assert events.index("sources") < events.index("error")

    def test_cards_are_persisted_and_replayed(self, client, student, monkeypatch):
        """测试cards判断persistedreplayed信息

        Args:
            client: 客户端参数
            student: 学生参数
            monkeypatch: 参数值
        """
        self._stub_agent(monkeypatch)
        created = client.post("/api/v1/chat/sessions", json={}, headers=student)
        assert created.status_code == 201, created.text
        session_id = created.json()["id"]

        try:
            response = client.post(
                "/api/v1/chat/messages",
                json={"session_id": session_id, "content": "推荐一本书"},
                headers=student,
            )
            assert response.status_code == 200

            history = client.get(f"/api/v1/chat/sessions/{session_id}/messages", headers=student)
            assert history.status_code == 200, history.text
            assistant = [msg for msg in history.json() if msg["role"] == "assistant"]
            assert len(assistant) == 1
            assert assistant[0]["cards"] == [{"kind": "books", "mode": "recommend", "items": [CARD_ITEM]}]
        finally:
            client.delete(f"/api/v1/chat/sessions/{session_id}", headers=student)

    def test_openapi_exposes_cards_on_message_response(self, client):
        """测试openapi暴露cards消息响应信息"""
        spec = client.get("/openapi.json").json()
        props = spec["components"]["schemas"]["MessageResponse"]["properties"]
        assert "cards" in props


class TestCardsPersistenceContract:
    def test_model_declares_cards(self):
        """测试模型declarescards信息"""
        from app.database.models import ChatMessage

        assert "cards" in ChatMessage.__table__.columns

    def test_migration_covers_the_column(self):
        """测试migration覆盖column信息"""
        from tests.conftest import migration_columns

        assert "cards" in migration_columns()["chat_messages"]

    def test_response_exposes_cards(self):
        """测试响应暴露cards信息"""
        from app.schemas.chat import MessageResponse

        assert "cards" in MessageResponse.model_fields
