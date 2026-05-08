from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from langgraph.store.base import (
    BaseStore,
    GetOp,
    Item,
    ListNamespacesOp,
    Op,
    PutOp,
    Result,
    SearchOp,
)
from sqlalchemy import delete, func, insert, select

from app.database.models import UserMemoryEntry, UserPreferenceTag
from app.database.sqlite import async_session


class LibraryMemoryStore(BaseStore):
    """SQLite-backed LangGraph Store for cross-session long-term memory.

    Namespace convention:
      ("users", "{user_id}", "profile")      -> user profile summary
      ("users", "{user_id}", "preferences")  -> preference tags with weights
      ("users", "{user_id}", "borrowing")    -> borrowing history summary
      ("users", "{user_id}", "interests")    -> extracted interests from chat
      ("users", "{user_id}", "context")      -> user-saved persistent context
    """

    async def aput(
        self,
        namespace: tuple[str, ...],
        key: str,
        value: dict[str, Any],
        index: list[list[float]] | None = None,
        *,
        ttl: float | None = None,
    ) -> None:
        ns_str = "\x00".join(namespace)
        async with async_session() as session:
            stmt = (
                insert(UserMemoryEntry)
                .values(
                    user_id=int(namespace[1]),
                    namespace=ns_str,
                    key=key,
                    value=value,
                )
                .on_conflict_do_update(
                    index_elements=["user_id", "namespace", "key"],
                    set_={"value": value, "updated_at": func.now()},
                )
            )
            await session.execute(stmt)
            await session.commit()

    async def aget(self, namespace: tuple[str, ...], key: str) -> Item | None:
        ns_str = "\x00".join(namespace)
        async with async_session() as session:
            # Handle preferences namespace specially — aggregate from tags table
            if len(namespace) >= 3 and namespace[2] == "preferences":
                return await self._aget_preferences(session, int(namespace[1]), key)

            result = await session.execute(
                select(UserMemoryEntry).where(
                    UserMemoryEntry.user_id == int(namespace[1]),
                    UserMemoryEntry.namespace == ns_str,
                    UserMemoryEntry.key == key,
                )
            )
            entry = result.scalar_one_or_none()
            if entry is None:
                return None
            return Item(
                value=entry.value,
                key=entry.key,
                namespace=namespace,
                created_at=entry.created_at,
                updated_at=entry.updated_at,
            )

    async def _aget_preferences(self, session, user_id: int, key: str) -> Item | None:
        result = await session.execute(select(UserPreferenceTag).where(UserPreferenceTag.user_id == user_id))
        tags = result.scalars().all()
        if not tags:
            return None
        tags_data = {t.tag: {"weight": t.weight, "source": t.source} for t in tags}
        return Item(
            value={"tags": tags_data, "key": key},
            key=key,
            namespace=("users", str(user_id), "preferences"),
        )

    async def adelete(self, namespace: tuple[str, ...], key: str) -> None:
        ns_str = "\x00".join(namespace)
        async with async_session() as session:
            await session.execute(
                delete(UserMemoryEntry).where(
                    UserMemoryEntry.user_id == int(namespace[1]),
                    UserMemoryEntry.namespace == ns_str,
                    UserMemoryEntry.key == key,
                )
            )
            await session.commit()

    async def asearch(
        self,
        namespace: tuple[str, ...],
        *,
        limit: int = 100,
        offset: int = 0,
        filter: dict[str, Any] | None = None,
        query: str | None = None,
        **kwargs,
    ) -> list[Item]:
        ns_str = "\x00".join(namespace)
        async with async_session() as session:
            stmt = (
                select(UserMemoryEntry)
                .where(
                    UserMemoryEntry.user_id == int(namespace[1]),
                    UserMemoryEntry.namespace.like(f"{ns_str}%"),
                )
                .order_by(UserMemoryEntry.updated_at.desc())
                .limit(limit)
                .offset(offset)
            )
            if filter:
                for k, v in filter.items():
                    stmt = stmt.where(UserMemoryEntry.value.contains({k: v}))
            result = await session.execute(stmt)
            entries = result.scalars().all()
            return [
                Item(
                    value=e.value,
                    key=e.key,
                    namespace=tuple(e.namespace.split("\x00")),
                    created_at=e.created_at,
                    updated_at=e.updated_at,
                )
                for e in entries
            ]

    async def abatch(self, ops: Iterable[Op]) -> list[Result]:
        results: list[Result] = []
        for op in ops:
            if isinstance(op, PutOp):
                if op["value"] is None:
                    await self.adelete(op["namespace"], op["key"])
                    results.append(None)
                else:
                    await self.aput(
                        op["namespace"],
                        op["key"],
                        op["value"],
                        index=op.get("index"),
                        ttl=op.get("ttl"),
                    )
                    results.append(None)
            elif isinstance(op, GetOp):
                item = await self.aget(op["namespace"], op["key"])
                results.append(item)
            elif isinstance(op, SearchOp):
                items = await self.asearch(
                    op["namespace_prefix"],
                    limit=op.get("limit", 100),
                    offset=op.get("offset", 0),
                    filter=op.get("filter"),
                    query=op.get("query"),
                )
                results.append(items)
            elif isinstance(op, ListNamespacesOp):
                # match_conditions is a list of (key, value) filters
                # For simple prefix-only listing, extract from match_conditions or
                # default to empty prefix. max_depth, limit, offset from op.
                prefix: tuple[str, ...] = ()
                match_conditions = op.get("match_conditions", [])
                if match_conditions:
                    for cond in match_conditions:
                        if isinstance(cond, dict) and cond.get("key") == "namespace_prefix":
                            prefix = cond.get("value", ())
                            break
                items = await self.alist_namespaces(
                    prefix=prefix,
                    max_depth=op.get("max_depth"),
                    limit=op.get("limit", 100),
                    offset=op.get("offset", 0),
                )
                results.append(items)
            else:
                results.append(None)
        return results

    def batch(self, ops: Iterable[Op]) -> list[Result]:
        """Synchronous batch — always runs in a dedicated thread+loop to avoid deadlock."""
        import asyncio
        import concurrent.futures
        from threading import Thread

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.abatch(ops))

        # We're on the event loop thread — run abatch in a separate thread with
        # its own event loop to avoid blocking this loop.
        future: concurrent.futures.Future[list[Result]] = concurrent.futures.Future()

        def _run_in_thread():
            try:
                result = asyncio.run(self.abatch(ops))
                future.set_result(result)
            except Exception as exc:
                future.set_exception(exc)

        Thread(target=_run_in_thread, daemon=True).start()
        return future.result(timeout=30)

    async def alist_namespaces(
        self,
        *,
        prefix: tuple[str, ...] = (),
        suffix: tuple[str, ...] = (),
        max_depth: int | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[tuple[str, ...]]:
        """List child namespaces under a given prefix."""
        ns_str = "\x00".join(prefix) + "\x00" if prefix else ""
        async with async_session() as session:
            result = await session.execute(
                select(UserMemoryEntry.namespace.distinct())
                .where(UserMemoryEntry.namespace.like(f"{ns_str}%"))
                .limit(limit)
                .offset(offset)
            )
            rows = result.scalars().all()
            seen = set()
            namespaces = []
            for ns in rows:
                ns_parts = tuple(ns.split("\x00")) if isinstance(ns, str) else ()
                if ns_parts not in seen:
                    seen.add(ns_parts)
                    namespaces.append(ns_parts)
            return namespaces

    # Synchronous stubs (not used, but required by BaseStore ABC)
    def put(self, namespace, key, value):
        raise NotImplementedError("Use async aput")

    def get(self, namespace, key):
        raise NotImplementedError("Use async aget")

    def delete(self, namespace, key):
        raise NotImplementedError("Use async adelete")

    def search(self, namespace, *, limit=100, offset=0, **kwargs):
        raise NotImplementedError("Use async asearch")


# Helper functions for chat router to manage memory
async def upsert_preference_tag(user_id: int, tag: str, source: str = "chat", delta: int = 1):
    """Increment a preference tag's weight, or create it."""
    async with async_session() as session:
        result = await session.execute(
            select(UserPreferenceTag).where(
                UserPreferenceTag.user_id == user_id,
                UserPreferenceTag.tag == tag,
            )
        )
        existing = result.scalar_one_or_none()
        if existing:
            existing.weight += delta
        else:
            session.add(UserPreferenceTag(user_id=user_id, tag=tag, weight=1, source=source))
        await session.commit()


async def get_user_profile_text(user_id: int) -> str:
    """Build a natural-language profile summary string from user data."""
    from app.database.models import Book, BorrowingRecord, User

    async with async_session() as session:
        user_result = await session.execute(select(User).where(User.id == user_id))
        user = user_result.scalar_one_or_none()
        if not user:
            return ""

        parts = []
        if user.department:
            parts.append(f"院系: {user.department}")
        if user.major:
            parts.append(f"专业: {user.major}")
        if user.grade:
            parts.append(f"年级: {user.grade}")

        prefs = user.preferences or {}
        interests = prefs.get("interests", [])
        if interests:
            parts.append(f"兴趣: {', '.join(interests)}")

        # Preference tags with weights
        tag_result = await session.execute(
            select(UserPreferenceTag)
            .where(UserPreferenceTag.user_id == user_id)
            .order_by(UserPreferenceTag.weight.desc())
            .limit(10)
        )
        tags = tag_result.scalars().all()
        if tags:
            tag_str = ", ".join(f"{t.tag}" for t in tags)
            parts.append(f"偏好标签: {tag_str}")

        # Borrowing history categories
        borrow_result = await session.execute(
            select(Book.category, func.count(Book.id).label("cnt"))
            .join(BorrowingRecord, BorrowingRecord.book_id == Book.id)
            .where(BorrowingRecord.user_id == user_id)
            .group_by(Book.category)
            .order_by(func.count(Book.id).desc())
            .limit(5)
        )
        cat_rows = borrow_result.all()
        if cat_rows:
            parts.append(f"借阅类别: {', '.join(row[0] for row in cat_rows)}")

        return "\n".join(f"- {p}" for p in parts)


async def reset_user_memory(user_id: int):
    """Delete all long-term memory for a user."""
    async with async_session() as session:
        await session.execute(delete(UserPreferenceTag).where(UserPreferenceTag.user_id == user_id))
        await session.execute(delete(UserMemoryEntry).where(UserMemoryEntry.user_id == user_id))
        await session.commit()
