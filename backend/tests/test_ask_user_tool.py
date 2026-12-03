"""ask_user 工具：参数校验与表单卡片发布"""

import asyncio

import pytest
from langchain.agents import create_agent
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import ValidationError

from app.tools.ask_user import AskUserInput, ask_user
from app.utils.context import CardCollector, current_cards


def _payload(**overrides):
    """构造合法的表单载荷并允许覆盖字段"""
    data = {
        "title": "图书馆建模需求",
        "description": "请选择使用场景与精度",
        "questions": [
            {
                "id": "scene",
                "label": "使用场景",
                "type": "single",
                "required": True,
                "options": [
                    {"value": "book", "label": "图书定位"},
                    {"value": "nav", "label": "室内导航"},
                ],
            }
        ],
        "submit_label": "提交建模需求",
        "submit_prefix": "请据此继续完善模型和定位数据。",
    }
    data.update(overrides)
    return data


def test_publishes_validated_form():
    """校验通过的表单经卡片收集器发布"""
    collector = CardCollector()
    token = current_cards.set(collector)
    try:
        result = asyncio.run(ask_user.ainvoke(_payload()))
    finally:
        current_cards.reset(token)

    assert "等待选择" in result
    assert ask_user.return_direct is True
    card = collector.items[0]
    assert card["kind"] == "form"
    assert card["items"][0]["title"] == "图书馆建模需求"
    assert card["items"][0]["questions"][0]["id"] == "scene"
    assert card["items"][0]["questions"][0]["options"][0]["value"] == "book"


def test_rejects_duplicate_option_values():
    """同一问题内重复的选项值被拒绝"""
    with pytest.raises(ValidationError):
        AskUserInput.model_validate(
            _payload(
                questions=[
                    {
                        "id": "scene",
                        "label": "使用场景",
                        "options": [
                            {"value": "same", "label": "A"},
                            {"value": "same", "label": "B"},
                        ],
                    }
                ]
            )
        )


def test_rejects_too_many_questions():
    """超过上限的问题数量被拒绝"""
    question = _payload()["questions"][0]
    with pytest.raises(ValidationError):
        AskUserInput.model_validate(_payload(questions=[question] * 4))


def test_return_direct_stops_the_agent_after_tool():
    """工具执行后图必须结束，不能进入下一轮模型猜测读者选择"""

    class _ToolModel(FakeMessagesListChatModel):
        """固定返回工具调用的模型替身"""

        def bind_tools(self, tools, **kwargs):
            """绑定工具时原样返回自身"""
            return self

    model = _ToolModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[{"name": "ask_user", "args": _payload(), "id": "call-1"}],
            )
        ]
    )
    agent = create_agent(model, [ask_user])
    collector = CardCollector()
    token = current_cards.set(collector)
    try:
        result = asyncio.run(
            agent.ainvoke({"messages": [HumanMessage("请先确认方向")]})
        )
    finally:
        current_cards.reset(token)

    assert result["messages"][-1].type == "tool"
    assert collector.items[0]["kind"] == "form"
