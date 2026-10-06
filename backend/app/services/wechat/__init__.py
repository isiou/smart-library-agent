"""公众号 Provider 工厂。

与 `app/services/search/` 同构：由 `WECHAT_SYNC_PROVIDER` 选择实现，
未配置凭据时降级到 `none` 并给出**可操作的**提示，绝不抛异常。

    WECHAT_SYNC_PROVIDER=api    # 微信官方 API（需 WECHAT_APPID / WECHAT_SECRET）
    WECHAT_SYNC_PROVIDER=none   # 默认。此时「批量导入链接」仍然可用

默认是 `none` 而不是 `api`：没有凭据时选 `api` 只会得到一个必然失败的路径，
而 `none` 会明确告诉管理员「去配凭据，或者用批量粘贴」—— 后者零凭据可用。
"""

from __future__ import annotations

from app.config import WECHAT_SYNC_PROVIDER
from app.services.wechat.api import ApiWechatProvider
from app.services.wechat.base import (
    WechatArticle,
    WechatProvider,
    WechatProviderError,
)


class _NullProvider(WechatProvider):
    """Used when no official-account credentials exist."""

    name = "none"

    @classmethod
    def is_configured(cls) -> bool:
        return False

    async def fetch_articles(self, account: str, limit: int) -> list[WechatArticle]:
        raise WechatProviderError(self.configuration_hint())

    @classmethod
    def configuration_hint(cls) -> str:
        return (
            "未启用公众号自动同步。批量导入链接不需要任何凭据，可直接使用；"
            "若要开启自动同步，请在 backend/.env 设置 WECHAT_APPID、WECHAT_SECRET，"
            "并把 WECHAT_SYNC_PROVIDER 设为 api（需已认证服务号且有发布接口权限）。"
        )


_PROVIDERS: dict[str, type[WechatProvider]] = {
    "api": ApiWechatProvider,
    "none": _NullProvider,
}


def get_provider() -> WechatProvider:
    """Return the configured provider.

    Falls back to ``none`` when the requested provider lacks credentials, so the
    caller always gets an object that can explain itself rather than an exception
    at import time.
    """
    cls = _PROVIDERS.get((WECHAT_SYNC_PROVIDER or "none").strip().lower(), _NullProvider)
    if cls is not _NullProvider and not cls.is_configured():
        return _NullProvider()
    return cls()


def provider_status() -> dict:
    """What the admin UI shows: which provider is active and what it needs."""
    provider = get_provider()
    return {
        "provider": provider.name,
        "configured": provider.is_configured(),
        "hint": "" if provider.is_configured() else provider.configuration_hint(),
    }


__all__ = [
    "WechatArticle",
    "WechatProvider",
    "WechatProviderError",
    "get_provider",
    "provider_status",
]
