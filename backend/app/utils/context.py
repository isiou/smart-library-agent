"""请求级上下文，随 ContextVar 传入 Agent 工具的执行过程。"""

from __future__ import annotations

import contextvars


current_user_id: contextvars.ContextVar[int | None] = contextvars.ContextVar("current_user_id", default=None)


class SourcesCollector:
    """收集单次对话请求的 RAG 引用。

    工具只能向模型返回字符串，没有别的通道把结构化引用（条目 id、标题、分数）
    交回 HTTP 处理器；因此由处理器把一个收集器放进 ContextVar，检索工具往里追加。

    能跨 Agent 任务边界生效的原因：`contextvars` 会被复制进子任务，而副本持有的是
    同一批对象的引用。所以在 Agent 任务里改收集器，创建它的处理器能看到；反过来，
    给 ContextVar 本身重新赋值是看不到的。
    （`current_user_id` 走同一条传播路径，只是方向相反。）
    """

    __slots__ = ("_index_by_key", "_items")

    def __init__(self) -> None:
        self._items: list[dict] = []
        self._index_by_key: dict[tuple, int] = {}

    def add(self, sources: list[dict]) -> list[int]:
        """合并新检索到的引用，去重并分配全局编号。

        返回与入参**一一对应**的最终编号。工具必须用它把自己上下文里的
        `[参考 i]` 改写成全局编号：一轮里 Agent 可能多次检索，而每次检索的局部
        编号都从 1 开始 —— 不改写的话，第二次检索的 `[参考 1]` 会与第一次撞号，
        模型写下的角标会指向错误的来源（前端按全局编号渲染）。
        """
        assigned: list[int] = []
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
            existing = self._index_by_key.get(key)
            if existing is not None:
                assigned.append(existing)
                continue
            item = dict(source)
            item["index"] = len(self._items) + 1
            self._items.append(item)
            self._index_by_key[key] = item["index"]
            assigned.append(item["index"])
        return assigned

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
