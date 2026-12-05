"""馆藏 FTS5 检索与两段扫描兜底"""

from __future__ import annotations

import logging
import sqlite3

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.config import BOOK_SEARCH_FTS_ENABLED, sqlite_file_path
from app.database.models import Book
from app.utils.datetimes import now_local_naive
from app.utils.sql import like_pattern


logger = logging.getLogger(__name__)

_FTS_STATE = "books_fts"
_FTS_MIN_CHARS = 3
_LIKE_ESCAPE = "char(92)"
# 单词生成的 LIKE 条件数上限
_MAX_QUERY_TERMS = 8


def _query_terms(query: str) -> list[str]:
    """按空白拆分检索词"""
    terms = [term for term in (query or "").split() if term]
    if len(terms) > _MAX_QUERY_TERMS:
        logger.warning(
            "馆藏检索词共 %d 个，保留前 %d 个",
            len(terms),
            _MAX_QUERY_TERMS,
        )
        return terms[:_MAX_QUERY_TERMS]
    return terms


def _scan_term_condition(term: str, params: dict, index: int) -> str:
    """构建单关键词跨字段的 OR 条件"""
    key = f"q{index}"
    params[key] = like_pattern(term)
    return (
        f"(b.title LIKE :{key} ESCAPE {_LIKE_ESCAPE}"
        f" OR b.author LIKE :{key} ESCAPE {_LIKE_ESCAPE}"
        f" OR b.isbn LIKE :{key} ESCAPE {_LIKE_ESCAPE}"
        f" OR b.call_no LIKE :{key} ESCAPE {_LIKE_ESCAPE}"
        f" OR b.marc_no LIKE :{key} ESCAPE {_LIKE_ESCAPE})"
    )


def _fts_match(query: str) -> str:
    """将检索词包装为 FTS5 短语"""
    return '"' + query.replace('"', '""') + '"'


def rebuild_fts_index(*, force: bool = False) -> bool:
    """重建 FTS5 全文索引

    Args:
        force: 布尔结果

    Returns:
        布尔结果
    """
    path = sqlite_file_path()
    try:
        connection = sqlite3.connect(path, timeout=15)
    except Exception:
        logger.exception("Cannot open SQLite for books FTS rebuild: %s", path)
        return False

    try:
        connection.execute("PRAGMA busy_timeout=15000")
        connection.execute("PRAGMA temp_store=MEMORY")
        if not force:
            row = connection.execute(
                "SELECT ready FROM search_index_state WHERE name = ?", (_FTS_STATE,)
            ).fetchone()
            if row and row[0]:
                return True
        stamp = now_local_naive().isoformat(" ", "seconds")
        connection.execute(
            "UPDATE search_index_state SET ready = 0, updated_at = ? WHERE name = ?",
            (stamp, _FTS_STATE),
        )
        connection.commit()
        connection.execute("INSERT INTO books_fts(books_fts) VALUES('rebuild')")
        connection.execute(
            "UPDATE search_index_state SET ready = 1, updated_at = ? WHERE name = ?",
            (stamp, _FTS_STATE),
        )
        connection.commit()
        return True
    except Exception:
        logger.exception("Books FTS rebuild failed; search will fall back to scan")
        try:
            connection.execute("UPDATE search_index_state SET ready = 0 WHERE name = ?", (_FTS_STATE,))
            connection.commit()
        except Exception:
            pass
        return False
    finally:
        connection.close()


async def fts_ready(session: AsyncSession) -> bool:
    """读取 FTS 索引就绪状态

    Args:
        session: 会话参数

    Returns:
        布尔结果
    """
    try:
        value = await session.scalar(
            text("SELECT ready FROM search_index_state WHERE name = :name"),
            {"name": _FTS_STATE},
        )
        return bool(value)
    except Exception:
        logger.warning("馆藏全文索引就绪检查失败，检索回退扫描模式", exc_info=True)
        return False


async def _search_fts(
    session: AsyncSession,
    query: str,
    *,
    author: str,
    category: str,
    offset: int,
    limit: int,
) -> tuple[list[int], int]:
    """执行 FTS5 匹配查询"""
    params: dict = {"match": _fts_match(query)}
    conditions = ["books_fts MATCH :match"]
    if author:
        conditions.append("b.author LIKE :author ESCAPE " + _LIKE_ESCAPE)
        params["author"] = like_pattern(author)
    if category:
        conditions.append("b.category = :category")
        params["category"] = category
    where = " AND ".join(conditions)
    from_sql = "FROM books AS b JOIN books_fts ON books_fts.rowid = b.id"
    total = int((await session.scalar(text(f"SELECT COUNT(*) {from_sql} WHERE {where}"), params)) or 0)
    rows = (
        await session.execute(
            text(f"SELECT b.id {from_sql} WHERE {where} ORDER BY b.title, b.id LIMIT :limit OFFSET :offset"),
            {**params, "limit": limit, "offset": offset},
        )
    ).all()
    return [int(row[0]) for row in rows], total


async def _search_scan(
    session: AsyncSession,
    query: str,
    *,
    author: str,
    category: str,
    offset: int,
    limit: int,
) -> tuple[list[int], int]:
    """执行扫描回退查询"""
    terms = _query_terms(query)
    params: dict = {}
    conditions = [_scan_term_condition(term, params, index) for index, term in enumerate(terms)]
    if author:
        conditions.append("b.author LIKE :author ESCAPE " + _LIKE_ESCAPE)
        params["author"] = like_pattern(author)
    if category:
        conditions.append("b.category = :category")
        params["category"] = category
    where = " AND ".join(conditions)
    from_sql = "FROM books AS b NOT INDEXED"
    rows = (
        await session.execute(
            text(
                f"SELECT b.id, COUNT(*) OVER() AS total {from_sql} WHERE {where} "
                "ORDER BY b.title, b.id LIMIT :limit OFFSET :offset"
            ),
            {**params, "limit": max(1, limit), "offset": offset},
        )
    ).all()
    if rows:
        return [int(row[0]) for row in rows], int(rows[0][1])
    # 偏移越界时补充总数查询
    total = int((await session.scalar(text(f"SELECT COUNT(*) {from_sql} WHERE {where}"), params)) or 0)
    return [], total


async def load_books(session: AsyncSession, ids: list[int]) -> list[Book]:
    """按标识列表加载图书

    Args:
        session: 会话参数
        ids: 参数值

    Returns:
        处理结果
    """
    if not ids:
        return []
    result = await session.execute(select(Book).options(joinedload(Book.location)).where(Book.id.in_(ids)))
    by_id = {book.id: book for book in result.unique().scalars().all()}
    return [by_id[book_id] for book_id in ids if book_id in by_id]


async def search_page(
    session: AsyncSession,
    query: str,
    *,
    author: str = "",
    category: str = "",
    offset: int = 0,
    limit: int = 20,
) -> tuple[list[Book], int]:
    """按关键词检索馆藏图书

    Args:
        session: 会话参数
        query: 文本结果
        author: 文本结果
        category: 文本结果
        offset: 整数结果
        limit: 整数结果

    Returns:
        处理结果
    """
    keyword = (query or "").strip()
    if not keyword:
        return [], 0

    terms = _query_terms(keyword)
    # 多关键词使用扫描路径
    use_fts = BOOK_SEARCH_FTS_ENABLED and len(terms) == 1 and len(terms[0]) >= _FTS_MIN_CHARS
    if use_fts and await fts_ready(session):
        try:
            ids, total = await _search_fts(
                session,
                keyword,
                author=author,
                category=category,
                offset=offset,
                limit=limit,
            )
        except Exception:
            logger.exception("Books FTS query failed; falling back to scan")
            ids, total = await _search_scan(
                session,
                keyword,
                author=author,
                category=category,
                offset=offset,
                limit=limit,
            )
    else:
        ids, total = await _search_scan(
            session,
            keyword,
            author=author,
            category=category,
            offset=offset,
            limit=limit,
        )
    return await load_books(session, ids), total
