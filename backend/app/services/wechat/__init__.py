"""公众号 Provider 工厂。"""

from __future__ import annotations

from app.config import WECHAT_SYNC_PROVIDER
from app.services.wechat.api import ApiWechatProvider
from app.services.wechat.base import (
    WechatArticle,
    WechatProvider,
    WechatProviderError,
)


class _NullProvider(WechatProvider):
    """没有任何公众号凭据时使用。"""

    name = "none"

    @classmethod
    def is_configured(cls) -> bool:
        """无凭据 Provider，始终返回 False。"""
        return False

    async def fetch_articles(self, account: str, limit: int) -> list[WechatArticle]:
        """无凭据，直接抛 `WechatProviderError`。

        Args:
            account: 公众号原始 ID。
            limit: 最多拉取的文章数。
        """
        raise WechatProviderError(self.configuration_hint())

    @classmethod
    def configuration_hint(cls) -> str:
        """未启用时展示给管理员的提示。"""
        return (
            "未启用公众号同步；可改用批量导入，或在 backend/.env 配置 "
            "WECHAT_APP_ID、WECHAT_APP_SECRET 并设 WECHAT_SYNC_PROVIDER=api"
        )


_PROVIDERS: dict[str, type[WechatProvider]] = {
    "api": ApiWechatProvider,
    "none": _NullProvider,
}


def get_provider() -> WechatProvider:
    """返回当前配置的 Provider，缺凭据时退回 `none`。"""
    cls = _PROVIDERS.get((WECHAT_SYNC_PROVIDER or "none").strip().lower(), _NullProvider)
    if cls is not _NullProvider and not cls.is_configured():
        return _NullProvider()
    return cls()


def provider_status() -> dict:
    """管理界面展示的内容：当前启用哪个 Provider、它还需要什么。"""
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
