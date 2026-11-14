"""请求级上下文，随 ContextVar 传入 Agent 工具的执行过程。"""

from __future__ import annotations

import contextvars


current_user_id: contextvars.ContextVar[int | None] = contextvars.ContextVar("current_user_id", default=None)

# 当前请求角色：None 表示不在对话请求内；管理员工具只在角色显式非 admin 时拒绝。
current_user_role: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "current_user_role", default=None
)

# 请求关联编号：由中间件生成或透传，审计日志与错误编号共用。
request_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)


def get_request_id() -> str | None:
    """返回当前请求的关联编号；不在请求上下文时返回 None。"""
    return request_id.get()


# 本轮是否授权联网：None 表示不在对话请求内，False 是显式关闭，工具必须拒绝外发查询。
web_search_allowed: contextvars.ContextVar[bool | None] = contextvars.ContextVar(
    "web_search_allowed", default=None
)


def web_search_blocked() -> bool:
    """本轮对话明确关闭联网时返回 True。"""
    return web_search_allowed.get() is False


class SourcesCollector:
    """收集单次对话请求的 RAG 引用，由处理器放进 ContextVar、检索工具追加，跨 Agent 任务边界仍可见。"""

    __slots__ = ("_index_by_key", "_items")

    def __init__(self) -> None:
        self._items: list[dict] = []
        self._index_by_key: dict[tuple, int] = {}

    def add(self, sources: list[dict]) -> list[int]:
        """合并新检索到的引用，去重并分配全局编号。

        Args:
            sources: 新检索到的引用列表。

        Returns:
            与入参一一对应的最终编号，工具必须用它改写局部 `[参考 i]`，避免多次检索撞号。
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


#: 单轮对话的卡片组与每组条目上限，书目与非书目卡共用同一上限，避免互相挤占。
_MAX_TOTAL_CARDS = 6
_MAX_ITEMS_PER_CARD = 12


def _card_item_identity(item: dict) -> tuple:
    """书目身份：优先用编号，缺失时退回来源加题名。"""
    source = item.get("source") or ""
    if item.get("book_id") not in (None, ""):
        return (source, "id", str(item["book_id"]))
    if item.get("marc_no"):
        return (source, "marc", str(item["marc_no"]))
    return (source, "title", item.get("title") or "")


def _copy_card_item(item: dict) -> dict:
    """深拷贝单条卡片条目，包括 holdings 列表。"""
    copied = dict(item)
    holdings = copied.get("holdings")
    if isinstance(holdings, list):
        copied["holdings"] = [dict(holding) for holding in holdings]
    return copied


class CardCollector:
    """收集单次对话请求的结构化结果卡片，字段由工具从数据库或 OPAC 读取，同一 (kind, mode) 合并去重。"""

    __slots__ = ("_cards",)

    def __init__(self) -> None:
        self._cards: list[dict] = []

    def add(self, kind: str, mode: str, items: list[dict]) -> None:
        """把书目条目合并进同一 (kind, mode) 的卡片，按书目身份去重。

        Args:
            kind: 卡片类型。
            mode: 展示模式。
            items: 书目条目列表。
        """
        if not items:
            return
        card = next(
            (entry for entry in self._cards if entry["kind"] == kind and entry["mode"] == mode),
            None,
        )
        if card is None:
            if len(self._cards) >= _MAX_TOTAL_CARDS:
                return
            card = {"kind": kind, "mode": mode, "items": []}
            self._cards.append(card)
        seen = {_card_item_identity(item) for item in card["items"]}
        for item in items:
            if len(card["items"]) >= _MAX_ITEMS_PER_CARD:
                break
            identity = _card_item_identity(item)
            if identity in seen:
                continue
            seen.add(identity)
            card["items"].append(item)

    def publish(self, kind: str, mode: str, items: list[dict]) -> bool:
        """发布非书目类卡片，同一 (kind, mode) 只保留第一组。

        Args:
            kind: 卡片类型。
            mode: 展示模式。
            items: 卡片条目列表，字段由各自工具校验。

        Returns:
            是否发布成功，空列表、重复或超限时为 False。
        """
        if not items:
            return False
        if any(card["kind"] == kind and card["mode"] == mode for card in self._cards):
            return False
        if len(self._cards) >= _MAX_TOTAL_CARDS:
            return False
        self._cards.append({"kind": kind, "mode": mode, "items": [dict(item) for item in items]})
        return True

    def append(self, kind: str, mode: str, items: list[dict], *, identity: str = "id") -> bool:
        """向可重复的卡片组追加唯一条目，不存在时创建该组。

        Args:
            kind: 卡片类型。
            mode: 展示模式。
            items: 待追加的条目列表。
            identity: 用于去重的字段名，缺失时退回 `path`。

        Returns:
            是否实际写入了新条目。
        """
        if not items:
            return False
        card = next(
            (entry for entry in self._cards if entry["kind"] == kind and entry["mode"] == mode),
            None,
        )
        if card is None:
            if len(self._cards) >= _MAX_TOTAL_CARDS:
                return False
            card = {"kind": kind, "mode": mode, "items": []}
            self._cards.append(card)
        seen = {str(item.get(identity) or item.get("path") or "") for item in card["items"]}
        changed = False
        for item in items:
            key = str(item.get(identity) or item.get("path") or "")
            if not key or key in seen:
                continue
            if len(card["items"]) >= _MAX_ITEMS_PER_CARD:
                break
            seen.add(key)
            card["items"].append(dict(item))
            changed = True
        return changed

    @property
    def items(self) -> list[dict]:
        """返回副本，避免调用方无意间改到收集器内部状态。"""
        return [
            {
                "kind": card["kind"],
                "mode": card["mode"],
                "items": [_copy_card_item(item) for item in card["items"]],
            }
            for card in self._cards
        ]

    def __len__(self) -> int:
        return sum(len(card["items"]) for card in self._cards)


current_cards: contextvars.ContextVar[CardCollector | None] = contextvars.ContextVar(
    "current_cards", default=None
)


def get_cards_collector() -> CardCollector | None:
    """返回本次请求的卡片收集器；不是对话请求则为 None。"""
    return current_cards.get()
