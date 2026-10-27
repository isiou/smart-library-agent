"""微信公众号官方 API Provider。

实现依据是微信的公开约定：`cgi-bin/token` 取 access_token，
`cgi-bin/freepublish/batchget` 拉已发布文章列表。本机没有可用的
AppID/AppSecret，这段代码从未对真实凭据跑通过，不要把它当成已验证的功能。

首次投入使用前确认这四条：

  - 账号是已认证的服务号且具备 `freepublish` 发布权限，订阅号没有；
  - `access_token` 有效期 7200 秒且受调用频率限制，本模块按过期时间缓存，
    多进程部署时各自缓存会互相顶掉（与限流同理，本项目约定单进程）；
  - 返回的文章只有标题、链接与封面，没有正文，所以每篇要再抓一次链接，
    这里对每条文章调用一次 `DocumentService.scrape_wechat_url`；
  - 出错时也是 HTTP 200，必须检查 `errcode`，只看状态码会静默拿到空列表。

未配置凭据时 `is_configured()` 返回 False，工厂会选 `none` Provider 并给出配置提示，
不会走到这里。
"""

from __future__ import annotations

import asyncio
import logging
import time

from app.config import WECHAT_APP_ID, WECHAT_APP_SECRET
from app.services.wechat.base import WechatArticle, WechatProvider, WechatProviderError


logger = logging.getLogger(__name__)

TOKEN_URL = "https://api.weixin.qq.com/cgi-bin/token"
FREEPUBLISH_URL = "https://api.weixin.qq.com/cgi-bin/freepublish/batchget"

# access_token 有效期 7200 秒，提前 300 秒过期，避免边界上用到失效的 token。
_TOKEN_TTL = 7200 - 300
_HTTP_TIMEOUT = 20.0


class ApiWechatProvider(WechatProvider):
    name = "api"

    _token: str = ""
    _token_expires_at: float = 0.0
    _lock: asyncio.Lock | None = None

    @classmethod
    def is_configured(cls) -> bool:
        return bool(WECHAT_APP_ID and WECHAT_APP_SECRET)

    @classmethod
    def configuration_hint(cls) -> str:
        return (
            "未启用公众号同步；可改用批量导入，或在 backend/.env 配置 "
            "WECHAT_APP_ID、WECHAT_APP_SECRET 并设 WECHAT_SYNC_PROVIDER=api"
        )

    @classmethod
    async def _get_token(cls, *, force: bool = False) -> str:
        """获取并缓存 access_token。"""
        now = time.monotonic()
        if not force and cls._token and now < cls._token_expires_at:
            return cls._token

        # 类级锁：并发同步时不要重复取 token（微信对 token 获取有频率限制）。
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
                # 不保留异常链：httpx 的 HTTPStatusError 文本包含完整 URL，
                # AppSecret 会因此进入日志与运行记录的 error 字段。
                raise WechatProviderError("获取 access_token 失败，请检查网络后重试") from None

            # 微信出错时也是 HTTP 200，必须看 errcode。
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
        token = await self._get_token()
        articles = await self._batch_get(token, limit)

        if not articles and limit > 0:
            # 「一条都没有」既可能是真的没发过，也可能是 token 被顶掉了。重取一次再试。
            token = await self._get_token(force=True)
            articles = await self._batch_get(token, limit)

        # 正文要单独抓：freepublish 只给标题与链接。
        async def build_article(item: dict) -> WechatArticle:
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
            async with semaphore:
                return await build_article(item)

        return await asyncio.gather(*(bounded(item) for item in articles))

    async def _batch_get(self, token: str, limit: int) -> list[dict]:
        import httpx

        collected: list[dict] = []
        offset = 0
        page_size = min(max(limit, 1), 20)  # 微信单页上限 20
        try:
            async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
                while len(collected) < limit:
                    try:
                        resp = await client.post(
                            FREEPUBLISH_URL,
                            params={"access_token": token},
                            json={"offset": offset, "count": page_size, "no_content": 1},
                        )
                        resp.raise_for_status()
                        data = resp.json()
                    except Exception:
                        # access_token 在查询串里，异常链同样不能保留。
                        raise WechatProviderError("拉取公众号发布列表失败，请稍后重试") from None
                    if data.get("errcode"):
                        raise WechatProviderError(
                            f"拉取发布列表被拒绝（errcode={data.get('errcode')}）：{data.get('errmsg', '')}"
                        )
                    batch = data.get("item") or []
                    if not batch:
                        break
                    for entry in batch:
                        # freepublish 的一条「发布」可能含多篇图文。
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
        """复用单 URL 抓取器，保证两条路径产出完全一致的正文。"""
        from app.services.document_service import DocumentService

        try:
            return await asyncio.to_thread(DocumentService.scrape_wechat_url, url)
        except Exception as exc:
            # 正文抓不到不算致命：标题、链接、封面仍然可用。
            logger.warning("WeChat article body scrape failed for %s: %s", url, exc)
            return ""


def _format_ts(value) -> str:
    """Unix 秒 -> 北京时间 ISO 字符串；缺值或越界时返回空串。"""
    from datetime import datetime

    from app.utils.datetimes import BEIJING_TZ, as_local_iso

    try:
        return as_local_iso(datetime.fromtimestamp(int(value), tz=BEIJING_TZ))
    except (TypeError, ValueError, OSError):
        return ""
