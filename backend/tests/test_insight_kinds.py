"""馆藏分析的 `kind` 必须一路传到服务层并真的收窄聚合查询，不能只在返回列表上过滤"""

from __future__ import annotations

import pytest

from app.services import collection_insight_service as cis


@pytest.fixture
def probe_calls(monkeypatch):
    """把三个聚合函数换成记账桩，返回被调用过的名字列表"""
    calls: list[str] = []

    async def fake_idle(session, cutoff):
        """fakeidle信息"""
        calls.append("idle")
        return 0, 0

    async def fake_duplicate(session):
        """fakeduplicate信息"""
        calls.append("duplicate")
        return 0, []

    async def fake_hot(session, window_start):
        """fakehot信息"""
        calls.append("purchase")
        return []

    monkeypatch.setattr(cis, "_idle_counts", fake_idle)
    monkeypatch.setattr(cis, "_duplicate_titles", fake_duplicate)
    monkeypatch.setattr(cis, "_hot_low_supply", fake_hot)
    return calls


async def test_run_analysis_only_queries_owned_kinds(probe_calls):
    """测试运行分析queriesownedkinds信息"""
    from app.database.session import async_session

    async with async_session() as session:
        await cis.run_analysis(session, persist=False, kinds=("purchase",))

    assert probe_calls == ["purchase"]


async def test_run_analysis_full_pass_queries_all_three(probe_calls):
    """测试运行分析fullpassqueriesallthree信息"""
    from app.database.session import async_session

    async with async_session() as session:
        await cis.run_analysis(session, persist=False)

    assert probe_calls == ["purchase", "idle", "duplicate"]


async def test_run_analysis_ignores_kinds_it_does_not_own(probe_calls):
    """`category_gap` 不属于本服务：传进来等价于没有可算的类别，一条查询都不发"""
    from app.database.session import async_session

    async with async_session() as session:
        insights = await cis.run_analysis(session, persist=False, kinds=("category_gap",))

    assert probe_calls == []
    assert insights == []


def test_get_refresh_forwards_kind_to_service(client, admin, monkeypatch):
    """测试获取刷新forwards类型service信息

    Args:
        client: 客户端参数
        admin: 管理员参数
        monkeypatch: 参数值

    Returns:
        处理结果
    """
    captured: dict = {}

    async def fake_run_analysis(session, *, persist=True, kinds=None):
        """fake运行分析信息"""
        captured["persist"] = persist
        captured["kinds"] = kinds
        return []

    monkeypatch.setattr(cis, "run_analysis", fake_run_analysis)

    resp = client.get("/api/v1/insights/collection?refresh=true&kind=idle", headers=admin)

    assert resp.status_code == 200, resp.text
    assert captured["persist"] is False
    assert captured["kinds"] == ("idle",)


def test_get_refresh_rejects_kind_not_owned(client, admin):
    """测试获取刷新拒绝类型owned信息"""
    resp = client.get("/api/v1/insights/collection?refresh=true&kind=category_gap", headers=admin)

    assert resp.status_code == 422
    assert "开放数据导入" in resp.json()["detail"]


def test_get_snapshot_still_reads_imported_kinds(client, admin, monkeypatch):
    """读快照时 `kind` 不做归属校验：`category_gap` 的行是导入方写的真实结论"""

    async def fake_load_persisted(session):
        """fake加载persisted信息"""
        return []

    monkeypatch.setattr(cis, "load_persisted", fake_load_persisted)

    resp = client.get("/api/v1/insights/collection?kind=category_gap", headers=admin)

    assert resp.status_code == 200, resp.text


def test_collection_tool_forwards_kind_to_service(monkeypatch):
    """对话里的一次工具调用同样要下传 `kind`，否则一句“看看采购建议”就付三份全表代价"""
    import asyncio

    from app.tools.collection_management import get_collection_insights
    from app.utils.context import current_user_id

    captured: dict = {}

    async def fake_run_analysis(session, *, persist=True, kinds=None):
        """fake运行分析信息"""
        captured["persist"] = persist
        captured["kinds"] = kinds
        return []

    monkeypatch.setattr(cis, "run_analysis", fake_run_analysis)

    token = current_user_id.set(1)
    try:
        asyncio.run(get_collection_insights.ainvoke({"kind": "purchase"}))
    finally:
        current_user_id.reset(token)

    assert captured["persist"] is False
    assert captured["kinds"] == ("purchase",)


def test_overview_requires_admin(client, student):
    """测试overviewrequires管理员信息"""
    resp = client.get("/api/v1/insights/collection/overview", headers=student)
    assert resp.status_code == 403


def test_overview_returns_holding_and_circulation_counts(client, admin):
    """测试overview返回holdingcirculation统计信息"""
    resp = client.get("/api/v1/insights/collection/overview", headers=admin)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["window_days"] == cis.ACTIVE_DAYS
    assert data["total_books"] > 0
    assert 0 <= data["active_books"] <= data["total_books"]
    assert data["borrow_records"] >= data["active_books"]
    assert data["categories"] >= 0


def test_kind_definitions_cover_owned_and_open_kinds():
    """类别元数据只能有一份：归属与展示信息都由 KIND_DEFINITIONS 派生"""
    assert set(cis.OWNED_KINDS) == {"purchase", "idle", "duplicate"}
    assert {kind.key for kind in cis.KIND_DEFINITIONS if kind.source == "open"} == {
        "category_gap",
        "borrowed_hot",
    }
    for kind in cis.KIND_DEFINITIONS:
        assert kind.label and kind.description and kind.empty_text and kind.hint


def test_report_exposes_kind_metadata_and_notes(client, admin, monkeypatch):
    """测试报告暴露类型metadatanotes信息

    Args:
        client: 客户端参数
        admin: 管理员参数
        monkeypatch: 参数值

    Returns:
        处理结果
    """

    async def fake_load(session):
        """fake加载信息"""
        return []

    monkeypatch.setattr(cis, "load_persisted", fake_load)
    body = client.get("/api/v1/insights/collection", headers=admin).json()

    assert [kind["key"] for kind in body["kinds"]] == [kind.key for kind in cis.KIND_DEFINITIONS]
    assert all(kind["source_label"] for kind in body["kinds"])
    assert "由本系统分析" in body["ownership_note"]
    assert "开放数据导入" in body["ownership_note"]
    assert "自动盘点" in body["limitation_note"]


def test_thresholds_expose_renderable_fields(client, admin):
    """测试thresholdsexposerenderable字段信息"""
    body = client.get("/api/v1/insights/thresholds", headers=admin).json()

    assert [field["key"] for field in body["fields"]] == [
        "active_days",
        "high_demand_borrows",
        "low_copies",
        "idle_days",
    ]
    assert all(field["label"] and field["value"] for field in body["fields"])
