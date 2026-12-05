"""自定义长期记忆与阅读偏好：CRUD、越权隔离、校验与上下文注入"""

from __future__ import annotations

import asyncio
import sys
import uuid

from sqlalchemy import delete, func, select

from app.database.models import (
    User,
    UserMemoryEntry,
    UserMemoryItem,
    UserPreferenceTag,
    UserReadingPreference,
)
from app.database.session import async_session


def _run_async(coro):
    """运行async信息"""
    kwargs = {"loop_factory": asyncio.SelectorEventLoop} if sys.platform == "win32" else {}
    return asyncio.run(coro, **kwargs)


def _cleanup_items(client, headers, ids: list[int]) -> None:
    """cleanup条目信息"""
    for item_id in ids:
        client.delete(f"/api/v1/memory/items/{item_id}", headers=headers)


def test_memory_item_crud_and_ownership(client, student, admin):
    """测试记忆条目crudownership信息

    Args:
        client: 客户端参数
        student: 学生参数
        admin: 管理员参数
    """
    created = client.post(
        "/api/v1/memory/items",
        json={
            "kind": "preference",
            "title": "偏爱的科幻主题",
            "content": "喜欢硬科幻与宇宙社会学",
            "tags": ["科幻", "刘慈欣", "科幻"],
            "pinned": True,
        },
        headers=student,
    )
    assert created.status_code == 201, created.text
    item = created.json()
    item_id = item["id"]
    try:
        assert item["tags"] == ["科幻", "刘慈欣"]
        listed = client.get("/api/v1/memory/items", headers=student).json()
        assert any(row["id"] == item_id for row in listed)

        updated = client.patch(
            f"/api/v1/memory/items/{item_id}",
            json={"active": False, "title": "暂不推荐的科幻主题"},
            headers=student,
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["active"] is False
        assert updated.json()["title"] == "暂不推荐的科幻主题"

        # 非本人条目按不存在处理，列表也不应泄露
        admin_list = client.get("/api/v1/memory/items", headers=admin).json()
        assert all(row["id"] != item_id for row in admin_list)
        assert (
            client.patch(f"/api/v1/memory/items/{item_id}", json={"title": "x"}, headers=admin).status_code
            == 404
        )
        assert client.delete(f"/api/v1/memory/items/{item_id}", headers=admin).status_code == 404

        assert client.delete(f"/api/v1/memory/items/{item_id}", headers=student).status_code == 200
        item_id = 0
    finally:
        if item_id:
            _cleanup_items(client, student, [item_id])


def test_memory_item_validation(client, student):
    """测试记忆条目validation信息

    Args:
        client: 客户端参数
        student: 学生参数
    """
    assert client.post("/api/v1/memory/items", json={"title": "   "}, headers=student).status_code == 422
    assert (
        client.post(
            "/api/v1/memory/items",
            json={"kind": "unknown", "title": "标题"},
            headers=student,
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/memory/items",
            json={"title": "标题", "tags": [f"t{i}" for i in range(11)]},
            headers=student,
        ).status_code
        == 422
    )


def test_reading_preferences_roundtrip(client, student):
    """测试阅读preferencesroundtrip信息

    Args:
        client: 客户端参数
        student: 学生参数
    """
    original = client.get("/api/v1/memory/preferences", headers=student).json()
    try:
        payload = {
            "favorite_categories": ["I247.55", "TP311.5", "I247.55"],
            "favorite_authors": ["刘慈欣"],
            "formats": ["纸质", "电子"],
            "languages": ["中文"],
            "notes": "  偏好长篇  ",
        }
        saved = client.put("/api/v1/memory/preferences", json=payload, headers=student)
        assert saved.status_code == 200, saved.text
        body = saved.json()
        assert body["favorite_categories"] == ["I247.55", "TP311.5"]
        assert body["notes"] == "偏好长篇"

        fetched = client.get("/api/v1/memory/preferences", headers=student).json()
        assert fetched["favorite_authors"] == ["刘慈欣"]
        assert fetched["formats"] == ["纸质", "电子"]
    finally:
        client.put(
            "/api/v1/memory/preferences",
            json={
                "favorite_categories": original.get("favorite_categories", []),
                "favorite_authors": original.get("favorite_authors", []),
                "formats": original.get("formats", []),
                "languages": original.get("languages", []),
                "notes": original.get("notes", ""),
            },
            headers=student,
        )


def test_profile_text_and_reset_for_dedicated_user():
    """测试资料文本重置dedicated用户信息

    Returns:
        处理结果
    """
    from app.services.memory_store import get_user_profile_text, reset_user_memory

    async def create_user() -> int:
        """创建用户信息"""
        async with async_session() as session:
            user = User(
                username=f"memory_test_{uuid.uuid4().hex[:8]}",
                password_hash="not-used",
                role="student",
            )
            session.add(user)
            await session.commit()
            await session.refresh(user)
            return user.id

    async def assert_reset(user_id: int) -> None:
        """assert重置信息

        Args:
            user_id: 整数结果
        """
        async with async_session() as session:
            for model in (
                UserMemoryItem,
                UserReadingPreference,
                UserPreferenceTag,
                UserMemoryEntry,
            ):
                count = await session.scalar(
                    select(func.count()).select_from(model).where(model.user_id == user_id)
                )
                assert count == 0

    async def cleanup(user_id: int) -> None:
        """cleanup信息"""
        async with async_session() as session:
            for model in (
                UserMemoryItem,
                UserReadingPreference,
                UserPreferenceTag,
                UserMemoryEntry,
            ):
                await session.execute(delete(model).where(model.user_id == user_id))
            await session.execute(delete(User).where(User.id == user_id))
            await session.commit()

    user_id = _run_async(create_user())
    try:

        async def seed() -> None:
            """播种信息"""
            async with async_session() as session:
                session.add_all(
                    [
                        UserMemoryItem(
                            user_id=user_id,
                            kind="fact",
                            title="在做毕业设计",
                            content="方向是数字人文",
                            tags=["毕业设计"],
                            active=True,
                        ),
                        UserMemoryItem(
                            user_id=user_id,
                            kind="goal",
                            title="停用的目标",
                            content="不应注入",
                            tags=[],
                            active=False,
                        ),
                        UserReadingPreference(
                            user_id=user_id,
                            favorite_categories=["I247.55"],
                            favorite_authors=["刘慈欣"],
                            formats=["纸质"],
                            languages=["中文"],
                            notes="偏好长篇",
                        ),
                    ]
                )
                await session.commit()

        _run_async(seed())
        text = _run_async(get_user_profile_text(user_id))
        assert "在做毕业设计" in text
        assert "数字人文" in text
        assert "停用的目标" not in text
        assert "阅读偏好" in text
        assert "刘慈欣" in text

        _run_async(reset_user_memory(user_id))
        _run_async(assert_reset(user_id))
    finally:
        _run_async(cleanup(user_id))
