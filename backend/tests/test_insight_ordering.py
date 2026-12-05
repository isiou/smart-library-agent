"""`load_persisted*` 必须按严重级别排序，而不是按字符串字典序"""

# 回归绊线：按 `severity` 列排序只会得到字典序，`.desc()` 让 high 垫底、升序让 medium 落在 info 之后，用户看不到最要紧的结论排在最前

from __future__ import annotations


async def _collect_probe_severions(session, model, load, probe_kind: str) -> list[str]:
    """collectprobeseverions信息

    Args:
        session: 会话参数
        model: 模型参数
        load: 加载参数
        probe_kind: 文本结果

    Returns:
        处理结果
    """
    from sqlalchemy import delete

    # 插入顺序 info → medium → high：既不是期望的级别序，也正好让字典序与 id 序各给出不同的错误答案，能真正区分出修复是否生效
    for severity in ("info", "medium", "high"):
        session.add(model(kind=probe_kind, severity=severity, title=f"排序探针：{severity}"))
    await session.commit()

    loaded = await load(session)
    order = [item.severity for item in loaded if item.kind == probe_kind]

    await session.execute(delete(model).where(model.kind == probe_kind))
    await session.commit()
    return order


async def test_get_collection_insights_load_in_severity_order():
    """测试获取馆藏insights加载severityorder信息"""
    from app.database.models import CollectionInsight
    from app.database.session import async_session
    from app.services import collection_insight_service as cis

    probe = "test:order_probe:collection"
    async with async_session() as session:
        # 清理任何残留，让用例可重复
        from sqlalchemy import delete

        await session.execute(delete(CollectionInsight).where(CollectionInsight.kind == probe))
        await session.commit()

        order = await _collect_probe_severions(session, CollectionInsight, cis.load_persisted, probe)

    assert order == ["high", "medium", "info"]


async def test_space_insights_load_in_severity_order():
    """测试空间insights加载severityorder信息"""
    from app.database.models import SpaceInsight
    from app.database.session import async_session
    from app.services import space_service as svc

    probe = "test:order_probe:space"
    async with async_session() as session:
        from sqlalchemy import delete

        await session.execute(delete(SpaceInsight).where(SpaceInsight.kind == probe))
        await session.commit()

        order = await _collect_probe_severions(session, SpaceInsight, svc.load_persisted_insights, probe)

    assert order == ["high", "medium", "info"]
