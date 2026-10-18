"""请求级上下文，随 ContextVar 传入 Agent 工具的执行过程。"""

from __future__ import annotations

import contextvars


current_user_id: contextvars.ContextVar[int | None] = contextvars.ContextVar("current_user_id", default=None)


class SourcesCollector:
    """收集单次对话请求的 RAG 引用。

    工具只能向模型返回字符串，没有别的通道把结构化引用（条目 id、标题、分数）
    交回 HTTP 处理器；因此由处理器把一个收集器放进 ContextVar，检索工具往里追加。

    为什么能跨 Agent 的任务边界生效：``contextvars`` 会被**复制**进子任务，而副本
    持有的是同一批对象的**引用**。所以在 Agent 任务里改收集器，创建它的处理器能看到；
    反过来，给 ContextVar 本身重新赋值是看不到的。
    （``current_user_id`` 走同一条传播路径，只是方向相反。）
    """

    __slots__ = ("_items", "_seen")

    def __init__(self) -> None:
        self._items: list[dict] = []
        self._seen: set[tuple] = set()

    def add(self, sources: list[dict]) -> None:
        """合并新检索到的引用，去重并重新编号。

        一轮里 Agent 可能多次调用检索工具，而用户应该只看到一份编号连续的清单。
        """
        for source in sources:
            if source.get("collection") == "web":
                # 网络来源按 URL 去重：同一页面的搜索结果与抓取结果标题可能不同。
                key = ("web", source.get("source_url") or source.get("title"))
            else:
                key = (
                    source.get("collection"),
                    source.get("entry_id"),
                    source.get("source"),
                    source.get("category"),
                    source.get("title"),
                )
            if key in self._seen:
                continue
            self._seen.add(key)
            item = dict(source)
            item["index"] = len(self._items) + 1
            self._items.append(item)

    @property
    def items(self) -> list[dict]:
        """返回副本，避免调用方无意间改到收集器内部状态。"""
        return [dict(item) for item in self._items]

    def __len__(self) -> int:
        return len(self._items)


current_sources: contextvars.ContextVar[SourcesCollector | None] = contextvars.ContextVar(
    "current_sources", default=None
)


def get_sources_collector() -> SourcesCollector | None:
    """返回本次请求的收集器；不是对话请求则为 None。"""
    return current_sources.get()
