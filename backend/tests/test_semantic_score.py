"""
特藏语义检索的 L2 距离到余弦相似度的换算，依赖单位向量前提
"""
# 回归绊线：`retrieve_special` 曾把 Chroma 的 L2 距离直接当成余弦相似度显示，界面上出现负的相似度（实测 d = 1.0747 显示为 -0.075，真实余弦是 0.463）

from __future__ import annotations

import pytest

from app.services import special_collection_service as scs


class TestScoreFormula:
    def test_unit_vector_l2_distance_is_converted_correctly(self, patch_chroma):
        """
        `d = 1.0747` 是实测值，正确答案是 0.463 而不是 -0.075
        """
        patch_chroma([1.0747])
        hits = scs.retrieve_special("和闽南相关的资料", top_k=1)
        assert len(hits) == 1
        assert hits[0]["score"] == pytest.approx(0.463, abs=0.001)

    def test_relevant_document_never_scores_negative(self, patch_chroma):
        """
        正常检索结果的相似度不该是负数，单位向量下 `d <= 2` 时 `1 - d/2 >= 0`
        """
        patch_chroma([1.0747, 1.5, 1.9, 2.0])
        hits = scs.retrieve_special("任何查询", top_k=4)
        assert all(hit["score"] >= 0 for hit in hits), [h["score"] for h in hits]

    def test_identical_vector_scores_one(self, patch_chroma):
        """
        距离 0（完全相同）必须得 1.0，否则换算系数就是错的
        """
        patch_chroma([0.0])
        assert scs.retrieve_special("x", top_k=1)[0]["score"] == 1.0

    def test_opposite_vector_scores_zero(self, patch_chroma):
        """
        距离 2（完全反向）得 0.0 —— 两条边界一起把系数 1/2 钉死
        """
        patch_chroma([2.0])
        assert scs.retrieve_special("x", top_k=1)[0]["score"] == 0.0

    def test_empty_query_returns_nothing(self, patch_chroma):
        patch_chroma([1.0])
        assert scs.retrieve_special("   ", top_k=3) == []
