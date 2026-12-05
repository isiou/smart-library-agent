"""基于 SQLAlchemy 的长期记忆存储与辅助函数"""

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

from app.database.models import (
    UserMemoryEntry,
    UserMemoryItem,
    UserPreferenceTag,
    UserReadingPreference,
)
from app.database.session import async_session
from app.utils.datetimes import now_local_naive
from app.utils.sql import escape_like


_mem_logger = logging.getLogger(__name__)


def _namespace_to_str(namespace: tuple[str, ...]) -> str:
    """namespacestr信息"""
    return "/".join(str(part) for part in namespace)


def _namespace_from_str(namespace: str) -> tuple[str, ...]:
    """namespacestr信息"""
    return tuple(part for part in namespace.split("/") if part)


def _user_id_from_namespace(namespace: tuple[str, ...]) -> int | None:
    """用户标识namespace信息"""
    if len(namespace) >= 2 and namespace[0] == "users":
        try:
            return int(namespace[1])
        except (TypeError, ValueError):
            return None
    return None


def _namespace_prefix_filter(column, namespace: str):
    """namespace前缀过滤信息"""
    return or_(
        column == namespace,
        column.like(f"{escape_like(namespace)}/%", escape="\\"),
    )


def _matches_query_filter(value: dict[str, Any] | None, query_filter: dict[str, Any]) -> bool:
    """匹配查询过滤信息"""
    if not isinstance(value, dict):
        return False
    return all(value.get(key) == expected for key, expected in query_filter.items())


class LibraryMemoryStore(BaseStore):
    """承载跨会话长期记忆的 LangGraph Store"""

    async def aput(
        self,
        namespace: tuple[str, ...],
        key: str,
        value: dict[str, Any],
        index: list[list[float]] | None = None,
        *,
        ttl: float | None = None,
    ) -> None:
        """写入或更新一条记忆

        Args:
            namespace: 命名空间
            key: 键名
            value: 值
            index: 索引位置
            ttl: 参数值

        Raises:
            ValueError: 异常情形
        """
        user_id = _user_id_from_namespace(namespace)
        if user_id is None:
            raise ValueError("LibraryMemoryStore namespaces must start with ('users', user_id)")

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
                entry.updated_at = now_local_naive()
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
                entry.updated_at = now_local_naive()
                await session.commit()

    async def aget(self, namespace: tuple[str, ...], key: str) -> Item | None:
        """读取一条记忆

        Args:
            namespace: 参数值
            key: 文本结果

        Returns:
            处理结果
        """
        user_id = _user_id_from_namespace(namespace)
        if user_id is None:
            return None

        ns_str = _namespace_to_str(namespace)
        async with async_session() as session:
            # preferences 命名空间从标签表现算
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
        """从标签表现算偏好条目"""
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
        """删除一条记忆

        Args:
            namespace: 参数值
            key: 文本结果
        """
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
        """按命名空间检索记忆列表

        Args:
            namespace: 参数值
            limit: 整数结果
            offset: 整数结果
            query_filter: 参数值
            query: 查询参数
            kwargs: 参数参数

        Returns:
            处理结果
        """
        user_id = _user_id_from_namespace(namespace)
        ns_str = _namespace_to_str(namespace)
        async with async_session() as session:
            stmt = select(UserMemoryEntry).order_by(UserMemoryEntry.updated_at.desc())
            if user_id is not None:
                stmt = stmt.where(UserMemoryEntry.user_id == user_id)
            if ns_str:
                stmt = stmt.where(_namespace_prefix_filter(UserMemoryEntry.namespace, ns_str))
            if not query_filter:
                stmt = stmt.limit(limit).offset(offset)
            result = await session.execute(stmt)
            entries = result.scalars().all()

            if query_filter:
                _mem_logger.warning(
                    "asearch(namespace=%s) 使用 query_filter，在内存中过滤 %d 条；建议将可过滤字段拆为独立命名空间或列"
                    "Consider storing filterable fields as separate namespaces or columns.",
                    ns_str,
                    len(entries),
                )
                entries = [entry for entry in entries if _matches_query_filter(entry.value, query_filter)][
                    offset : offset + limit
                ]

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
        """未实现的接口，改用异步方法

        Args:
            ops: 参数值

        Raises:
            NotImplementedError: 异常情形
        """
        raise NotImplementedError("Use individual async methods (aput, aget, asearch, etc.)")

    def batch(self, ops: Iterable[Op]) -> list[Result]:
        """未实现的接口，改用异步方法

        Args:
            ops: 参数值

        Raises:
            NotImplementedError: 异常情形
        """
        raise NotImplementedError("Use individual async methods (aput, aget, asearch, etc.)")

    async def alist_namespaces(
        self,
        *,
        prefix: tuple[str, ...] = (),
        suffix: tuple[str, ...] = (),
        max_depth: int | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[tuple[str, ...]]:
        """列出给定前缀下的子命名空间

        Args:
            prefix: 前缀参数
            suffix: 参数值
            max_depth: 参数值
            limit: 整数结果
            offset: 整数结果

        Returns:
            处理结果
        """
        ns_str = _namespace_to_str(prefix)
        async with async_session() as session:
            stmt = select(UserMemoryEntry.namespace.distinct())
            if ns_str:
                stmt = stmt.where(_namespace_prefix_filter(UserMemoryEntry.namespace, ns_str))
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


# 供对话路由管理记忆的辅助函数
async def upsert_preference_tag(user_id: int, tag: str, source: str = "chat", delta: int = 1):
    """自增偏好标签权重

    Args:
        user_id: 用户标识
        tag: 标签
        source: 来源标识
        delta: 增量值
    """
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

        session.add(UserPreferenceTag(user_id=user_id, tag=tag, weight=delta, source=source))
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            # 并发新建同一标签时改为累加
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
    """将用户数据拼成自然语言画像摘要

    Args:
        user_id: 整数结果

    Returns:
        文本结果
    """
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

        # 带权重的偏好标签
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

        # 仅注入启用条目并限制条数与长度
        item_result = await session.execute(
            select(UserMemoryItem)
            .where(UserMemoryItem.user_id == user_id, UserMemoryItem.active.is_(True))
            .order_by(UserMemoryItem.pinned.desc(), UserMemoryItem.updated_at.desc())
            .limit(8)
        )
        items = item_result.scalars().all()
        if items:
            kind_labels = {
                "fact": "事实",
                "preference": "偏好",
                "goal": "目标",
                "dislike": "不喜欢",
            }
            item_parts = []
            for item in items:
                content = (item.content or "").strip().replace("\n", " ")
                if len(content) > 200:
                    content = content[:200].rstrip() + "…"
                label = kind_labels.get(item.kind, item.kind)
                item_parts.append(f"{label}: {item.title}" + (f" — {content}" if content else ""))
            parts.append("自定义记忆: " + "；".join(item_parts))

        pref_result = await session.execute(
            select(UserReadingPreference).where(UserReadingPreference.user_id == user_id)
        )
        pref = pref_result.scalar_one_or_none()
        if pref:
            pref_bits = []
            if pref.favorite_categories:
                pref_bits.append("常用分类: " + "、".join(pref.favorite_categories))
            if pref.favorite_authors:
                pref_bits.append("偏好作者: " + "、".join(pref.favorite_authors))
            if pref.formats:
                pref_bits.append("体裁: " + "、".join(pref.formats))
            if pref.languages:
                pref_bits.append("语言: " + "、".join(pref.languages))
            if pref.notes:
                pref_bits.append("备注: " + pref.notes[:200])
            if pref_bits:
                parts.append("阅读偏好: " + "；".join(pref_bits))

        # 借阅历史的类目分布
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
    """删除用户的全部长期记忆

    Args:
        user_id: 整数结果
    """
    async with async_session() as session:
        await session.execute(delete(UserPreferenceTag).where(UserPreferenceTag.user_id == user_id))
        await session.execute(delete(UserMemoryEntry).where(UserMemoryEntry.user_id == user_id))
        await session.execute(delete(UserMemoryItem).where(UserMemoryItem.user_id == user_id))
        await session.execute(delete(UserReadingPreference).where(UserReadingPreference.user_id == user_id))
        await session.commit()
