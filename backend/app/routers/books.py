"""图书端点：检索、分类统计、详情与架位。"""

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.database.models import Book
from app.database.session import get_session
from app.schemas.book import (
    BookCategoryStat,
    BookResponse,
    BookSearchResult,
    BookStats,
    LocationResponse,
)
from app.services import book_search_service as bss
from app.tools.common import format_location
from app.utils import rate_limit
from app.utils.auth import get_optional_user
from app.utils.pagination import page_window
from app.utils.sql import escape_like


router = APIRouter(prefix="/api/v1/books", tags=["books"])


def _to_response(book: Book) -> BookResponse:
    """序列化图书，并给出可用的架位。

    导入的馆藏（45 万行）没有 `Location` 行，所以响应里的 `shelf_address`
    取自索书号 —— 中文图书馆按索书号排架，索书号就是架位。规则与
    `app/tools/common.format_location` 一致；没有它，整批真实馆藏的架位都显示为空。
    """
    location = None
    if book.location:
        location = LocationResponse(
            id=book.location.id,
            floor=book.location.floor,
            section=book.location.section,
            shelf=book.location.shelf,
            description=book.location.description,
        )
    return BookResponse(
        id=book.id,
        title=book.title,
        author=book.author,
        isbn=book.isbn,
        publisher=book.publisher,
        category=book.category,
        description=book.description,
        status=book.status,
        call_no=book.call_no,
        marc_no=book.marc_no,
        shelf_address=format_location(book.location, book.call_no),
        location=location,
        created_at=book.created_at,
    )


async def _search_books_response(
    *,
    request: Request,
    q: str,
    author: str,
    category: str,
    page: int,
    size: int,
    session: AsyncSession,
    current_user,
) -> BookSearchResult:
    rate_limit.check(request, current_user, limit=rate_limit.READ_LIMIT, scope="books_read")
    keyword = (q or "").strip()
    if keyword:
        offset, limit = page_window(page, size)
        books, total = await bss.search_page(
            session,
            keyword,
            author=author,
            category=category,
            offset=offset,
            limit=limit,
        )
        return BookSearchResult(
            items=[_to_response(b) for b in books],
            total=total,
            page=page,
            size=size,
        )

    offset, limit = page_window(page, size)
    # 无关键词的浏览（可带 author/category 过滤）拆成两条语句：
    # 1) 先 COUNT 取总数；2) 再按同样条件取本页 id 后 _load_books。
    # 不能用 `COUNT(*) OVER()`：窗口函数会让排序无法走 `ix_books_title`，
    # 45 万行整行进临时排序，且应用每连接固定 `temp_store=MEMORY`
    # （database/session.py），实测单请求峰值 RSS +119MB、并发 10 约 +1.19GB。
    # 拆开后本页查询走索引扫描（<1ms）+ COUNT（~2ms），响应体不变。
    # 不走 search_page —— author 是「作者包含」语义，而关键词检索会跨题名/出版社
    # 等五个字段匹配，把作者筛选并进关键词会改变结果的含义。
    count_query = select(func.count(Book.id))
    if author:
        count_query = count_query.where(Book.author.like(f"%{escape_like(author)}%", escape="\\"))
    if category:
        count_query = count_query.where(Book.category == category)
    total = (await session.execute(count_query)).scalar() or 0

    id_query = select(Book.id)
    if author:
        id_query = id_query.where(Book.author.like(f"%{escape_like(author)}%", escape="\\"))
    if category:
        id_query = id_query.where(Book.category == category)
    ids = (
        (await session.execute(id_query.order_by(Book.title, Book.id).offset(offset).limit(limit)))
        .scalars()
        .all()
    )
    books = await bss._load_books(session, list(ids))

    return BookSearchResult(
        items=[_to_response(b) for b in books],
        # COUNT 无条件执行：offset 越界时本页没有行，前端仍要靠 total 算总页数，
        # 把用户从 ?page=5000 静默拽回第 1 页属于可感知的行为回归。
        total=total,
        page=page,
        size=size,
    )


@router.get("", response_model=BookSearchResult)
async def browse_books(
    request: Request,
    q: str = Query(
        default="",
        max_length=200,
        description="Search query (title / author / ISBN / call number)",
    ),
    author: str = Query(default=""),
    category: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    """馆藏书目集合查询（REST 风格）：过滤与分页都通过查询参数表达。

    `/search` 是历史兼容别名，行为与这里一致。
    """
    return await _search_books_response(
        request=request,
        q=q,
        author=author,
        category=category,
        page=page,
        size=size,
        session=session,
        current_user=current_user,
    )


@router.get("/search", response_model=BookSearchResult)
async def search_books(
    request: Request,
    q: str = Query(
        default="",
        max_length=200,
        description="Search query (title / author / ISBN / call number)",
    ),
    author: str = Query(default=""),
    category: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    """馆藏检索的兼容别名；新调用方请使用 `GET /api/v1/books`。"""
    return await _search_books_response(
        request=request,
        q=q,
        author=author,
        category=category,
        page=page,
        size=size,
        session=session,
        current_user=current_user,
    )


@router.get("/categories", response_model=list[BookCategoryStat])
async def list_categories(
    limit: int = Query(default=200, ge=1, le=1000),
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    """馆藏分类及其册数，按册数降序。

    分类取值必须由后端提供。硬编码英文分类（`fiction` / `science` / …）与 45 万册
    导入馆藏的中图法类目对不上，于是「关键词 + 分类」这个最自然的组合恒为 0 条：

        q=文学                            -> 6,752
        q=文学 AND category=fiction       -> 0      （按英文分类筛选的组合）
        q=文学 AND category=I 文学         -> 5,863

    注意：本路由必须声明在 `/{book_id}` 之前，否则 FastAPI 会先匹配到
    `/{book_id}` 并试图把 `"categories"` 解析成 int，返回 422。
    """
    rows = (
        await session.execute(
            select(Book.category, func.count(Book.id))
            .where(Book.category.is_not(None), Book.category != "")
            .group_by(Book.category)
            .order_by(func.count(Book.id).desc())
            .limit(limit)
        )
    ).all()
    return [BookCategoryStat(category=category, count=count) for category, count in rows]


@router.get("/stats", response_model=BookStats)
async def get_book_stats(
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    """全馆册数与已分类册数，供检索首页展示与口径核对。

    必须声明在 `/{book_id}` 之前，否则 FastAPI 会把 `stats` 当成整数 id。
    """
    total = (await session.execute(select(func.count(Book.id)))).scalar() or 0
    categorized = (
        await session.execute(
            select(func.count(Book.id)).where(Book.category.is_not(None), Book.category != "")
        )
    ).scalar() or 0
    return BookStats(total_books=total, categorized_books=categorized)


@router.get("/{book_id}", response_model=BookResponse)
async def get_book(
    book_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    result = await session.execute(select(Book).options(joinedload(Book.location)).where(Book.id == book_id))
    book = result.unique().scalar_one_or_none()
    if not book:
        raise HTTPException(status_code=404, detail="图书不存在")

    return _to_response(book)


@router.get("/{book_id}/location", response_model=LocationResponse)
async def get_book_location(
    book_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(get_optional_user),
):
    """图书的位置信息。

    没有 `Location` 行（导入的整批馆藏都是这样）时返回一条带索书号的合成记录，
    而不是 404：前端总得显示点什么，而索书号确实就是这本书所在的位置。
    """
    result = await session.execute(select(Book).options(joinedload(Book.location)).where(Book.id == book_id))
    book = result.unique().scalar_one_or_none()
    if not book:
        raise HTTPException(status_code=404, detail="图书不存在")

    if book.location:
        return LocationResponse(
            id=book.location.id,
            floor=book.location.floor,
            section=book.location.section,
            shelf=book.location.shelf,
            description=book.location.description,
        )

    if book.call_no:
        return LocationResponse(
            id=0,
            floor=0,
            section=book.call_no,
            shelf="按索书号排架",
            description=f"《{book.title}》按索书号 {book.call_no} 排架（该书目无独立架位记录）",
        )

    raise HTTPException(status_code=404, detail="馆藏位置不存在")
