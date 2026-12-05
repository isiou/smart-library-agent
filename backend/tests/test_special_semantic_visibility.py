"""语义检索的 ID 类型与归档、索引可见性"""

from __future__ import annotations

from app.cli.support import connect_sqlite
from app.services import special_collection_service as scs
from app.tools.special_collection import search_special_collections


def _insert_item(connection, *, title: str, status: str, vectorized: int) -> int:
    """插入条目信息

    Args:
        connection: 参数值
        title: 文本结果
        status: 文本结果
        vectorized: 整数结果

    Returns:
        整数结果
    """
    cursor = connection.execute(
        "INSERT INTO special_collection_items "
        "(title, collection_type, status, is_vectorized, source_url, content) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (
            title,
            "hongshu",
            status,
            vectorized,
            f"test:semantic:{title}",
            f"正文 {title}",
        ),
    )
    return int(cursor.lastrowid)


class TestSemanticVisibility:
    def test_route_keeps_only_active_indexed_hits(self, client, graph_corpus, monkeypatch):
        """测试route保持activeindexedhits信息

        Args:
            client: 客户端参数
            graph_corpus: 参数值
            monkeypatch: 参数值
        """
        connection = connect_sqlite()
        try:
            archived_id = _insert_item(connection, title="归档语义条目", status="archived", vectorized=1)
            unindexed_id = _insert_item(connection, title="未索引语义条目", status="completed", vectorized=0)
            connection.commit()
            active_id = graph_corpus["item_ids"][0]
            hits = [
                {
                    "item_id": str(active_id),
                    "title": "图谱语料：嘉庚沿革",
                    "collection_type": "闽南地方文献",
                    "snippet": "可用",
                    "score": 0.9,
                },
                {
                    "item_id": str(archived_id),
                    "title": "归档语义条目",
                    "collection_type": "红树学人档案",
                    "snippet": "不应出现",
                    "score": 0.8,
                },
                {
                    "item_id": str(unindexed_id),
                    "title": "未索引语义条目",
                    "collection_type": "红树学人档案",
                    "snippet": "旧向量，不应出现",
                    "score": 0.7,
                },
            ]
            monkeypatch.setattr(scs, "retrieve_special", lambda *args, **kwargs: hits)
            resp = client.get("/api/v1/special-collections/semantic", params={"q": "测试"})
            assert resp.status_code == 200
            items = resp.json()["items"]
            assert [item["item_id"] for item in items] == [str(active_id)]
        finally:
            connection.execute("DELETE FROM special_collection_items WHERE source_url LIKE 'test:semantic:%'")
            connection.commit()
            connection.close()

    async def test_agent_tool_cannot_return_archived_rows(self, graph_corpus, monkeypatch):
        """测试agent工具cannot返回archived行信息

        Args:
            graph_corpus: 参数值
            monkeypatch: 参数值
        """
        connection = connect_sqlite()
        try:
            archived_id = _insert_item(connection, title="归档工具条目", status="archived", vectorized=1)
            connection.commit()
            active_id = graph_corpus["item_ids"][0]
            hits = [
                {
                    "item_id": str(archived_id),
                    "title": "归档工具条目",
                    "collection_type": "红树学人档案",
                    "snippet": "不应出现在对话里",
                    "score": 0.9,
                },
                {
                    "item_id": str(active_id),
                    "title": "图谱语料：嘉庚沿革",
                    "collection_type": "闽南地方文献",
                    "snippet": "可用",
                    "score": 0.8,
                },
            ]
            monkeypatch.setattr(scs, "retrieve_special", lambda *args, **kwargs: hits)
            output = await search_special_collections.ainvoke({"query": "测试", "limit": 5})
            assert "图谱语料：嘉庚沿革" in output
            assert "归档工具条目" not in output
        finally:
            connection.execute("DELETE FROM special_collection_items WHERE source_url LIKE 'test:semantic:%'")
            connection.commit()
            connection.close()


class TestSeedVectorStatus:
    """播种未改动的 demo 条目时不能重置已建立的索引状态"""

    # 回归绊线：`seed_demo.py` 曾在每次更新时都写入 `is_vectorized=False`，页头长期显示“81 条未建立语义索引”，而 Chroma 中仍有对应向量

    def test_unchanged_row_keeps_index_status(self):
        """测试unchanged行保持索引状态"""
        from types import SimpleNamespace

        from scripts.seed_demo import _apply_special_row

        existing = SimpleNamespace(
            title="厦门市",
            content="位于福建省。",
            keywords=["厦门"],
            is_vectorized=True,
        )
        changed = _apply_special_row(
            existing,
            {
                "title": "厦门市",
                "content": "位于福建省。",
                "keywords": ["厦门"],
                "status": "published",
            },
        )
        assert changed is False
        assert existing.is_vectorized is True

    def test_changed_row_invalidates_index_status(self):
        """测试changed行invalidates索引状态"""
        from types import SimpleNamespace

        from scripts.seed_demo import _apply_special_row

        existing = SimpleNamespace(
            title="厦门市",
            content="旧正文",
            keywords=["厦门"],
            is_vectorized=True,
        )
        changed = _apply_special_row(
            existing,
            {
                "title": "厦门市",
                "content": "新正文",
                "keywords": ["厦门"],
                "status": "published",
            },
        )
        assert changed is True
        assert existing.is_vectorized is False
