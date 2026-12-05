"""特藏归档 / 恢复：管理端可见，公开检索仍被过滤"""

from __future__ import annotations

import pytest

from app.routers import special_collection as special_router


def _headers(client, user: str) -> dict:
    """请求头信息"""
    response = client.post("/api/v1/auth/login", data={"username": user, "password": "123456"})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def offline_index(monkeypatch):
    """offline索引信息"""
    monkeypatch.setattr(special_router.scs, "index_item", lambda item: 0)


def test_archive_status_controls_visibility_and_can_be_restored(client, offline_index):
    """测试archive状态controlsvisibility判断berestored信息

    Args:
        client: 客户端参数
        offline_index: 参数值
    """
    admin = _headers(client, "admin")
    student = _headers(client, "student1")
    created = client.post(
        "/api/v1/special-collections",
        json={"title": "归档契约测试", "collection_type": "other", "content": "正文"},
        headers=admin,
    )
    assert created.status_code == 201, created.text
    item_id = created.json()["id"]
    try:
        archived = client.patch(
            f"/api/v1/special-collections/{item_id}/status",
            json={"status": "archived", "reason": "测试归档"},
            headers=admin,
        )
        assert archived.status_code == 200, archived.text
        assert archived.json()["status"] == "archived"
        assert archived.json()["archive_reason"] == "测试归档"
        assert archived.json()["archived_at"]

        admin_archived = client.get(
            "/api/v1/special-collections/search",
            params={"status": "archived", "q": "归档契约"},
            headers=admin,
        )
        assert any(row["id"] == item_id for row in admin_archived.json()["items"])

        admin_active = client.get(
            "/api/v1/special-collections/search",
            params={"q": "归档契约"},
            headers=admin,
        )
        assert all(row["id"] != item_id for row in admin_active.json()["items"])

        student_archived = client.get(
            "/api/v1/special-collections/search",
            params={"status": "archived", "q": "归档契约"},
            headers=student,
        )
        assert all(row["id"] != item_id for row in student_archived.json()["items"])

        restored = client.patch(
            f"/api/v1/special-collections/{item_id}/status",
            json={"status": "completed"},
            headers=admin,
        )
        assert restored.status_code == 200, restored.text
        assert restored.json()["status"] == "completed"
        assert restored.json()["archived_at"] is None
        assert restored.json()["archive_reason"] is None
    finally:
        client.delete(f"/api/v1/special-collections/{item_id}", headers=admin)


def test_archived_item_metadata_is_hidden_and_delete_is_guarded(client, offline_index):
    """归档条目的详情不对外；删除被已发布展览引用时必须 409"""
    import asyncio
    import sys

    from sqlalchemy import delete

    from app.database.models import Exhibition, ExhibitionStop, SpecialCollectionItem
    from app.database.session import async_session

    def _run(coro):
        """运行信息"""
        kwargs = {"loop_factory": asyncio.SelectorEventLoop} if sys.platform == "win32" else {}
        return asyncio.run(coro, **kwargs)

    admin = _headers(client, "admin")
    created = client.post(
        "/api/v1/special-collections",
        json={
            "title": "归档展览一致性",
            "collection_type": "other",
            "creator": "测试作者",
            "description": "测试提要",
            "content": "正文",
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    item_id = created.json()["id"]

    async def _insert_exhibition() -> int:
        """插入展览信息

        Returns:
            整数结果
        """
        async with async_session() as session:
            exhibition = Exhibition(title="归档展览测试", status="published", theme="归档")
            session.add(exhibition)
            await session.flush()
            session.add(
                ExhibitionStop(
                    exhibition_id=exhibition.id,
                    item_id=item_id,
                    order_index=0,
                    title="展项标题",
                    caption="展项说明",
                )
            )
            await session.commit()
            return exhibition.id

    async def _set_status(exhibition_id: int, status: str) -> None:
        """设置状态"""
        async with async_session() as session:
            row = await session.get(Exhibition, exhibition_id)
            row.status = status
            await session.commit()

    async def _cleanup(exhibition_id: int) -> None:
        """cleanup信息"""
        async with async_session() as session:
            await session.execute(delete(ExhibitionStop).where(ExhibitionStop.exhibition_id == exhibition_id))
            await session.execute(delete(Exhibition).where(Exhibition.id == exhibition_id))
            await session.execute(delete(SpecialCollectionItem).where(SpecialCollectionItem.id == item_id))
            await session.commit()

    exhibition_id = _run(_insert_exhibition())
    try:
        archived = client.patch(
            f"/api/v1/special-collections/{item_id}/status",
            json={"status": "archived", "reason": "测试归档"},
            headers=admin,
        )
        assert archived.status_code == 200, archived.text

        detail = client.get(f"/api/v1/special-collections/exhibitions/{exhibition_id}")
        assert detail.status_code == 200, detail.text
        stop = detail.json()["stops"][0]
        assert stop["item_id"] == item_id
        assert stop["item_title"] is None
        assert stop["creator"] is None
        assert stop["description"] is None
        assert stop["source_url"] is None
        # 展项自己的策展语料仍然展示
        assert stop["title"] == "展项标题"
        assert stop["caption"] == "展项说明"

        blocked = client.delete(f"/api/v1/special-collections/{item_id}", headers=admin)
        assert blocked.status_code == 409, blocked.text
        assert "展览" in blocked.json()["detail"]

        assert _run(_set_status(exhibition_id, "draft")) is None
        deleted = client.delete(f"/api/v1/special-collections/{item_id}", headers=admin)
        assert deleted.status_code == 200, deleted.text
    finally:
        _run(_cleanup(exhibition_id))


def test_special_item_writes_are_audited(client, offline_index, caplog):
    """SE-01：条目创建 / 更新 / 归档 / 恢复 / 删除成功路径各记一条审计，只记主键不记正文"""
    import logging

    caplog.set_level(logging.INFO, logger="app.audit")
    admin = _headers(client, "admin")
    created = client.post(
        "/api/v1/special-collections",
        json={
            "title": "审计测试条目",
            "collection_type": "other",
            "content": "审计正文",
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    item_id = created.json()["id"]
    try:
        updated = client.put(
            f"/api/v1/special-collections/{item_id}",
            json={"description": "审计用的提要"},
            headers=admin,
        )
        assert updated.status_code == 200, updated.text
        archived = client.patch(
            f"/api/v1/special-collections/{item_id}/status",
            json={"status": "archived", "reason": "审计归档"},
            headers=admin,
        )
        assert archived.status_code == 200, archived.text
        restored = client.patch(
            f"/api/v1/special-collections/{item_id}/status",
            json={"status": "completed"},
            headers=admin,
        )
        assert restored.status_code == 200, restored.text
        deleted = client.delete(f"/api/v1/special-collections/{item_id}", headers=admin)
        assert deleted.status_code == 200, deleted.text

        messages = [record.getMessage() for record in caplog.records]
        for action in (
            "special_item_create",
            "special_item_update",
            "special_item_archive",
            "special_item_restore",
            "special_item_delete",
        ):
            matching = [msg for msg in messages if f"action={action}" in msg]
            assert matching, f"缺少 {action} 审计记录"
            message = matching[-1]
            assert f"target={item_id}" in message
            assert "actor_id=-" not in message
    finally:
        client.delete(f"/api/v1/special-collections/{item_id}", headers=admin)


def test_special_item_import_is_audited(client, offline_index, caplog):
    """SE-01：/import 单条导入成功路径记审计；target 记新条目主键，正文不入审计"""
    import logging

    caplog.set_level(logging.INFO, logger="app.audit")
    admin = _headers(client, "admin")
    created = client.post(
        "/api/v1/special-collections/import",
        json={
            "title": "审计导入条目",
            "collection_type": "other",
            "content": "导入审计正文",
        },
        headers=admin,
    )
    assert created.status_code == 200, created.text
    item_id = created.json()["item_id"]
    deleted = client.delete(f"/api/v1/special-collections/{item_id}", headers=admin)
    assert deleted.status_code == 200, deleted.text

    messages = [record.getMessage() for record in caplog.records]
    matching = [msg for msg in messages if "action=special_item_import" in msg]
    assert matching, messages
    assert f"target={item_id}" in matching[-1]
    assert "actor_id=-" not in matching[-1]
    # 正文与题名都不进审计日志
    assert not any("导入审计正文" in msg or "审计导入条目" in msg for msg in messages)
