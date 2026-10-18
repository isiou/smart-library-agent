"""在线搜索与抓取 Provider 的公共接口，以及请求与结果映射两段共用逻辑。"""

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
    # DeepSeek 等 Provider 返回的补充字段；其余 Provider 留空。
    summary: str = ""
    content: str = ""
    site_name: str = ""

    def render(self) -> str:
        """渲染成适合模型阅读的短文本（摘要级，不含全文）。"""
        lines = [self.title]
        meta = " · ".join(part for part in (self.site_name, self.published) if part)
        if meta:
            lines.append(f"   {meta}")
        if self.summary:
            lines.append(f"   {self.summary}")
        elif self.snippet:
            lines.append(f"   {self.snippet}")
        if self.url:
            lines.append(f"   {self.url}")
        return "\n".join(lines)


class SearchProviderError(RuntimeError):
    """传输层或 Provider 层失败；调用方据此降级为可读提示，不抛原始异常。"""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def _response_error_detail(response: httpx.Response) -> str:
    """从 OpenAI 兼容错误体里提取一条可读原因；取不到时返回空串。"""
    try:
        body = response.json()
    except ValueError:
        return ""
    if not isinstance(body, dict):
        return ""
    error = body.get("error")
    if isinstance(error, dict):
        message = error.get("message")
        if isinstance(message, str) and message.strip():
            return message.strip()
    for key in ("message", "msg", "error_msg"):
        value = body.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


async def request_json(
    url: str,
    *,
    method: str = "POST",
    json_body: dict[str, Any] | None = None,
    params: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = SEARCH_TIMEOUT,
) -> Any:
    """发起一次搜索 / 抓取请求并解析 JSON 响应体。

    四种失败 —— 超时 / 非 2xx 状态码 / 其它传输错误 / 响应体不是 JSON ——
    统一转成 ``SearchProviderError``。HTTP 错误会尽量带上 Provider 返回的
    ``error.message`` 与状态码，便于调用方给出可操作提示。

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
        status = e.response.status_code
        detail = _response_error_detail(e.response)
        message = f"在线搜索出错 (HTTP {status})，请稍后重试"
        if detail:
            message = f"在线搜索出错 (HTTP {status})：{detail}"
        raise SearchProviderError(message, status_code=status) from e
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
    因此返回值不会超过 ``limit``（与各 Provider 原有的循环语义一致）。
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
