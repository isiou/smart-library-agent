"""知识库检索工具的游客口径：游客可在对话中检索与引用，正文直接查看需登录"""

from __future__ import annotations

import pytest

from app.tools import knowledge_search
from app.utils.context import current_user_role


@pytest.mark.asyncio
async def test_guest_can_retrieve_and_cite(monkeypatch):
    """游客上下文正常检索：对话内可用（引用链接是否可打开由详情端点与前端负责）"""

    async def fake_retrieve(*args, **kwargs):
        """fakeretrieve信息"""
        return {"context": "[参考 1] 规则", "sources": []}

    monkeypatch.setattr(knowledge_search.RAGService, "retrieve_multi", staticmethod(fake_retrieve))

    token = current_user_role.set("guest")
    try:
        output = await knowledge_search.search_knowledge_base.ainvoke({"query": "借阅规则"})
    finally:
        current_user_role.reset(token)

    assert "[参考 1] 规则" in output, output
    assert "需要登录" not in output, output


@pytest.mark.asyncio
async def test_logged_in_reader_still_gets_context(monkeypatch):
    """测试loggedreaderstillgets上下文信息

    Args:
        monkeypatch: 参数值

    Returns:
        处理结果
    """

    async def fake_retrieve(*args, **kwargs):
        """fakeretrieve信息"""
        return {"context": "[参考 1] 规则", "sources": []}

    monkeypatch.setattr(knowledge_search.RAGService, "retrieve_multi", staticmethod(fake_retrieve))

    token = current_user_role.set("student")
    try:
        output = await knowledge_search.search_knowledge_base.ainvoke({"query": "借阅规则"})
    finally:
        current_user_role.reset(token)

    assert "[参考 1] 规则" in output, output


@pytest.mark.asyncio
async def test_direct_call_without_request_context_is_not_blocked(monkeypatch):
    """`role is None`（脚本/测试直接调用）保持既有行为，不按游客拦截"""

    async def fake_retrieve(*args, **kwargs):
        """fakeretrieve信息"""
        return {"context": "ctx", "sources": []}

    monkeypatch.setattr(knowledge_search.RAGService, "retrieve_multi", staticmethod(fake_retrieve))

    assert current_user_role.get() is None
    output = await knowledge_search.search_knowledge_base.ainvoke({"query": "q"})
    assert output == "ctx", output


@pytest.mark.asyncio
async def test_admin_context_is_not_blocked(monkeypatch):
    """测试管理员上下文判断blocked信息

    Args:
        monkeypatch: 参数值

    Returns:
        处理结果
    """

    async def fake_retrieve(*args, **kwargs):
        """fakeretrieve信息"""
        return {"context": "ctx", "sources": []}

    monkeypatch.setattr(knowledge_search.RAGService, "retrieve_multi", staticmethod(fake_retrieve))

    token = current_user_role.set("admin")
    try:
        output = await knowledge_search.search_knowledge_base.ainvoke({"query": "q"})
    finally:
        current_user_role.reset(token)

    assert output == "ctx", output
