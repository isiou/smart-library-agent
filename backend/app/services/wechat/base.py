"""微信公众号同步 Provider 接口。

与 `app/services/search/` 同构：抽象基类 + 具体实现 + 工厂，由环境变量选择，
未配置时**降级而不是抛异常**。

## 为什么要有 Provider 抽象

拉取公众号文章有两条完全不同的路：

1. **微信公众号官方 API**（`api.py`）—— 需要已认证服务号的 AppID/AppSecret，
   且有接口权限与调用配额限制。本项目**默认没有这些凭据**，所以它是可选的。
2. **管理员批量粘贴链接**（走 `DocumentService.scrape_wechat_url`）——
   零凭据、随时可用，是默认路径。

把两者收敛到同一个接口，调用方（`activity_service`）不必关心走的是哪条路；
没配凭据时 `configuration_hint()` 会告诉管理员该配什么，而不是给一个 500。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass(slots=True)
class WechatArticle:
    """一篇公众号文章，provider-agnostic。"""

    title: str
    url: str
    # 正文纯文本。官方 API 的图文素材不带正文，需要再抓一次链接，所以这里可空。
    content: str = ""
    summary: str = ""
    published_at: str = ""
    cover_image_url: str = ""
    # 原文里的活动时间/地点往往只出现在正文，由 activity_service 尽力抽取。
    raw: dict = field(default_factory=dict)


class WechatProviderError(RuntimeError):
    """Transport/provider failure — callers degrade instead of crashing."""


class WechatProvider(ABC):
    """Async WeChat official-account backend."""

    name: str = "abstract"

    @classmethod
    @abstractmethod
    def is_configured(cls) -> bool:
        """True when the credentials this provider needs are present."""

    @abstractmethod
    async def fetch_articles(self, account: str, limit: int) -> list[WechatArticle]:
        """Return up to ``limit`` recent articles for ``account``.

        Raises ``WechatProviderError`` on failure.
        """

    @classmethod
    def configuration_hint(cls) -> str:
        """Shown to the admin when this provider is not configured."""
        return f"公众号同步服务 {cls.name} 未配置"
