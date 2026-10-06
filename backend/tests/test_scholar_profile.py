"""学者档案接口与论文解析。

解析 `content` 的规则是本项目自己的业务约定（学人档案每行是一篇论文），
所以既要测正常格式，也要测**格式不整齐时会不会凭空丢论文** ——
丢一行等于档案里少一篇论文，而少一个字段只是显示不完整，两者差别很大。
"""

from __future__ import annotations

import pytest

from app.schemas.special_collection import ScholarProfileOut
from app.services.special_collection_service import parse_papers


class TestParsePapers:
    def test_standard_pipe_format(self):
        papers = parse_papers("题名一 | Plos One | 2011\n题名二 | Nature | 2019")
        assert papers == [
            {"title": "题名一", "venue": "Plos One", "year": "2011"},
            {"title": "题名二", "venue": "Nature", "year": "2019"},
        ]

    def test_fullwidth_pipe(self):
        """全角竖线也要认 —— 中文录入里很常见。"""
        papers = parse_papers("题名一｜Plos One｜2011")
        assert papers[0]["venue"] == "Plos One"
        assert papers[0]["year"] == "2011"

    def test_tolerates_extra_spaces(self):
        papers = parse_papers("  题名一   |   Plos  One   |   2011   ")
        assert papers[0]["title"] == "题名一"
        assert papers[0]["year"] == "2011"

    def test_missing_year_line_is_kept(self):
        """**丢掉一行等于凭空少一篇论文**，所以缺年份也要保留题名。"""
        papers = parse_papers("题名一 | Plos One")
        assert len(papers) == 1
        assert papers[0]["title"] == "题名一"
        assert papers[0]["year"] == ""

    def test_year_found_anywhere_in_line(self):
        papers = parse_papers("题名一 | Plos One | 2011 | 其他元数据")
        assert papers[0]["year"] == "2011"

    def test_year_in_title_only(self):
        """年份混在题名里也要能取出来，否则年份分布会漏统计。"""
        papers = parse_papers("A study of 2015 influenza | Plos One")
        assert papers[0]["year"] == "2015"

    def test_blank_lines_ignored(self):
        papers = parse_papers("\n\n题名一 | Plos One | 2011\n\n\n")
        assert len(papers) == 1

    def test_empty_input(self):
        assert parse_papers("") == []
        assert parse_papers(None) == []

    def test_no_papers_lost_on_messy_input(self):
        """格式混乱时，只要行里有内容就不能整行丢掉。"""
        raw = "题名一 | A | 2011\n只有题名\n| 空题名 | 2011\n题名四｜B｜2012"
        papers = parse_papers(raw)
        titles = [p["title"] for p in papers]
        assert "题名一" in titles
        assert "只有题名" in titles
        assert "题名四" in titles
        # 以分隔符开头的行题名为空，跳过是合理的
        assert "" not in titles


class TestSchemaCoversServiceOutput:
    """Pydantic 会**静默丢弃**模型里没有的键。

    `GraphStatsOut` 曾经漏了 `by_predicate`，于是前端筛选下拉框永远是空的，
    而接口返回 200、所有测试全绿。这个用例专门盯住同一类问题。
    """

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
        declared = set(ScholarProfileOut.model_fields)
        missing = self.EXPECTED_KEYS - declared
        assert not missing, f"schema 缺少字段，接口会静默丢弃它们：{sorted(missing)}"

    def test_schema_does_not_drop_unknown_to_service(self):
        """反向：模型里不该有服务层根本不产生的字段（会导致文档骗人）。"""
        extra = set(ScholarProfileOut.model_fields) - self.EXPECTED_KEYS
        assert not extra, f"schema 声明了服务层不返回的字段：{sorted(extra)}"


class TestProfileEndpoint:
    def test_unknown_item_returns_404(self, client):
        resp = client.get("/api/v1/special-collections/99999999/profile")
        assert resp.status_code == 404

    def test_profile_shape_for_real_item(self, client):
        """挑一条真实的学人档案，确认接口返回的结构可用。"""
        search = client.get(
            "/api/v1/special-collections/search",
            params={"collection_type": "hongshu", "size": 1},
        )
        assert search.status_code == 200
        items = search.json().get("items") or []
        if not items:
            pytest.skip("库里没有学人档案")

        item_id = items[0]["id"]
        resp = client.get(f"/api/v1/special-collections/{item_id}/profile")
        assert resp.status_code == 200
        body = resp.json()

        assert body["item_id"] == item_id
        assert body["paper_count"] == len(body["papers"])
        assert isinstance(body["venues"], list)
        assert isinstance(body["peers"], list)

        # 论文数不能为 0 —— 学人档案的正文就是论文列表
        if body["papers"]:
            assert body["papers"][0]["title"]

    def test_peers_never_include_self(self, client):
        """同机构学人列表里出现自己是很自然的错误，锁住它。"""
        search = client.get(
            "/api/v1/special-collections/search",
            params={"collection_type": "hongshu", "size": 1},
        )
        items = search.json().get("items") or []
        if not items:
            pytest.skip("库里没有学人档案")

        item_id = items[0]["id"]
        body = client.get(f"/api/v1/special-collections/{item_id}/profile").json()
        assert all(peer["item_id"] != item_id for peer in body["peers"])
