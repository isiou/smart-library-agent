"""特藏语义检索的相关度换算。

`retrieve_special` 曾经把 Chroma 的 **L2 距离**直接当成余弦相似度显示
（`1 - d`），于是界面上出现**负的相似度**：一条真正相关的文档
（实测 d = 1.0747）显示为 -0.075，而真实余弦是 0.463。

这个换算依赖两个前提，两个都实测过：
  1. 集合没指定 `hnsw:space`，所以是 Chroma 默认的 L2（平方欧氏）
  2. bge-m3 的输出是单位向量（实测模长 1.0000）

单位向量下 d = 2 - 2·cos，所以 cos = 1 - d/2。前提一旦变化这个公式就不再成立，
因此这里既锁住公式，也锁住「负分不该出现」这个用户可见的后果。
"""

from __future__ import annotations

import pytest

from app.services import special_collection_service as scs


class FakeCollection:
    """只实现 retrieve_special 用到的部分。"""

    def __init__(self, distances):
        self._distances = distances

    def count(self):
        return len(self._distances)

    def query(self, **kwargs):
        n = len(self._distances)
        return {
            "documents": [[f"doc {i}" for i in range(n)]],
            "metadatas": [[{"entry_id": i, "title": f"t{i}", "category": "hongshu"}] for i in range(n)],
            "distances": [list(self._distances)],
        }


class FakeEmbedder:
    def embed(self, text):
        return [0.0] * 8


@pytest.fixture
def patch_chroma(monkeypatch):
    def install(distances):
        fake = FakeCollection(distances)
        monkeypatch.setattr("app.database.chroma.get_or_create_collection", lambda name: fake)
        monkeypatch.setattr(
            "app.services.embedding_service.EmbeddingService.get_instance",
            classmethod(lambda cls: FakeEmbedder()),
        )
        return fake

    return install


class TestScoreFormula:
    def test_unit_vector_l2_distance_is_converted_correctly(self, patch_chroma):
        """d = 1.0747 是实测值：一条对闽南查询最相关的文档。

        正确答案是 0.463，不是 -0.075。
        """
        patch_chroma([1.0747])
        hits = scs.retrieve_special("和闽南相关的资料", top_k=1)
        assert len(hits) == 1
        assert hits[0]["score"] == pytest.approx(0.463, abs=0.001)

    def test_relevant_document_never_scores_negative(self, patch_chroma):
        """**这是用户实际看到的现象**：分数不该是负数。

        余弦相似度的取值范围是 [-1, 1]，而单位向量下 L2 距离最大为 2
        （完全反向）。d <= 2 时 1 - d/2 >= 0，所以正常检索结果不该出现负分。
        """
        patch_chroma([1.0747, 1.5, 1.9, 2.0])
        hits = scs.retrieve_special("任何查询", top_k=4)
        assert all(hit["score"] >= 0 for hit in hits), [h["score"] for h in hits]

    def test_identical_vector_scores_one(self, patch_chroma):
        """距离 0（完全相同）必须得 1.0，否则换算系数就是错的。"""
        patch_chroma([0.0])
        assert scs.retrieve_special("x", top_k=1)[0]["score"] == 1.0

    def test_opposite_vector_scores_zero(self, patch_chroma):
        """距离 2（完全反向）得 0.0 —— 两条边界一起把系数 1/2 钉死。"""
        patch_chroma([2.0])
        assert scs.retrieve_special("x", top_k=1)[0]["score"] == 0.0

    def test_empty_query_returns_nothing(self, patch_chroma):
        patch_chroma([1.0])
        assert scs.retrieve_special("   ", top_k=3) == []
