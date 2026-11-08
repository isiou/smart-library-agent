"""
Tier 1 扩展功能的纯函数离线测试，不触网、不调模型、不写库
"""

from collections import Counter
from datetime import UTC, datetime

import pytest

from app.prompts.persona import (
    DEFAULT_PERSONA,
    PERSONAS,
    build_persona_block,
    get_persona,
    list_personas,
)
from app.services import interest_graph_service as igs
from app.services.lifecycle_service import (
    ALUMNI,
    FACULTY,
    FRESHMAN,
    GRADUATE,
    JUNIOR,
    SENIOR,
    SOPHOMORE,
    UNKNOWN,
    build_lifecycle_block,
    infer_stage,
)


# T1.3 全生命周期


class TestLifecycleInference:
    NOW = datetime(2026, 10, 3, tzinfo=UTC)

    @pytest.mark.parametrize(
        ("grade", "expected"),
        [
            ("2026", FRESHMAN),  # 入学当年
            ("2025", SOPHOMORE),
            ("2024", JUNIOR),
            ("2023", SENIOR),
            ("2022", GRADUATE),  # 第 5 年
            ("2021", GRADUATE),
            ("2019", ALUMNI),  # 第 8 年，已毕业
            ("26", FRESHMAN),  # 两位年份
            ("2024级", JUNIOR),  # 带后缀
        ],
    )
    def test_matriculation_year(self, grade, expected):
        assert infer_stage(grade, "student", now=self.NOW).key == expected

    @pytest.mark.parametrize(
        ("grade", "expected"),
        [
            ("大一", FRESHMAN),
            ("大二在读", SOPHOMORE),
            ("大三", JUNIOR),
            ("大四", SENIOR),
            ("研一", GRADUATE),
            ("博士", GRADUATE),
            ("校友", ALUMNI),
        ],
    )
    def test_explicit_label(self, grade, expected):
        assert infer_stage(grade, "student", now=self.NOW).key == expected

    def test_role_wins_over_grade(self):
        """
        教师即使填了年级也应按身份判定
        """
        assert infer_stage("2024", "teacher", now=self.NOW).key == FACULTY
        assert infer_stage(None, "teacher", now=self.NOW).key == FACULTY

    @pytest.mark.parametrize("grade", [None, "", "   ", "未知", "abc"])
    def test_unknown_falls_back(self, grade):
        assert infer_stage(grade, "student", now=self.NOW).key == UNKNOWN

    def test_implausible_year_falls_back(self):
        """
        1980 不是入学年份，不应被当成入学 46 年
        """
        assert infer_stage("1980", "student", now=self.NOW).key == UNKNOWN
        assert infer_stage("2099", "student", now=self.NOW).key == UNKNOWN

    def test_every_stage_has_focus(self):
        for key in (
            FRESHMAN,
            SOPHOMORE,
            JUNIOR,
            SENIOR,
            GRADUATE,
            FACULTY,
            ALUMNI,
            UNKNOWN,
        ):
            stage = infer_stage(
                {
                    "freshman": "大一",
                    "sophomore": "大二",
                    "junior": "大三",
                    "senior": "大四",
                }.get(key, "研一"),
                "student",
                now=self.NOW,
            )
            assert stage.focus, f"{key} has no service focus"

    def test_block_contains_marker_and_focus(self):
        stage = infer_stage("大一", "student", now=self.NOW)
        block = build_lifecycle_block(stage, department="信息科学与技术学院", major="计算机")
        assert "[读者生命周期" in block
        assert "信息科学与技术学院" in block
        assert "入馆教育" in block


# T1.4 虚拟馆员人格


class TestPersona:
    def test_default_is_stable(self):
        """
        默认人格必须存在，否则 agent 构建会退回未知 key
        """
        assert DEFAULT_PERSONA in PERSONAS

    def test_unknown_key_falls_back_to_default(self):
        assert get_persona("does-not-exist").key == DEFAULT_PERSONA
        assert get_persona(None).key == DEFAULT_PERSONA
        assert get_persona("").key == DEFAULT_PERSONA

    def test_case_insensitive(self):
        assert get_persona("XIAOJIA").key == "xiaojia"

    def test_personas_are_complete(self):
        """
        每个馆员都必须有形象、场景与多模态声明——赛题明确要求这三项
        """
        for persona in PERSONAS.values():
            assert persona.name
            assert persona.scenarios, f"{persona.key} missing service scenarios"
            assert persona.modalities, f"{persona.key} missing modalities"
            assert persona.avatar, f"{persona.key} missing avatar"
            assert persona.greeting

    def test_block_keeps_fact_rules_subordinate(self):
        """
        人格只应影响语气，不能放松事实性要求
        """
        block = build_persona_block(get_persona("jiashu"))
        assert "不改变任何事实性要求" in block
        assert "必须来自工具结果" in block
        assert "嘉小书" in block

    def test_list_serialises(self):
        items = list_personas()
        assert len(items) == len(PERSONAS)
        assert all({"key", "name", "scenarios", "modalities"} <= set(i) for i in items)


# T1.2 兴趣图谱与社群


def _profile(uid: int, *, vector=None, tags=(), cats=(), dept=None) -> igs.InterestProfile:
    return igs.InterestProfile(
        user_id=uid,
        username=f"u{uid}",
        full_name=f"读者{uid}",
        department=dept,
        major=None,
        grade=None,
        tags=list(tags),
        categories=list(cats),
        vector=vector,
    )


class TestSimilarity:
    def test_cosine_basics(self):
        assert igs.cosine([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
        assert igs.cosine([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
        assert igs.cosine([1.0, 0.0], [-1.0, 0.0]) == pytest.approx(-1.0)

    def test_cosine_degenerate_inputs(self):
        """
        零向量与长度不一致必须返回 0.0，不能抛异常或返回 NaN
        """
        assert igs.cosine([], [1.0]) == 0.0
        assert igs.cosine([0.0, 0.0], [1.0, 1.0]) == 0.0
        assert igs.cosine([1.0], [1.0, 2.0]) == 0.0

    def test_term_overlap_fallback(self):
        a = _profile(1, tags=["科幻", "物理"])
        b = _profile(2, tags=["科幻", "化学"])
        assert igs.term_overlap(a, b) == pytest.approx(1 / 3)

    def test_similarity_uses_vectors_when_present(self):
        a = _profile(1, vector=[1.0, 0.0], tags=["科幻"])
        b = _profile(2, vector=[1.0, 0.0], tags=["完全不同的词"])
        # 向量优先：向量完全相同就是 1.0，哪怕没有一个共同标签
        assert igs.similarity(a, b) == pytest.approx(1.0)

    def test_similarity_falls_back_without_vectors(self):
        a = _profile(1, tags=["科幻", "物理"])
        b = _profile(2, tags=["科幻", "物理"])
        assert igs.similarity(a, b) == pytest.approx(1.0)


class TestPeerMatching:
    def test_excludes_self_and_sorts_desc(self):
        me = _profile(1, tags=["科幻", "物理", "数学"])
        near = _profile(2, tags=["科幻", "物理", "数学"])
        far = _profile(3, tags=["烹饪"])
        matches = igs.match_peers(me, [me, near, far], limit=5)
        assert [m["user_id"] for m in matches] == [2]
        assert matches[0]["shared_interests"]

    def test_respects_limit(self):
        me = _profile(1, tags=["科幻"])
        others = [_profile(i, tags=["科幻"]) for i in range(2, 12)]
        assert len(igs.match_peers(me, [me, *others], limit=3)) == 3

    def test_no_matches_returns_empty(self):
        me = _profile(1, tags=["科幻"])
        other = _profile(2, tags=["园艺"])
        assert igs.match_peers(me, [me, other]) == []

    def test_profile_without_interests_gets_no_matches(self):
        """
        空画像的向量来自空文本，不能据此给出高相似度推荐
        """
        me = _profile(1, tags=[], vector=[1.0, 0.0])
        other = _profile(2, tags=["科幻"], vector=[1.0, 0.0])
        assert igs.match_peers(me, [other]) == []


class TestCommunities:
    def test_singleton_theme_is_not_a_community(self):
        """
        只有一个读者的兴趣不构成社群
        """
        profiles = [_profile(1, tags=["冷门主题"]), _profile(2, tags=["另一个"])]
        assert igs.build_communities(profiles) == []

    def test_shared_theme_forms_community(self):
        profiles = [
            _profile(1, tags=["科幻", "物理"]),
            _profile(2, tags=["科幻", "数学"]),
            _profile(3, tags=["科幻"]),
        ]
        communities = igs.build_communities(profiles)
        assert communities, "shared theme should form a community"
        sci = next(c for c in communities if c.theme == "科幻")
        assert len(sci.members) == 3
        assert sci.name == "科幻研读社"

    def test_members_sorted_by_affinity(self):
        profiles = [
            _profile(1, vector=[1.0, 0.0, 0.0], tags=["科幻", "物理"]),
            _profile(2, vector=[0.9, 0.1, 0.0], tags=["科幻", "化学"]),
        ]
        communities = igs.build_communities(profiles)
        assert communities
        affinities = [aff for _, aff in communities[0].members]
        assert affinities == sorted(affinities, reverse=True)

    def test_centroid_handles_missing_vectors(self):
        assert igs._centroid([]) is None
        assert igs._centroid([[], []]) is None
        assert igs._centroid([[1.0, 2.0], [3.0, 4.0]]) == pytest.approx([2.0, 3.0])


class TestGraph:
    def test_graph_shape(self):
        profiles = [
            _profile(1, tags=["科幻", "物理"], vector=[1.0, 0.0]),
            _profile(2, tags=["科幻", "数学"], vector=[1.0, 0.0]),
        ]
        communities = igs.build_communities(profiles)
        graph = igs.build_graph(profiles, communities)

        kinds = {n["kind"] for n in graph["nodes"]}
        assert kinds == {"reader", "theme"}
        assert any(e["kind"] == "interest" for e in graph["edges"])
        # 向量完全相同（余弦 1.0）必须产出一条同好边
        assert any(e["kind"] == "peer" for e in graph["edges"])
        assert graph["communities"]

    def test_reader_nodes_carry_community(self):
        profiles = [
            _profile(1, tags=["科幻", "物理"]),
            _profile(2, tags=["科幻", "数学"]),
        ]
        communities = igs.build_communities(profiles)
        graph = igs.build_graph(profiles, communities)
        readers = [n for n in graph["nodes"] if n["kind"] == "reader"]
        assert readers[0]["community"] == "科幻"

    def test_interest_edges_only_reference_rendered_themes(self):
        """
        主题节点只保留前 N 个时，兴趣边也必须只指向这些节点
        """
        # 回归绊线：旧实现给全部主题都加边，而节点只保留前 24 个，其余边指向不存在的节点被前端静默丢弃
        total = igs.MAX_THEME_NODES + 6
        profiles = [_profile(i, tags=[f"主题{i}"]) for i in range(1, total + 1)]
        graph = igs.build_graph(profiles, [])
        theme_ids = {n["id"] for n in graph["nodes"] if n["kind"] == "theme"}
        assert len(theme_ids) == igs.MAX_THEME_NODES
        interest = [e for e in graph["edges"] if e["kind"] == "interest"]
        assert interest, "长尾剪枝不能把兴趣边全删掉"
        assert all(e["target"] in theme_ids for e in interest)

    def test_peer_edges_respect_degree_cap(self):
        """
        同好边必须限流：读者两两相似时不能退化成完全图
        """
        profiles = [_profile(i, tags=["共同兴趣"], vector=[1.0, 0.0]) for i in range(1, 9)]
        graph = igs.build_graph(profiles, [])
        peer = [e for e in graph["edges"] if e["kind"] == "peer"]
        assert peer, "完全相同的画像至少应保留一条同好边"
        degrees = Counter()
        for edge in peer:
            degrees[edge["source"]] += 1
            degrees[edge["target"]] += 1
        assert max(degrees.values()) <= igs.PEER_TOP_K
        assert len(peer) <= len(profiles) * igs.PEER_TOP_K // 2


class TestSnapshotCache:
    async def test_snapshot_reuses_profiles_until_forced(self, monkeypatch):
        calls = []

        async def fake_build(session):
            calls.append(session)
            return [_profile(1, tags=["科幻"]), _profile(2, tags=["科幻"])]

        monkeypatch.setattr(igs, "build_profiles", fake_build)
        first = await igs.load_snapshot(object())
        second = await igs.load_snapshot(object())
        assert first[0] is second[0]
        assert len(calls) == 1, "TTL 内的第二次请求不应重新构建画像"

        await igs.load_snapshot(object(), force=True)
        assert len(calls) == 2, "显式重新聚类必须绕过快照"

    async def test_graph_cache_reuses_build_until_snapshot_changes(self, monkeypatch):
        builds = []

        async def fake_build(session):
            return [_profile(1, tags=["科幻"]), _profile(2, tags=["科幻"])]

        def fake_graph(profiles, communities):
            builds.append(profiles)
            return {"nodes": [], "edges": [], "communities": []}

        monkeypatch.setattr(igs, "build_profiles", fake_build)
        monkeypatch.setattr(igs, "build_graph", fake_graph)
        await igs.load_graph_snapshot(object())
        await igs.load_graph_snapshot(object())
        assert len(builds) == 1, "同一快照不应重复计算 O(n²) 图谱"

        await igs.load_snapshot(object(), force=True)
        await igs.load_graph_snapshot(object())
        assert len(builds) == 2, "快照更新后图谱必须重算"


class TestProfileText:
    def test_profile_text_labels_sections(self):
        profile = _profile(1, tags=["科幻"], cats=["I247"], dept="信息学院")
        text = profile.profile_text()
        assert "院系:信息学院" in text
        assert "偏好:科幻" in text
        assert "借阅类目:I247" in text

    def test_terms_dedupe_and_cap(self):
        profile = igs.InterestProfile(
            user_id=1,
            username="u",
            full_name=None,
            department=None,
            major=None,
            grade=None,
            tags=["科幻", "科幻"],
            categories=["科幻", "I247"],
            keywords=["科幻"],
        )
        assert profile.terms == ["科幻", "I247"]

    def test_display_name_falls_back_to_username(self):
        assert _profile(1).display_name == "读者1"
        profile = _profile(2)
        profile.full_name = None
        assert profile.display_name == "u2"


# T1.1 阅读推广（提示词层面，不调 LLM）


class TestPromotionPrompts:
    def test_all_kinds_have_prompts(self):
        from app.prompts.promotion_prompt import PROMPTS
        from app.services.promotion_service import KINDS

        assert set(KINDS) == set(PROMPTS), "every kind needs a prompt"

    def test_prompts_forbid_fabrication(self):
        """
        阅读推广提示词必须明确禁止编造书目信息
        """
        from app.prompts.promotion_prompt import SYSTEM

        assert "不要编造" in SYSTEM or "不得编造" in SYSTEM
        assert "只使用提供的馆藏信息" in SYSTEM

    def test_unfound_book_block_warns(self):
        from app.services.promotion_service import _render_book_block

        block = _render_book_block({"title": "不存在的书", "found": False}, 0)
        assert "未在馆藏中检索到" in block
        assert "不要编造" in block

    def test_found_book_block_includes_holdings(self):
        from app.services.promotion_service import _render_book_block

        block = _render_book_block(
            {
                "found": True,
                "title": "三体",
                "author": "刘慈欣",
                "publisher": "重庆出版社",
                "category": "I247",
                "call_no": "I247.5/1",
                "description": "科幻小说",
                "status": "available",
            },
            7,
        )
        assert "三体" in block
        assert "刘慈欣" in block
        assert "索书号：I247.5/1" in block
        assert "借阅次数：7" in block

    async def test_book_context_finds_title_via_search_page(self):
        """题名 ≥3 字走 search_page（FTS/扫描）路径，命中结果必须是题名包含检索词的书。"""
        from app.database.models import Book
        from app.database.session import async_session
        from app.services.promotion_service import _book_context

        async with async_session() as session:
            book = Book(title="推广上下文测试书名", author="测试作者", status="available")
            session.add(book)
            await session.commit()
            book_id = book.id
        try:
            async with async_session() as session:
                facts, _borrows = await _book_context(session, "推广上下文测试书名")
            assert facts["found"] is True
            assert facts["title"] == "推广上下文测试书名"
        finally:
            async with async_session() as session:
                await session.delete(await session.get(Book, book_id))
                await session.commit()

    async def test_book_context_reports_missing_title(self):
        from app.database.session import async_session
        from app.services.promotion_service import _book_context

        async with async_session() as session:
            facts, _borrows = await _book_context(session, "绝不存在的书名xyz")
        assert facts == {"title": "绝不存在的书名xyz", "found": False}


class TestPromotionToolResponse:
    def test_returns_generated_content_to_the_model(self):
        """
        没有阅读推广历史页面，正文必须由工具返回，否则用户看不到
        """
        from app.services.promotion_service import PromotionResult
        from app.tools.reading_promotion import format_promotion_result

        result = PromotionResult(
            kind="review",
            title="《三体》书评",
            content="这是完整正文，不能只给一句概述。",
            book_title="三体",
            provider="test",
        )
        output = format_promotion_result(result, 7)
        assert "这是完整正文" in output
        assert "完整呈现" in output
        assert "编号 7" in output


# 微信非文章内容检测


class TestNonArticleDetection:
    def test_detects_captcha_wall(self):
        from app.services.document_service import DocumentService

        wall = "环境异常\n当前环境异常，完成验证后即可继续访问。\n去验证"
        assert DocumentService.looks_like_non_article(wall) is not None

    def test_detects_deleted_post(self):
        from app.services.document_service import DocumentService

        assert DocumentService.looks_like_non_article("该内容已被发布者删除") is not None

    def test_detects_too_short(self):
        from app.services.document_service import DocumentService

        assert DocumentService.looks_like_non_article("短") is not None

    def test_accepts_real_article(self):
        from app.services.document_service import DocumentService

        article = (
            "第二届 AI 应用创新大赛\n主题：设计2030年的嘉庚学院图书馆\n"
            "当下人工智能飞速发展，深刻变革知识服务模式与学术研究业态。"
            "面向2030发展愿景，高校图书馆已然突破传统藏书借阅职能。"
        )
        assert DocumentService.looks_like_non_article(article) is None

    def test_marker_far_into_text_is_ignored(self):
        """
        特征词只在前 2000 字内判定，避免正文偶然提到环境异常被误杀
        """
        from app.services.document_service import DocumentService

        article = "正常的图书馆公告正文。" * 200 + "环境异常"
        assert DocumentService.looks_like_non_article(article) is None
