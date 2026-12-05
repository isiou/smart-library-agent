"""公众号同步 Provider 工厂"""

from __future__ import annotations

from app.config import WECHAT_SYNC_PROVIDER
from app.services.wechat.api import ApiWechatProvider
from app.services.wechat.base import (
    WechatArticle,
    WechatProvider,
    WechatProviderError,
)


class _NullProvider(WechatProvider):
    """未配置任何凭据时使用的空实现"""

    name = "none"

    @classmethod
    def is_configured(cls) -> bool:
        """无凭据 Provider

        Returns:
            布尔结果
        """
        return False

    async def fetch_articles(self, account: str, limit: int) -> list[WechatArticle]:
        """无凭据时直接抛出错误

        Args:
            account: 公众号原始标识
            limit: 最大拉取文章数

        Raises:
            WechatProviderError: 异常情形
        """
        raise WechatProviderError(self.configuration_hint())

    @classmethod
    def configuration_hint(cls) -> str:
        """返回未启用时的管理员提示

        Returns:
            文本结果
        """
        return (
            "未启用公众号同步；可改用批量导入，或在 backend/.env 配置 "
            "WECHAT_APP_ID、WECHAT_APP_SECRET 并设 WECHAT_SYNC_PROVIDER=api"
        )


_PROVIDERS: dict[str, type[WechatProvider]] = {
    "api": ApiWechatProvider,
    "none": _NullProvider,
}


def get_provider() -> WechatProvider:
    """返回当前配置的 Provider

    Returns:
        处理结果
    """
    cls = _PROVIDERS.get((WECHAT_SYNC_PROVIDER or "none").strip().lower(), _NullProvider)
    if cls is not _NullProvider and not cls.is_configured():
        return _NullProvider()
    return cls()


def provider_status() -> dict:
    """返回管理界面展示的 Provider 信息

    Returns:
        字典结果
    """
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
