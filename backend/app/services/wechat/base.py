"""微信公众号同步 Provider 抽象。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass(slots=True)
class WechatArticle:
    """一篇公众号文章，与具体 Provider 无关。"""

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
    """传输层或 Provider 故障 —— 调用方降级处理，不要崩。"""


class WechatProvider(ABC):
    """异步的公众号后端抽象。"""

    name: str = "abstract"

    @classmethod
    @abstractmethod
    def is_configured(cls) -> bool:
        """该 Provider 所需的凭据是否齐全。"""

    @abstractmethod
    async def fetch_articles(self, account: str, limit: int) -> list[WechatArticle]:
        """拉取公众号最近的文章。

        Args:
            account: 公众号标识。
            limit: 最多返回的文章数。

        Raises:
            WechatProviderError: 拉取失败。
        """

    @classmethod
    def configuration_hint(cls) -> str:
        """该 Provider 未配置时向管理员展示的提示。"""
        return f"公众号同步服务 {cls.name} 未配置"
