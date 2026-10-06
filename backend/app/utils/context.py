"""Per-request context propagated into agent tool execution."""

from __future__ import annotations

import contextvars


current_user_id: contextvars.ContextVar[int | None] = contextvars.ContextVar("current_user_id", default=None)


class SourcesCollector:
    """Collects RAG citations for one chat request.

    Tools can only return a string to the model, so there is no channel to hand
    structured citations (entry id, title, score) back to the HTTP handler from
    inside a tool. Instead the handler puts a collector in a ContextVar and the
    retrieval tool appends to it.

    Why this works across the agent's task boundaries: ``contextvars`` are copied
    into child tasks, and the copy holds *references* to the same objects. So
    mutating the collector from inside the agent's task is visible to the handler
    that created it — even though reassigning the ContextVar itself would not be.
    (``current_user_id`` relies on the same propagation, in the other direction.)
    """

    __slots__ = ("_items", "_seen")

    def __init__(self) -> None:
        self._items: list[dict] = []
        self._seen: set[tuple] = set()

    def add(self, sources: list[dict]) -> None:
        """Merge newly retrieved citations, de-duplicating and renumbering.

        The agent may call the retrieval tool more than once in one turn; the
        user should see one clean, consistently numbered list.
        """
        for source in sources:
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
        """A copy, so callers cannot mutate the collector's state by accident."""
        return [dict(item) for item in self._items]

    def __len__(self) -> int:
        return len(self._items)


current_sources: contextvars.ContextVar[SourcesCollector | None] = contextvars.ContextVar(
    "current_sources", default=None
)


def get_sources_collector() -> SourcesCollector | None:
    """Return the active collector, if this request created one."""
    return current_sources.get()
