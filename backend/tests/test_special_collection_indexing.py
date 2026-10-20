"""特藏索引粒度：学人 → 单向量 + 截断；其余类型 → 分块 + 不截断。

这条规则锁两件事：单条编辑不该把学人重切成分块（回归绊线：分块批量 upsert 会写坏向量库），
以及批量重建对非学人长文一律不截断，否则尾部不可检索。用假 `RAGService` 捕获传参，不触碰
ChromaDB 与嵌入后端，因此离线可跑、结果确定。
"""

from __future__ import annotations

from types import SimpleNamespace

import app.services.special_collection_service as scs


class _RecordingRAG:
    """记录传给 `replace_entry_vectors` 的参数，返回 1 表示写了一个向量。"""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def replace_entry_vectors(self, **kwargs):
        self.calls.append(kwargs)
        return 1


def _item(collection_type: str, content: str) -> SimpleNamespace:
    # build_item_text / index_item 只读这几个属性，用 SimpleNamespace 造个轻量替身即可。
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
    rec = _RecordingRAG()
    monkeypatch.setattr(scs, "RAGService", rec)
    tail = "结尾关键句"
    scholar = _item("hongshu", "论文条目。" * 800 + tail)  # 远超 BULK_EMBED_MAX_CONTENT

    scs.index_item(scholar)

    assert rec.calls[-1]["chunked"] is False
    assert tail not in rec.calls[-1]["content"]  # 单向量 + 截断：尾部不进正文


def test_non_scholar_uses_chunks_without_truncation(monkeypatch):
    rec = _RecordingRAG()
    monkeypatch.setattr(scs, "RAGService", rec)
    tail = "结尾关键句"
    local = _item("minnan", "地方文献正文。" * 800 + tail)

    scs.index_item(local)

    assert rec.calls[-1]["chunked"] is True
    assert tail in rec.calls[-1]["content"]  # 分块 + 不截断：长文尾部保留


def test_explicit_chunked_overrides_type_default(monkeypatch):
    rec = _RecordingRAG()
    monkeypatch.setattr(scs, "RAGService", rec)

    scs.index_item(_item("hongshu", "正文"), chunked=True)

    assert rec.calls[-1]["chunked"] is True
