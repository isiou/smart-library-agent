"""公众号同步 Provider 抽象"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass(slots=True)
class WechatArticle:
    """与具体 Provider 无关的公众号文章"""

    title: str
    url: str
    # 正文可空，官方素材需另抓链接
    content: str = ""
    summary: str = ""
    published_at: str = ""
    cover_image_url: str = ""
    # 活动信息由活动服务从正文抽取
    raw: dict = field(default_factory=dict)


class WechatProviderError(RuntimeError):
    """传输层或 Provider 故障"""


class WechatProvider(ABC):
    """异步公众号后端抽象"""

    name: str = "abstract"

    @classmethod
    @abstractmethod
    def is_configured(cls) -> bool:
        """判断 Provider 凭据是否齐全"""

    @abstractmethod
    async def fetch_articles(self, account: str, limit: int) -> list[WechatArticle]:
        """拉取公众号近期文章

        Args:
            account: 公众号标识
            limit: 最大返回文章数

        Raises:
            WechatProviderError: 拉取失败
        """

    @classmethod
    def configuration_hint(cls) -> str:
        """返回未配置时的管理员提示

        Returns:
            文本结果
        """
        return f"公众号同步服务 {cls.name} 未配置"
