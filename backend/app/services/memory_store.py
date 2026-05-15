from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Any

from langgraph.store.base import (
    BaseStore,
    Item,
    Op,
    Result,
)
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError

from app.config import escape_like
from app.database.models import UserMemoryEntry, UserPreferenceTag
from app.database.session import async_session

_mem_logger = logging.getLogger(__name__)


def _namespace_to_str(namespace: tuple[str, ...]) -> str:
    return "/".join(str(part) for part in namespace)


def _namespace_from_str(namespace: str) -> tuple[str, ...]:
    return tuple(part for part in namespace.split("/") if part)


def _user_id_from_namespace(namespace: tuple[str, ...]) -> int | None:
    if len(namespace) >= 2 and namespace[0] == "users":
        try:
            return int(namespace[1])
        except (TypeError, ValueError):
            return None
    return None


def _namespace_prefix_filter(column, namespace: str):
    return or_(
        column == namespace,
        column.like(f"{escape_like(namespace)}/%", escape="\\"),
    )


def _matches_query_filter(
    value: dict[str, Any] | None, query_filter: dict[str, Any]
) -> bool:
    if not isinstance(value, dict):
        return False
    return all(value.get(key) == expected for key, expected in query_filter.items())


class LibraryMemoryStore(BaseStore):
    """SQLAlchemy-backed LangGraph Store for cross-session long-term memory.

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
        user_id = _user_id_from_namespace(namespace)
        if user_id is None:
            raise ValueError(
                "LibraryMemoryStore namespaces must start with ('users', user_id)"
            )

        ns_str = _namespace_to_str(namespace)
        async with async_session() as session:
            result = await session.execute(
                select(UserMemoryEntry).where(
                    UserMemoryEntry.user_id == user_id,
                    UserMemoryEntry.namespace == ns_str,
                    UserMemoryEntry.key == key,
                )
            )
            entry = result.scalar_one_or_none()
            if entry is not None:
                entry.value = value
                entry.updated_at = func.now()
                await session.commit()
                return

            session.add(
                UserMemoryEntry(
                    user_id=user_id,
                    namespace=ns_str,
                    key=key,
                    value=value,
                )
            )
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                result = await session.execute(
                    select(UserMemoryEntry).where(
                        UserMemoryEntry.user_id == user_id,
                        UserMemoryEntry.namespace == ns_str,
                        UserMemoryEntry.key == key,
                    )
                )
                entry = result.scalar_one()
                entry.value = value
                entry.updated_at = func.now()
                await session.commit()

    async def aget(self, namespace: tuple[str, ...], key: str) -> Item | None:
        user_id = _user_id_from_namespace(namespace)
        if user_id is None:
            return None

        ns_str = _namespace_to_str(namespace)
        async with async_session() as session:
            # Handle preferences namespace specially — aggregate from tags table
            if len(namespace) >= 3 and namespace[2] == "preferences":
                return await self._aget_preferences(session, user_id, key)

            result = await session.execute(
                select(UserMemoryEntry).where(
                    UserMemoryEntry.user_id == user_id,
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
        result = await session.execute(
            select(UserPreferenceTag).where(UserPreferenceTag.user_id == user_id)
        )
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
        user_id = _user_id_from_namespace(namespace)
        if user_id is None:
            return

        ns_str = _namespace_to_str(namespace)
        async with async_session() as session:
            await session.execute(
                delete(UserMemoryEntry).where(
                    UserMemoryEntry.user_id == user_id,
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
        query_filter: dict[str, Any] | None = None,
        query: str | None = None,
        **kwargs,
    ) -> list[Item]:
        user_id = _user_id_from_namespace(namespace)
        ns_str = _namespace_to_str(namespace)
        async with async_session() as session:
            stmt = select(UserMemoryEntry).order_by(UserMemoryEntry.updated_at.desc())
            if user_id is not None:
                stmt = stmt.where(UserMemoryEntry.user_id == user_id)
            if ns_str:
                stmt = stmt.where(
                    _namespace_prefix_filter(UserMemoryEntry.namespace, ns_str)
                )
            if not query_filter:
                stmt = stmt.limit(limit).offset(offset)
            result = await session.execute(stmt)
            entries = result.scalars().all()

            if query_filter:
                _mem_logger.warning(
                    "query_filter used in asearch(namespace=%s) — filtering %d entries in Python. "
                    "Consider storing filterable fields as separate namespaces or columns.",
                    ns_str,
                    len(entries),
                )
                entries = [
                    entry
                    for entry in entries
                    if _matches_query_filter(entry.value, query_filter)
                ][offset : offset + limit]

            return [
                Item(
                    value=e.value,
                    key=e.key,
                    namespace=_namespace_from_str(e.namespace),
                    created_at=e.created_at,
                    updated_at=e.updated_at,
                )
                for e in entries
            ]

    async def abatch(self, ops: Iterable[Op]) -> list[Result]:
        raise NotImplementedError(
            "Use individual async methods (aput, aget, asearch, etc.)"
        )

    def batch(self, ops: Iterable[Op]) -> list[Result]:
        raise NotImplementedError(
            "Use individual async methods (aput, aget, asearch, etc.)"
        )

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
        ns_str = _namespace_to_str(prefix)
        async with async_session() as session:
            stmt = select(UserMemoryEntry.namespace.distinct())
            if ns_str:
                stmt = stmt.where(
                    _namespace_prefix_filter(UserMemoryEntry.namespace, ns_str)
                )
            result = await session.execute(stmt)
            rows = result.scalars().all()
            seen = set()
            namespaces = []
            for ns in rows:
                ns_parts = _namespace_from_str(ns) if isinstance(ns, str) else ()
                if suffix and ns_parts[-len(suffix) :] != suffix:
                    continue
                if max_depth is not None:
                    ns_parts = ns_parts[: len(prefix) + max_depth]
                if ns_parts not in seen:
                    seen.add(ns_parts)
                    namespaces.append(ns_parts)
            return namespaces[offset : offset + limit]


# Helper functions for chat router to manage memory
async def upsert_preference_tag(
    user_id: int, tag: str, source: str = "chat", delta: int = 1
):
    """Increment a preference tag's weight, or create it."""
    from sqlalchemy.exc import IntegrityError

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
            await session.commit()
            return

        session.add(
            UserPreferenceTag(user_id=user_id, tag=tag, weight=delta, source=source)
        )
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            # Another request created the same tag concurrently — update instead
            async with async_session() as retry_session:
                retry_result = await retry_session.execute(
                    select(UserPreferenceTag).where(
                        UserPreferenceTag.user_id == user_id,
                        UserPreferenceTag.tag == tag,
                    )
                )
                retry_existing = retry_result.scalar_one_or_none()
                if retry_existing:
                    retry_existing.weight += delta
                    await retry_session.commit()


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
        await session.execute(
            delete(UserPreferenceTag).where(UserPreferenceTag.user_id == user_id)
        )
        await session.execute(
            delete(UserMemoryEntry).where(UserMemoryEntry.user_id == user_id)
        )
        await session.commit()
