"""阅读活动档案工具：专题解析、离线守卫与按专题检索"""

from __future__ import annotations

from datetime import date

from sqlalchemy import delete

from app import config
from app.database.models import ReadingArticle
from app.database.session import async_session
from app.tools.reading_activities import list_reading_activities, resolve_project


PROJECTS = [
    ("AIxlzt", "AI系列专题"),
    ("dsh", "读书会"),
    ("szsl", "手作沙龙"),
]
MARKER = "test-reading-tool"


def test_resolve_project_accepts_key_label_and_fuzzy_text():
    """测试解析project接受键标签fuzzy文本信息"""
    assert resolve_project("AIxlzt", PROJECTS) == ("AIxlzt", "AI系列专题")
    assert resolve_project("读书会", PROJECTS) == ("dsh", "读书会")
    assert resolve_project("手作", PROJECTS) == ("szsl", "手作沙龙")
    assert resolve_project("不存在的专题", PROJECTS) is None


async def _clear_rows():
    """清空行信息"""
    async with async_session() as session:
        await session.execute(delete(ReadingArticle).where(ReadingArticle.source_url.like(f"%{MARKER}%")))
        await session.commit()


async def test_tool_is_disabled_when_online_data_is_off():
    """测试工具判断disabled在线数据判断off信息"""
    output = await list_reading_activities.ainvoke({})
    assert "未启用" in output
    assert "活动中心" in output


async def test_tool_lists_projects_and_filters_articles(monkeypatch):
    """测试工具listsprojectsfiltersarticles信息

    Args:
        monkeypatch: 参数值
    """
    monkeypatch.setattr(config, "ONLINE_DATA_ENABLED", True)
    await _clear_rows()
    try:
        async with async_session() as session:
            session.add_all(
                [
                    ReadingArticle(
                        project_key="AIxlzt",
                        project_label="AI系列专题",
                        title="AI 阅读活动测试甲",
                        summary="与大模型一起阅读",
                        published_at=date(2026, 10, 20),
                        source_url=f"https://library.xujc.com/{MARKER}/a",
                    ),
                    ReadingArticle(
                        project_key="dsh",
                        project_label="读书会",
                        title="读书会测试乙",
                        summary="围坐共读",
                        published_at=date(2026, 10, 18),
                        source_url=f"https://library.xujc.com/{MARKER}/b",
                    ),
                ]
            )
            await session.commit()

        all_output = await list_reading_activities.ainvoke({"limit": 20})
        assert "AI系列专题" in all_output
        assert "读书会" in all_output
        assert "AI 阅读活动测试甲" in all_output

        filtered = await list_reading_activities.ainvoke({"project": "AI系列专题", "limit": 20})
        assert "AI 阅读活动测试甲" in filtered
        assert "读书会测试乙" not in filtered
        assert "发布日期不是活动开始时间" in filtered

        searched = await list_reading_activities.ainvoke({"keyword": "围坐共读", "limit": 20})
        assert "读书会测试乙" in searched
        assert "AI 阅读活动测试甲" not in searched
    finally:
        await _clear_rows()
