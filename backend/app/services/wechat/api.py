"""微信公众号官方 API Provider"""

from __future__ import annotations

import asyncio
import logging
import time

from app.config import WECHAT_APP_ID, WECHAT_APP_SECRET
from app.services.wechat.base import WechatArticle, WechatProvider, WechatProviderError


logger = logging.getLogger(__name__)

TOKEN_URL = "https://api.weixin.qq.com/cgi-bin/token"
FREEPUBLISH_URL = "https://api.weixin.qq.com/cgi-bin/freepublish/batchget"

# access_token 提前过期秒数
_TOKEN_TTL = 7200 - 300
_HTTP_TIMEOUT = 20.0


class ApiWechatProvider(WechatProvider):
    """基于微信官方 API 的 Provider"""

    name = "api"

    _token: str = ""
    _token_expires_at: float = 0.0
    _lock: asyncio.Lock | None = None

    @classmethod
    def is_configured(cls) -> bool:
        """判断凭据是否齐备

        Returns:
            布尔结果
        """
        return bool(WECHAT_APP_ID and WECHAT_APP_SECRET)

    @classmethod
    def configuration_hint(cls) -> str:
        """返回未配置时的管理员提示

        Returns:
            文本结果
        """
        return (
            "未启用公众号同步；可改用批量导入，或在 backend/.env 配置 "
            "WECHAT_APP_ID、WECHAT_APP_SECRET 并设 WECHAT_SYNC_PROVIDER=api"
        )

    @classmethod
    async def _get_token(cls, *, force: bool = False) -> str:
        """获取并缓存访问令牌"""
        now = time.monotonic()
        if not force and cls._token and now < cls._token_expires_at:
            return cls._token

        # 类级锁避免并发重复获取令牌
        if cls._lock is None:
            cls._lock = asyncio.Lock()
        async with cls._lock:
            now = time.monotonic()
            if not force and cls._token and now < cls._token_expires_at:
                return cls._token

            import httpx

            try:
                async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
                    resp = await client.get(
                        TOKEN_URL,
                        params={
                            "grant_type": "client_credential",
                            "appid": WECHAT_APP_ID,
                            "secret": WECHAT_APP_SECRET,
                        },
                    )
                    resp.raise_for_status()
                    data = resp.json()
            except Exception:
                # 不保留异常链以防密钥进入日志
                raise WechatProviderError("获取 access_token 失败，请检查网络后重试") from None

            # 微信错误响应同样返回 HTTP 200
            if data.get("errcode"):
                raise WechatProviderError(
                    f"获取 access_token 被拒绝（errcode={data.get('errcode')}）：{data.get('errmsg', '')}"
                )
            token = data.get("access_token")
            if not token:
                raise WechatProviderError("微信未返回 access_token")

            cls._token = str(token)
            cls._token_expires_at = time.monotonic() + _TOKEN_TTL
            return cls._token

    async def fetch_articles(self, account: str, limit: int) -> list[WechatArticle]:
        """拉取已发布文章并补抓正文

        Args:
            account: 公众号原始标识
            limit: 最大拉取文章数

        Returns:
            处理结果
        """
        token = await self._get_token()
        articles = await self._batch_get(token, limit)

        if not articles and limit > 0:
            # 空结果时重取令牌再试一次
            token = await self._get_token(force=True)
            articles = await self._batch_get(token, limit)

        # 文章正文需单独抓取
        async def build_article(item: dict) -> WechatArticle:
            """构建文章信息

            Args:
                item: 字典结果

            Returns:
                处理结果
            """
            url = item.get("url") or ""
            content = await self._scrape(url) if url else ""
            return WechatArticle(
                title=(item.get("title") or "").strip(),
                url=url,
                content=content,
                summary="",
                published_at=_format_ts(item.get("update_time")),
                cover_image_url=item.get("cover") or "",
                raw=item,
            )

        semaphore = asyncio.Semaphore(5)

        async def bounded(item: dict) -> WechatArticle:
            """bounded信息

            Args:
                item: 字典结果

            Returns:
                处理结果
            """
            async with semaphore:
                return await build_article(item)

        return await asyncio.gather(*(bounded(item) for item in articles))

    async def _batch_get(self, token: str, limit: int) -> list[dict]:
        """batch获取信息

        Args:
            token: 文本结果
            limit: 整数结果

        Returns:
            处理结果

        Raises:
            WechatProviderError: 异常情形
        """
        import httpx

        collected: list[dict] = []
        offset = 0
        page_size = min(max(limit, 1), 20)  # 微信单页数量上限
        try:
            async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
                while len(collected) < limit:
                    try:
                        resp = await client.post(
                            FREEPUBLISH_URL,
                            params={"access_token": token},
                            json={
                                "offset": offset,
                                "count": page_size,
                                "no_content": 1,
                            },
                        )
                        resp.raise_for_status()
                        data = resp.json()
                    except Exception:
                        # 令牌在查询串中，异常链同样不保留
                        raise WechatProviderError("拉取公众号发布列表失败，请稍后重试") from None
                    if data.get("errcode"):
                        raise WechatProviderError(
                            f"拉取发布列表被拒绝（errcode={data.get('errcode')}）：{data.get('errmsg', '')}"
                        )
                    batch = data.get("item") or []
                    if not batch:
                        break
                    for entry in batch:
                        # 一条发布可能含多篇图文
                        for news in (entry.get("content", {}) or {}).get("news_item", []) or []:
                            collected.append(news)
                            if len(collected) >= limit:
                                break
                        if len(collected) >= limit:
                            break
                    total = int(data.get("total_count") or 0)
                    offset += len(batch)
                    if offset >= total:
                        break
        except WechatProviderError:
            raise
        except Exception as exc:
            raise WechatProviderError("拉取公众号文章失败，请检查网络后重试") from exc
        return collected[:limit]

    @staticmethod
    async def _scrape(url: str) -> str:
        """复用单链接抓取器保证正文一致"""
        from app.services.document_service import DocumentService

        try:
            return await asyncio.to_thread(DocumentService.scrape_wechat_url, url)
        except Exception as exc:
            # 正文抓取失败不影响其余字段
            logger.warning("公众号文章 %s 正文抓取失败：%s", url, exc)
            return ""


def _format_ts(value) -> str:
    """将 Unix 秒转换为北京时间字符串"""
    from datetime import datetime

    from app.utils.datetimes import BEIJING_TZ, as_local_iso

    try:
        return as_local_iso(datetime.fromtimestamp(int(value), tz=BEIJING_TZ))
    except (TypeError, ValueError, OSError):
        return ""
