"""特藏索引粒度：学人走单向量加截断，其余类型走分块加不截断"""

# 回归绊线：分块批量 upsert 会写坏向量库

from __future__ import annotations

from types import SimpleNamespace

import app.services.special_collection_service as scs
from app.services.special_collection import indexing as sc_indexing


class _RecordingRAG:
    """记录传给 `replace_entry_vectors` 的参数，返回 1 表示写了一个向量"""

    def __init__(self) -> None:
        """初始化信息"""
        self.calls: list[dict] = []

    def replace_entry_vectors(self, **kwargs):
        """replace条目vectors信息"""
        self.calls.append(kwargs)
        return 1


def _item(collection_type: str, content: str) -> SimpleNamespace:
    # build_item_text / index_item 只读这几个属性，用 SimpleNamespace 造个轻量替身即可
    """条目信息

    Args:
        collection_type: 文本结果
        content: 文本结果

    Returns:
        处理结果
    """
    return SimpleNamespace(
        id=1,
        title="题名",
        creator="责任者",
        era="年代",
        carrier="载体",
        collection_type=collection_type,
        description="",
        content=content,
    )


def test_scholar_uses_single_vector_with_truncation(monkeypatch):
    """测试学人使用single向量truncation信息"""
    rec = _RecordingRAG()
    monkeypatch.setattr(sc_indexing, "RAGService", rec)
    tail = "结尾关键句"
    scholar = _item("hongshu", "论文条目。" * 800 + tail)  # 远超 BULK_EMBED_MAX_CONTENT

    scs.index_item(scholar)

    assert rec.calls[-1]["chunked"] is False
    assert tail not in rec.calls[-1]["content"]  # 单向量 + 截断：尾部不进正文


def test_non_scholar_uses_chunks_without_truncation(monkeypatch):
    """测试non学人使用chunkstruncation信息"""
    rec = _RecordingRAG()
    monkeypatch.setattr(sc_indexing, "RAGService", rec)
    tail = "结尾关键句"
    local = _item("minnan", "地方文献正文。" * 800 + tail)

    scs.index_item(local)

    assert rec.calls[-1]["chunked"] is True
    assert tail in rec.calls[-1]["content"]  # 分块 + 不截断：长文尾部保留


def test_explicit_chunked_overrides_type_default(monkeypatch):
    """测试explicitchunkedoverridestype默认值信息"""
    rec = _RecordingRAG()
    monkeypatch.setattr(sc_indexing, "RAGService", rec)

    scs.index_item(_item("hongshu", "正文"), chunked=True)

    assert rec.calls[-1]["chunked"] is True
