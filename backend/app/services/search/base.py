"""Search provider interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(slots=True)
class SearchResult:
    """A single web search hit, provider-agnostic."""

    title: str
    url: str
    snippet: str = ""
    published: str = ""

    def render(self) -> str:
        """Format for the LLM as one numbered-ish block."""
        lines = [self.title]
        if self.snippet:
            lines.append(f"   {self.snippet}")
        if self.url:
            lines.append(f"   {self.url}")
        return "\n".join(lines)


class SearchProviderError(RuntimeError):
    """Raised for transport/provider failures so callers can degrade gracefully."""


class SearchProvider(ABC):
    """Async web-search backend."""

    name: str = "abstract"

    @classmethod
    @abstractmethod
    def is_configured(cls) -> bool:
        """True when the credentials/URLs this provider needs are present."""

    @abstractmethod
    async def search(self, query: str, limit: int) -> list[SearchResult]:
        """Run a web search and return up to ``limit`` results.

        Raises ``SearchProviderError`` on failure.
        """

    @classmethod
    def configuration_hint(cls) -> str:
        """Message shown to the admin when this provider is not configured."""
        return f"搜索服务 {cls.name} 未配置"
