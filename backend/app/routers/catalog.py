"""公开在线馆藏目录端点，BOOK_DATA_SOURCE=online 时供图书检索页使用"""

from __future__ import annotations

import logging
import time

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

_HOLDINGS_TTL_SECONDS = 30.0
_HOLDINGS_CACHE_MAX = 256
_holdings_cache: dict[str, tuple[float, list]] = {}


def _holdings_cache_get(key: str) -> list | None:
    """读取未过期的复本缓存"""
    entry = _holdings_cache.get(key)
    if entry is None:
        return None
    expires_at, holdings = entry
    if time.monotonic() >= expires_at:
        _holdings_cache.pop(key, None)
        return None
    return holdings


def _holdings_cache_put(key: str, holdings: list) -> None:
    """写入复本缓存并淘汰最旧条目"""
    _holdings_cache[key] = (time.monotonic() + _HOLDINGS_TTL_SECONDS, holdings)
    if len(_holdings_cache) > _HOLDINGS_CACHE_MAX:
        oldest = min(_holdings_cache, key=lambda k: _holdings_cache[k][0])
        _holdings_cache.pop(oldest, None)


def _ensure_online() -> None:
    """非在线 OPAC 模式时拒绝请求"""
    if not is_online_mode():
        raise HTTPException(status_code=409, detail="当前图书数据源不是在线 OPAC")


def _catalog_http_error(exc: CatalogError) -> HTTPException:
    """将服务层错误收敛为稳定的 HTTP 语义"""
    if isinstance(exc, CatalogInputError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, CatalogUnavailableError):
        logger.warning("在线目录不可用 %s", exc)
        return HTTPException(status_code=503, detail=str(exc))
    logger.warning("在线目录请求失败 %s", exc)
    return HTTPException(status_code=502, detail=str(exc))


@router.get("/config", response_model=CatalogConfig)
async def get_catalog_config():
    """返回当前数据源与前端可用的检索选项

    Returns:
        处理结果
    """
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
    """查询热门榜与馆员推荐快照

    Args:
        limit: 返回条数上限
        kind: 类别
        source: 来源标识
        session: 会话参数

    Returns:
        处理结果
    """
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
    """执行在线馆藏检索的共用实现"""
    _ensure_online()
    # 登录用户按账号限流以避免校园 NAT 下共享游客桶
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
    """在线 OPAC 馆藏检索，/search 为兼容别名

    Args:
        q: 检索词
        field: 检索字段
        page: 页码，从 1 开始
        size: 每页条数
        sort: 排序字段
        order: 排序方向
        category: 分类名
        request: 请求参数
        current_user: 参数值

    Returns:
        处理结果
    """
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
    """在线 OPAC 检索兼容别名，新调用方应使用 `GET /api/v1/catalog`

    Args:
        q: 检索词
        field: 检索字段
        page: 页码，从 1 开始
        size: 每页条数
        sort: 排序字段
        order: 排序方向
        category: 分类名
        request: 请求参数
        current_user: 参数值

    Returns:
        处理结果
    """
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
    """获取在线书目详情

    Args:
        request: 请求参数
        marc_no: 文本结果
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
        _catalog_http_error: 异常情形
    """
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
    """获取在线书目的复本馆藏，带短时缓存

    Args:
        request: 请求参数
        marc_no: 文本结果
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
        _catalog_http_error: 异常情形
    """
    _ensure_online()
    rate_limit.check(request, current_user, limit=rate_limit.READ_LIMIT, scope="catalog_read")
    key = (marc_no or "").strip()
    if not key:
        raise HTTPException(status_code=400, detail="请提供书目记录号")
    cached = _holdings_cache_get(key)
    if cached is not None:
        return cached
    try:
        holdings = await CatalogService.get_holdings(key)
    except CatalogError as exc:
        raise _catalog_http_error(exc) from exc
    _holdings_cache_put(key, holdings)
    return holdings
