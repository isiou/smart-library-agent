"""`load_persisted*` 必须按严重级别排序，而不是按字符串字典序。

`severity` 是字符串列（`"high"` / `"medium"` / `"info"`），按列直接排序只会得到字典序：
`.desc()` 给出 medium, info, high（high 垫底），升序给出 high, info, medium（medium 落在
info 之后）。两个页面原样展示端点返回的顺序，用户因此看不到「最要紧的结论排在最前」。
回归绊线：两处都必须按显式的级别序排，不能退回按 `severity` 列排。

这两条都碰真实库（读的是持久化结果），所以用带探针 `kind` 的行隔离：先清理残留、插入
乱序的三行、读回断言，再删掉 —— 断言前完成清理，失败也不会污染共享测试库。
"""

from __future__ import annotations


async def _collect_probe_severions(session, model, load, probe_kind: str) -> list[str]:
    from sqlalchemy import delete

    # 插入顺序 info → medium → high：既不是期望的级别序，也正好让字典序与 id 序各
    # 给出不同的（错误）答案，能真正区分出修复是否生效。
    for severity in ("info", "medium", "high"):
        session.add(model(kind=probe_kind, severity=severity, title=f"排序探针：{severity}"))
    await session.commit()

    loaded = await load(session)
    order = [item.severity for item in loaded if item.kind == probe_kind]

    await session.execute(delete(model).where(model.kind == probe_kind))
    await session.commit()
    return order


async def test_collection_insights_load_in_severity_order():
    from app.database.models import CollectionInsight
    from app.database.session import async_session
    from app.services import collection_insight_service as cis

    probe = "test:order_probe:collection"
    async with async_session() as session:
        # 清理任何残留，让用例可重复。
        from sqlalchemy import delete

        await session.execute(delete(CollectionInsight).where(CollectionInsight.kind == probe))
        await session.commit()

        order = await _collect_probe_severions(session, CollectionInsight, cis.load_persisted, probe)

    assert order == ["high", "medium", "info"]


async def test_space_insights_load_in_severity_order():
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
