"""在线搜索 Provider 的公共接口，以及请求与结果映射两段共用逻辑。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import SEARCH_TIMEOUT


@dataclass(slots=True)
class SearchResult:
    """单条网络搜索结果，与具体 Provider 无关。"""

    title: str
    url: str
    snippet: str = ""
    published: str = ""

    def render(self) -> str:
        """渲染成给模型看的一段文本。"""
        lines = [self.title]
        if self.snippet:
            lines.append(f"   {self.snippet}")
        if self.url:
            lines.append(f"   {self.url}")
        return "\n".join(lines)


class SearchProviderError(RuntimeError):
    """传输层或 Provider 层失败；调用方据此降级为可读提示，不抛原始异常。"""


async def request_json(
    url: str,
    *,
    method: str = "POST",
    json_body: dict[str, Any] | None = None,
    params: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = SEARCH_TIMEOUT,
) -> Any:
    """发起一次搜索请求并解析 JSON 响应体。

    四种失败 —— 超时 / 非 2xx 状态码 / 其它传输错误 / 响应体不是 JSON ——
    统一转成 ``SearchProviderError``，文案与各 Provider 原先分别捕获时逐字一致，
    所以调用方（``app.tools.online_search``）拿到的仍然是同样的可读提示。

    返回解析后的 JSON 原值（未必是 dict），响应体形态由各 Provider 自行校验。
    """
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.request(
                method,
                url,
                json=json_body,
                params=params,
                headers=headers,
            )
            response.raise_for_status()
            return response.json()
    except httpx.TimeoutException as e:
        raise SearchProviderError("在线搜索请求超时，请稍后重试") from e
    except httpx.HTTPStatusError as e:
        raise SearchProviderError(f"在线搜索出错 (HTTP {e.response.status_code})，请稍后重试") from e
    except httpx.HTTPError as e:
        raise SearchProviderError("在线搜索服务暂不可用，请使用馆内图书检索和推荐工具") from e
    except ValueError as e:  # 响应体不是 JSON
        raise SearchProviderError("在线搜索返回了无法解析的内容") from e


def build_results(
    items: Iterable[Any],
    mapper: Callable[[dict[str, Any]], SearchResult],
    limit: int,
) -> list[SearchResult]:
    """把 Provider 的原始条目列表映射成 ``SearchResult`` 列表，最多 ``limit`` 条。

    非字典条目跳过且不占用配额；先追加再判断上限，凑满 ``limit`` 立即停止，
    因此返回值不会超过 ``limit``（与三个 Provider 原先各自的循环语义一致）。
    """
    results: list[SearchResult] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        results.append(mapper(item))
        if len(results) >= limit:
            break
    return results


class SearchProvider(ABC):
    """异步网络搜索后端。"""

    name: str = "abstract"

    @classmethod
    @abstractmethod
    def is_configured(cls) -> bool:
        """本 Provider 所需的凭据或地址齐备时返回 True。"""

    @abstractmethod
    async def search(self, query: str, limit: int) -> list[SearchResult]:
        """执行搜索，返回不超过 ``limit`` 条结果。

        失败时抛 ``SearchProviderError``。
        """

    @classmethod
    def configuration_hint(cls) -> str:
        """未配置时展示给管理员的提示。"""
        return f"搜索服务 {cls.name} 未配置"
