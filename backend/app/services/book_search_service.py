"""馆藏检索：FTS5 trigram 与 2 字查询的两段扫描兜底。

FTS5 trigram 对少于 3 个字符的查询不生效，而中文馆藏检索里 2 字词很常见。
因此单关键词 >=3 字走 FTS5，<3 字与多关键词走 `NOT INDEXED` 两段查询；
词之间 AND、每个词跨 5 字段 OR，两条路径都按 `title, id` 稳定排序。
"""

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
# 每个词都会生成 5 个 LIKE 条件；不设上限时 1000 个词会构造 5000 个绑定参数
# 并让全表扫描做同样多次比较。检索页的语义是“少量关键词”，8 个足够覆盖。
_MAX_QUERY_TERMS = 8


def _query_terms(query: str) -> list[str]:
    """按空白拆词；馆藏检索页与对话工具共用同一种“词之间 AND”的语义。"""
    terms = [term for term in (query or "").split() if term]
    if len(terms) > _MAX_QUERY_TERMS:
        logger.warning("Book search query has %d terms; keeping the first %d", len(terms), _MAX_QUERY_TERMS)
        return terms[:_MAX_QUERY_TERMS]
    return terms


def _scan_term_condition(term: str, params: dict, index: int) -> str:
    """单个关键词跨 5 个字段的 OR 条件；参数名按序号隔离。"""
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
    """把用户词包成 FTS5 短语，避免被当成布尔语法。"""
    return '"' + query.replace('"', '""') + '"'


def rebuild_fts_index(*, force: bool = False) -> bool:
    """用 SQLite 原生连接重建 FTS 索引；供启动后台任务与测试调用。"""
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
    """读取 FTS 就绪标记；表不存在或读取失败都视为未就绪。"""
    try:
        value = await session.scalar(
            text("SELECT ready FROM search_index_state WHERE name = :name"),
            {"name": _FTS_STATE},
        )
        return bool(value)
    except Exception:
        logger.warning("Books FTS readiness check failed; search falls back to scan", exc_info=True)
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
    """2 字查询、多关键词与 FTS 未就绪时的扫描查询。

    `NOT INDEXED` 强制表扫描后临时排序，避免优化器走 title 索引逐行回表。
    窗口函数在一次扫描里同时取总数与本页 id；两次独立扫描实测约 350ms，
    合并后约 180ms。每个空格分隔的词可跨 5 个字段命中，词之间 AND；
    排序固定为 `title, id`，同名书深分页不会重复或遗漏。
    """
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
    # offset 越界时窗口查询没有行，补一次 COUNT 以便前端仍能算出总页数。
    total = int((await session.scalar(text(f"SELECT COUNT(*) {from_sql} WHERE {where}"), params)) or 0)
    return [], total


async def load_books(session: AsyncSession, ids: list[int]) -> list[Book]:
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
    """按关键词检索；FTS 不可用时自动回退到两段扫描。"""
    keyword = (query or "").strip()
    if not keyword:
        return [], 0

    terms = _query_terms(keyword)
    # 多关键词走扫描路径：FTS5 trigram 对不足 3 字的词不建索引，混合长短词时
    # 用 MATCH 会让短词静默丢失；扫描路径的 AND 语义与对话工具一致。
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
