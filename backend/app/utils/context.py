"""请求级上下文，随 ContextVar 传入 Agent 工具的执行过程。"""

from __future__ import annotations

import contextvars


current_user_id: contextvars.ContextVar[int | None] = contextvars.ContextVar("current_user_id", default=None)

# 当前请求的角色。None 表示不在对话请求内（脚本/测试直接调用工具），
# 管理员工具只在角色显式非 admin 时拒绝，保持既有直接调用可用。
current_user_role: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "current_user_role", default=None
)

# 请求关联编号：由中间件生成或透传，审计日志与错误编号共用。
request_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)


def get_request_id() -> str | None:
    """返回当前请求的关联编号；不在请求上下文时返回 None。"""
    return request_id.get()


# 本轮是否授权联网：None 表示不在对话请求内（工具可被脚本/测试直接调用），
# False 是显式关闭，工具必须拒绝外发查询。
web_search_allowed: contextvars.ContextVar[bool | None] = contextvars.ContextVar(
    "web_search_allowed", default=None
)


def web_search_blocked() -> bool:
    """本轮对话明确关闭联网时返回 True。"""
    return web_search_allowed.get() is False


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


#: 单轮对话最多保留的卡片组与每组条目数，防止工具被反复调用时无限增长。
_MAX_CARDS = 4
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
    copied = dict(item)
    holdings = copied.get("holdings")
    if isinstance(holdings, list):
        copied["holdings"] = [dict(holding) for holding in holdings]
    return copied


class CardCollector:
    """收集单次对话请求的结构化结果卡片。

    工具只能向模型返回字符串，书目与馆藏位置等确定性数据需要另一条通道交给前端
    渲染。卡片字段全部由工具从数据库或 OPAC 读取，模型不参与填写。

    同一 `(kind, mode)` 的多次工具调用合并成一张卡片并按书目身份去重：模型为不同
    关键词连续调用 `recommend_books` 时，用户不该看到两组重复的书。
    """

    __slots__ = ("_cards",)

    def __init__(self) -> None:
        self._cards: list[dict] = []

    def add(self, kind: str, mode: str, items: list[dict]) -> None:
        if not items:
            return
        card = next(
            (entry for entry in self._cards if entry["kind"] == kind and entry["mode"] == mode),
            None,
        )
        if card is None:
            if len(self._cards) >= _MAX_CARDS:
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
        """发布非书目类卡片；同一 (kind, mode) 只保留第一组。

        表单与网页图片的字段由各自工具校验，不能复用书目按 title/id 去重的逻辑。
        """
        if not items:
            return False
        if any(card["kind"] == kind and card["mode"] == mode for card in self._cards):
            return False
        if len(self._cards) >= _MAX_TOTAL_CARDS:
            return False
        self._cards.append({"kind": kind, "mode": mode, "items": [dict(item) for item in items]})
        return True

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
