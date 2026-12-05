"""请求级来源引用与结构化结果卡片收集器"""

from __future__ import annotations

import contextvars


class SourcesCollector:
    """收集并全局编号单轮对话的 RAG 与网页参考来源"""

    __slots__ = ("_index_by_key", "_items")

    def __init__(self) -> None:
        """初始化信息"""
        self._items: list[dict] = []
        self._index_by_key: dict[tuple, int] = {}

    def add(self, sources: list[dict]) -> list[int]:
        """去重追加引用来源并返回全局编号列表

        Args:
            sources: 待追加的来源字典列表

        Returns:
            与输入顺序一一对应的全局引用编号列表
        """
        assigned: list[int] = []
        for source in sources:
            if source.get("collection") == "web":
                # 网页来源按 URL 去重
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
        """返回引用条目浅拷贝列表

        Returns:
            处理结果
        """
        return [dict(item) for item in self._items]

    def __len__(self) -> int:
        """len信息"""
        return len(self._items)


current_sources: contextvars.ContextVar[SourcesCollector | None] = contextvars.ContextVar(
    "current_sources", default=None
)


def get_sources_collector() -> SourcesCollector | None:
    """获取当前请求上下文的来源收集器

    Returns:
        处理结果
    """
    return current_sources.get()


# 单轮对话卡片组数与单组条目上限
_MAX_TOTAL_CARDS = 6
_MAX_ITEMS_PER_CARD = 12


def _card_item_identity(item: dict) -> tuple:
    """生成书目卡片条目的去重键"""
    source = item.get("source") or ""
    if item.get("book_id") not in (None, ""):
        return (source, "id", str(item["book_id"]))
    if item.get("marc_no"):
        return (source, "marc", str(item["marc_no"]))
    return (source, "title", item.get("title") or "")


def _copy_card_item(item: dict) -> dict:
    """拷贝单条卡片条目及其嵌套 holdings 列表"""
    copied = dict(item)
    holdings = copied.get("holdings")
    if isinstance(holdings, list):
        copied["holdings"] = [dict(holding) for holding in holdings]
    return copied


class CardCollector:
    """收集并去重单轮对话的结构化结果卡片"""

    __slots__ = ("_cards",)

    def __init__(self) -> None:
        """初始化信息"""
        self._cards: list[dict] = []

    def _get_or_create_card(self, kind: str, mode: str) -> dict | None:
        """获取或新建指定 (kind, mode) 的卡片组"""
        card = next(
            (entry for entry in self._cards if entry["kind"] == kind and entry["mode"] == mode),
            None,
        )
        if card is None:
            if len(self._cards) >= _MAX_TOTAL_CARDS:
                return None
            card = {"kind": kind, "mode": mode, "items": []}
            self._cards.append(card)
        return card

    def add(self, kind: str, mode: str, items: list[dict]) -> None:
        """按书目身份去重并追加条目到卡片组

        Args:
            kind: 卡片类型
            mode: 展示模式
            items: 书目条目列表
        """
        if not items:
            return
        card = self._get_or_create_card(kind, mode)
        if card is None:
            return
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
        """发布独占型结果卡片组（同类型仅保留首次发布）

        Args:
            kind: 卡片类型
            mode: 展示模式
            items: 卡片条目列表

        Returns:
            发布是否成功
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
        """向指定卡片组去重追加条目

        Args:
            kind: 卡片类型
            mode: 展示模式
            items: 待追加条目列表
            identity: 去重字段名（缺失时回退 path）

        Returns:
            是否有新条目写入
        """
        if not items:
            return False
        card = self._get_or_create_card(kind, mode)
        if card is None:
            return False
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
        """返回所有卡片组的深拷贝列表

        Returns:
            处理结果
        """
        return [
            {
                "kind": card["kind"],
                "mode": card["mode"],
                "items": [_copy_card_item(item) for item in card["items"]],
            }
            for card in self._cards
        ]

    def __len__(self) -> int:
        """len信息"""
        return sum(len(card["items"]) for card in self._cards)


current_cards: contextvars.ContextVar[CardCollector | None] = contextvars.ContextVar(
    "current_cards", default=None
)


def get_cards_collector() -> CardCollector | None:
    """获取当前请求上下文的卡片收集器

    Returns:
        处理结果
    """
    return current_cards.get()
