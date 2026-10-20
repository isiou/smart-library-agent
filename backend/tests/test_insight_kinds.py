"""馆藏分析的 `kind` 必须传到服务层，并且真的收窄聚合查询。

两条各自独立的失效方式：

  1) 路由只在返回列表上过滤，服务层仍算全部类别 —— 调用方以为按类别刷新了，
     实际别的类别被顺带重算甚至覆盖。
  2) 服务层收了 `kinds` 但只用来筛构建与删除，聚合查询照旧全跑 ——
     docstring 声称「不会重算」而代码在重算，45 万册馆藏上每次都付全表代价。

GET 上的 `refresh=true` 传非本服务负责的 `kind` 要得到 422，而不是一份少了
那一类的报告；不带 `refresh` 时读快照，`category_gap` 与 `borrowed_hot` 是
开放数据导入写入的真实行，按它们过滤读取是合法用法。
"""

from __future__ import annotations

import pytest

from app.services import collection_insight_service as cis


@pytest.fixture
def probe_calls(monkeypatch):
    """把三个聚合函数换成记账桩，返回被调用过的名字列表。"""
    calls: list[str] = []

    async def fake_idle(session, cutoff):
        calls.append("idle")
        return 0, 0

    async def fake_duplicate(session):
        calls.append("duplicate")
        return 0, []

    async def fake_hot(session, window_start):
        calls.append("purchase")
        return []

    monkeypatch.setattr(cis, "_idle_counts", fake_idle)
    monkeypatch.setattr(cis, "_duplicate_titles", fake_duplicate)
    monkeypatch.setattr(cis, "_hot_low_supply", fake_hot)
    return calls


async def test_run_analysis_only_queries_owned_kinds(probe_calls):
    from app.database.session import async_session

    async with async_session() as session:
        await cis.run_analysis(session, persist=False, kinds=("purchase",))

    assert probe_calls == ["purchase"]


async def test_run_analysis_full_pass_queries_all_three(probe_calls):
    from app.database.session import async_session

    async with async_session() as session:
        await cis.run_analysis(session, persist=False)

    assert probe_calls == ["purchase", "idle", "duplicate"]


async def test_run_analysis_ignores_kinds_it_does_not_own(probe_calls):
    """`category_gap` 不属于本服务：传进来等价于没有可算的类别，一条查询都不发。"""
    from app.database.session import async_session

    async with async_session() as session:
        insights = await cis.run_analysis(session, persist=False, kinds=("category_gap",))

    assert probe_calls == []
    assert insights == []


def test_get_refresh_forwards_kind_to_service(client, admin, monkeypatch):
    captured: dict = {}

    async def fake_run_analysis(session, *, persist=True, kinds=None):
        captured["persist"] = persist
        captured["kinds"] = kinds
        return []

    monkeypatch.setattr(cis, "run_analysis", fake_run_analysis)

    resp = client.get("/api/v1/insights/collection?refresh=true&kind=idle", headers=admin)

    assert resp.status_code == 200, resp.text
    assert captured["persist"] is False
    assert captured["kinds"] == ("idle",)


def test_get_refresh_rejects_kind_not_owned(client, admin):
    resp = client.get("/api/v1/insights/collection?refresh=true&kind=category_gap", headers=admin)

    assert resp.status_code == 422
    assert "开放数据导入" in resp.json()["detail"]


def test_get_snapshot_still_reads_imported_kinds(client, admin, monkeypatch):
    """读快照时 `kind` 不做归属校验：`category_gap` 的行是导入方写的真实结论。"""

    async def fake_load_persisted(session):
        return []

    monkeypatch.setattr(cis, "load_persisted", fake_load_persisted)

    resp = client.get("/api/v1/insights/collection?kind=category_gap", headers=admin)

    assert resp.status_code == 200, resp.text


def test_collection_tool_forwards_kind_to_service(monkeypatch):
    """对话里的一次工具调用同样要下传 `kind`，否则一句「看看采购建议」就付三份全表代价。"""
    import asyncio

    from app.tools.collection_management import collection_insights
    from app.utils.context import current_user_id

    captured: dict = {}

    async def fake_run_analysis(session, *, persist=True, kinds=None):
        captured["persist"] = persist
        captured["kinds"] = kinds
        return []

    monkeypatch.setattr(cis, "run_analysis", fake_run_analysis)

    token = current_user_id.set(1)
    try:
        asyncio.run(collection_insights.ainvoke({"kind": "purchase"}))
    finally:
        current_user_id.reset(token)

    assert captured["persist"] is False
    assert captured["kinds"] == ("purchase",)
