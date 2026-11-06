"""公开在线目录端点：供图书检索页在 BOOK_DATA_SOURCE=online 时使用。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_session
from app.schemas.catalog import (
    CatalogBook,
    CatalogConfig,
    CatalogHighlightsResponse,
    CatalogHolding,
    CatalogSearchResult,
)
from app.services.catalog_fields import SEARCH_FIELD_OPTIONS, SORT_OPTIONS
from app.services.catalog_highlight_service import load_highlights
from app.services.catalog_service import (
    CatalogError,
    CatalogInputError,
    CatalogService,
    CatalogUnavailableError,
)
from app.tools.common import is_online_mode
from app.utils import rate_limit
from app.utils.auth import get_optional_user


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/catalog", tags=["catalog"])

_ONLINE_NOTICE = "检索结果来自图书馆 OPAC，实时返回；馆藏状态与复本以详情为准。"
_LOCAL_NOTICE = "检索结果来自本地馆藏目录。"


def _ensure_online() -> None:
    if not is_online_mode():
        raise HTTPException(status_code=409, detail="当前图书数据源不是在线 OPAC")


def _catalog_http_error(exc: CatalogError) -> HTTPException:
    """把服务层错误收敛为稳定的 HTTP 语义。"""
    if isinstance(exc, CatalogInputError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, CatalogUnavailableError):
        logger.warning("Catalog unavailable: %s", exc)
        return HTTPException(status_code=503, detail=str(exc))
    logger.warning("Catalog request failed: %s", exc)
    return HTTPException(status_code=502, detail=str(exc))


@router.get("/config", response_model=CatalogConfig)
async def get_catalog_config():
    """返回当前数据源与前端可用的检索选项；db 模式也会返回，便于统一初始化。"""
    online = is_online_mode()
    return CatalogConfig(
        source="online" if online else "db",
        online=online,
        label="在线馆藏目录" if online else "本地馆藏目录",
        notice=_ONLINE_NOTICE if online else _LOCAL_NOTICE,
        search_fields=SEARCH_FIELD_OPTIONS if online else [],
        sort_options=SORT_OPTIONS if online else [],
        supports_categories=not online,
        supports_browse_all=not online,
        supports_stats=not online,
    )


@router.get("/highlights", response_model=CatalogHighlightsResponse)
async def get_catalog_highlights(
    limit: int = Query(default=8, ge=1, le=20),
    kind: str = Query(default=""),
    source: str = Query(default=""),
    session: AsyncSession = Depends(get_session),
):
    """热门榜与馆员推荐快照；两种图书数据源下都可用。"""
    return await load_highlights(session, limit=limit, kind=kind, source=source)


async def _search_catalog_response(
    *,
    request: Request,
    q: str,
    field: str,
    page: int,
    size: int,
    sort: str,
    order: str,
    category: str,
    current_user,
):
    _ensure_online()
    # 登录用户按账号限流；游客仍按 IP，避免校园 NAT 下所有读者共享一个桶。
    rate_limit.check(request, current_user, limit=rate_limit.READ_LIMIT, scope="catalog_read")
    keyword = (q or "").strip()
    if not keyword:
        raise HTTPException(status_code=400, detail="请输入检索词")
    try:
        return await CatalogService.search_books(
            keyword,
            field=field,
            page=page,
            page_size=size,
            sort_field=sort,
            sort_type=order,
            category=category,
        )
    except CatalogError as exc:
        raise _catalog_http_error(exc) from exc


@router.get("", response_model=CatalogSearchResult)
async def browse_catalog(
    request: Request,
    q: str = Query(default="", max_length=200, description="检索词"),
    field: str = Query(default="any", description="any/title/author/isbn/call_no"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=50),
    sort: str = Query(default="relevance"),
    order: str = Query(default="desc"),
    category: str = Query(default=""),
    current_user=Depends(get_optional_user),
):
    """在线 OPAC 集合查询（REST 风格）；`/search` 是历史兼容别名。"""
    return await _search_catalog_response(
        request=request,
        q=q,
        field=field,
        page=page,
        size=size,
        sort=sort,
        order=order,
        category=category,
        current_user=current_user,
    )


@router.get("/search", response_model=CatalogSearchResult)
async def search_catalog(
    request: Request,
    q: str = Query(default="", max_length=200, description="检索词"),
    field: str = Query(default="any", description="any/title/author/isbn/call_no"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=50),
    sort: str = Query(default="relevance"),
    order: str = Query(default="desc"),
    category: str = Query(default=""),
    current_user=Depends(get_optional_user),
):
    """在线 OPAC 检索的兼容别名；新调用方请使用 `GET /api/v1/catalog`。"""
    return await _search_catalog_response(
        request=request,
        q=q,
        field=field,
        page=page,
        size=size,
        sort=sort,
        order=order,
        category=category,
        current_user=current_user,
    )


@router.get("/books/{marc_no}", response_model=CatalogBook)
async def get_catalog_book(
    request: Request,
    marc_no: str,
    current_user=Depends(get_optional_user),
):
    _ensure_online()
    rate_limit.check(request, current_user, limit=rate_limit.READ_LIMIT, scope="catalog_read")
    key = (marc_no or "").strip()
    if not key:
        raise HTTPException(status_code=400, detail="请提供书目记录号")
    try:
        book = await CatalogService.get_detail(key)
    except CatalogError as exc:
        raise _catalog_http_error(exc) from exc
    if book is None:
        raise HTTPException(status_code=404, detail="未找到该在线书目")
    return book


@router.get("/books/{marc_no}/holdings", response_model=list[CatalogHolding])
async def get_catalog_holdings(
    request: Request,
    marc_no: str,
    current_user=Depends(get_optional_user),
):
    _ensure_online()
    rate_limit.check(request, current_user, limit=rate_limit.READ_LIMIT, scope="catalog_read")
    key = (marc_no or "").strip()
    if not key:
        raise HTTPException(status_code=400, detail="请提供书目记录号")
    try:
        return await CatalogService.get_holdings(key)
    except CatalogError as exc:
        raise _catalog_http_error(exc) from exc
