"""学者档案端点与论文解析，解析必须宽容，丢一行等于少一篇论文"""

from __future__ import annotations

from app.database.models import KnowledgeTriple, SpecialCollectionItem
from app.database.session import async_session
from app.schemas.special_collection import ScholarProfileOut
from app.services import special_collection_service as scs
from app.services.special_collection_service import parse_papers


class TestParsePapers:
    def test_standard_pipe_format(self):
        """测试standardpipe格式信息"""
        papers = parse_papers("题名一 | Plos One | 2011\n题名二 | Nature | 2019")
        assert papers == [
            {"title": "题名一", "venue": "Plos One", "year": "2011"},
            {"title": "题名二", "venue": "Nature", "year": "2019"},
        ]

    def test_fullwidth_pipe(self):
        """全角竖线也要认 —— 中文录入里很常见"""
        papers = parse_papers("题名一｜Plos One｜2011")
        assert papers[0]["venue"] == "Plos One"
        assert papers[0]["year"] == "2011"

    def test_tolerates_extra_spaces(self):
        """测试toleratesextraspaces信息"""
        papers = parse_papers("  题名一   |   Plos  One   |   2011   ")
        assert papers[0]["title"] == "题名一"
        assert papers[0]["year"] == "2011"

    def test_missing_year_line_is_kept(self):
        """丢掉一行等于凭空少一篇论文，所以缺年份也要保留题名"""
        papers = parse_papers("题名一 | Plos One")
        assert len(papers) == 1
        assert papers[0]["title"] == "题名一"
        assert papers[0]["year"] == ""

    def test_year_found_anywhere_in_line(self):
        """测试yearfoundanywhereline信息"""
        papers = parse_papers("题名一 | Plos One | 2011 | 其他元数据")
        assert papers[0]["year"] == "2011"

    def test_year_in_title_only(self):
        """年份混在题名里也要能取出来，否则年份分布会漏统计"""
        papers = parse_papers("A study of 2015 influenza | Plos One")
        assert papers[0]["year"] == "2015"

    def test_blank_lines_ignored(self):
        """测试空白linesignored信息"""
        papers = parse_papers("\n\n题名一 | Plos One | 2011\n\n\n")
        assert len(papers) == 1

    def test_empty_input(self):
        """测试空值输入信息"""
        assert parse_papers("") == []
        assert parse_papers(None) == []

    def test_truncation_notice_is_not_a_paper(self):
        """导入侧超过 200 篇时追加的提示行不能变成一条伪论文"""
        papers = parse_papers("题名一 | Plos One | 2011\n…（另有 37 篇未列出）")
        assert [p["title"] for p in papers] == ["题名一"]

    def test_no_papers_lost_on_messy_input(self):
        """格式混乱时，只要行里有内容就不能整行丢掉"""
        raw = "题名一 | A | 2011\n只有题名\n| 空题名 | 2011\n题名四｜B｜2012"
        papers = parse_papers(raw)
        titles = [p["title"] for p in papers]
        assert "题名一" in titles
        assert "只有题名" in titles
        assert "题名四" in titles
        # 以分隔符开头的行题名为空，跳过是合理的
        assert "" not in titles


class TestSchemaCoversServiceOutput:
    """Pydantic 会静默丢弃模型里没有的键"""

    # 回归绊线：`GraphStatsOut` 漏了 `by_predicate` 时前端筛选下拉框永远是空的，而端点返回 200、所有测试全部通过

    EXPECTED_KEYS = {
        "item_id",
        "title",
        "creator",
        "era",
        "carrier",
        "language",
        "description",
        "source_url",
        "is_vectorized",
        "paper_count",
        "papers",
        "year_min",
        "year_max",
        "year_distribution",
        "venues",
        "orgs",
        "peers",
        "relations",
    }

    def test_schema_declares_every_key(self):
        """测试模型declaresevery键信息"""
        declared = set(ScholarProfileOut.model_fields)
        missing = self.EXPECTED_KEYS - declared
        assert not missing, f"schema 缺少字段，接口会静默丢弃它们：{sorted(missing)}"

    def test_schema_does_not_drop_unknown_to_service(self):
        """反向：模型里不该有服务层根本不产生的字段"""
        extra = set(ScholarProfileOut.model_fields) - self.EXPECTED_KEYS
        assert not extra, f"schema 声明了服务层不返回的字段：{sorted(extra)}"


class TestProfileEndpoint:
    def test_unknown_item_returns_404(self, client):
        """测试未知条目返回404信息"""
        resp = client.get("/api/v1/special-collections/99999999/profile")
        assert resp.status_code == 404

    def test_profile_shape_for_real_item(self, client, graph_corpus):
        """用 fixture 的学人条目，不再依赖开发者库里是否有导入数据"""
        item_id = graph_corpus["item_ids"][1]
        resp = client.get(f"/api/v1/special-collections/{item_id}/profile")
        assert resp.status_code == 200
        body = resp.json()

        assert body["item_id"] == item_id
        assert body["paper_count"] == len(body["papers"])
        assert body["paper_count"] >= 2
        assert isinstance(body["venues"], list)
        assert isinstance(body["peers"], list)
        assert body["papers"][0]["title"]

    def test_search_marks_only_imported_scholars(self, client, graph_corpus):
        """`hongshu` 是类目，不等于论文档案；前端靠 `is_scholar` 决定跳哪一页"""
        resp = client.get("/api/v1/special-collections/search", params={"size": 50})
        assert resp.status_code == 200
        rows = {row["id"]: row for row in resp.json()["items"]}
        assert rows[graph_corpus["item_ids"][1]]["is_scholar"] is True
        assert rows[graph_corpus["item_ids"][0]]["is_scholar"] is False

    async def test_curated_hongshu_item_is_not_a_scholar_profile(self):
        """人工整理的红树人物条目不能被解析成论文列表"""
        # 回归绊线：曾经只按 `collection_type == "hongshu"` 判断，一篇连贯的人物特写被拆成 5 篇论文，年份分布也跟着编造出来
        async with async_session() as session:
            item = SpecialCollectionItem(
                title="红树人物特写",
                collection_type="hongshu",
                content="这是一篇连贯的人物特写。\n第二段仍然不是论文。",
                source_url="demo:curated:scholar-probe",
                status="published",
            )
            session.add(item)
            await session.commit()
            try:
                assert await scs.scholar_profile(session, item.id) is None
            finally:
                await session.delete(item)
                await session.commit()

    def test_peers_never_include_self(self, client, graph_corpus):
        """同机构学人列表里不能出现自己"""
        item_id = graph_corpus["item_ids"][1]
        body = client.get(f"/api/v1/special-collections/{item_id}/profile").json()
        assert all(peer["item_id"] != item_id for peer in body["peers"])

    async def test_archived_peers_are_excluded(self, graph_corpus):
        """归档学人不能出现在公开档案的“同机构学人”里，否则点击即 404"""
        async with async_session() as session:
            peer = SpecialCollectionItem(
                title="归档测试学人",
                collection_type="hongshu",
                status="archived",
                source_url="test:archived-peer",
            )
            session.add(peer)
            await session.flush()
            session.add(
                KnowledgeTriple(
                    item_id=peer.id,
                    subject="归档测试学人",
                    predicate="任职于",
                    object="厦门大学",
                    subject_type="person",
                    object_type="org",
                    confidence="high",
                    source_span="测试",
                )
            )
            await session.commit()
            try:
                profile = await scs.scholar_profile(session, graph_corpus["item_ids"][1])
                assert profile is not None
                assert all(row["item_id"] != peer.id for row in profile["peers"])
            finally:
                await session.delete(peer)
                await session.commit()
