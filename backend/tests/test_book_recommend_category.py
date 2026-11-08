"""荐书分类别名：真实馆藏的中图法分类也要能命中。"""

from __future__ import annotations

from sqlalchemy import delete

from app.database.models import Book
from app.database.session import async_session
from app.tools import book_recommend


async def test_category_prefix_matches_imported_chinese_category():
    """“文学”应命中 `I 文学`，而不是只匹配种子数据的 `literature`。"""
    async with async_session() as session:
        book = Book(
            title="中图法文学测试",
            author="测试作者",
            category="I 文学",
            status="available",
        )
        session.add(book)
        await session.commit()
        book_id = book.id

    try:
        rows = await book_recommend._fetch_books("文学", 8)
        assert any(row.id == book_id for row in rows)
    finally:
        async with async_session() as session:
            await session.execute(delete(Book).where(Book.id == book_id))
            await session.commit()


def test_category_conditions_cover_legacy_and_prefix():
    """英文种子值与中图法前缀都要出现在条件里。"""
    conditions = book_recommend._category_conditions("文学")
    assert len(conditions) >= 2


def test_preference_parts_are_capped_at_eight():
    """拆词必须设上限：本地路径按词逐个做全表扫描，在线路径每词发一次请求。"""
    preferences = "、".join(f"主题{i}" for i in range(20))
    parts = book_recommend._preference_parts(preferences)
    assert len(parts) == 8
    assert parts[0] == "主题0"
    assert parts[-1] == "主题7"
