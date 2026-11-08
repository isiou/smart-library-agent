"""知识库检索工具的游客口径（用户裁定，2026-11 二次修订）。

最终口径：**游客可以在对话中检索与引用知识库**，但正文直接查看需登录
（`GET /knowledge/{id}` 对未登录 401，前端按"该功能需要登录"提示）。
因此工具层对游客不设门。`utils/context.py` 约定 `role is None` 表示不在
对话请求内（脚本/测试直接调用），与游客是两回事，两者都必须能正常检索。
"""

from __future__ import annotations

import pytest

from app.tools import knowledge_search
from app.utils.context import current_user_role


@pytest.mark.asyncio
async def test_guest_can_retrieve_and_cite(monkeypatch):
    """游客上下文正常检索：对话内可用（引用链接是否可打开由详情端点与前端负责）。"""

    async def fake_retrieve(*args, **kwargs):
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
    async def fake_retrieve(*args, **kwargs):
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
    """`role is None`（脚本/测试直接调用）保持既有行为，不按游客拦截。"""

    async def fake_retrieve(*args, **kwargs):
        return {"context": "ctx", "sources": []}

    monkeypatch.setattr(knowledge_search.RAGService, "retrieve_multi", staticmethod(fake_retrieve))

    assert current_user_role.get() is None
    output = await knowledge_search.search_knowledge_base.ainvoke({"query": "q"})
    assert output == "ctx", output


@pytest.mark.asyncio
async def test_admin_context_is_not_blocked(monkeypatch):
    async def fake_retrieve(*args, **kwargs):
        return {"context": "ctx", "sources": []}

    monkeypatch.setattr(knowledge_search.RAGService, "retrieve_multi", staticmethod(fake_retrieve))

    token = current_user_role.set("admin")
    try:
        output = await knowledge_search.search_knowledge_base.ainvoke({"query": "q"})
    finally:
        current_user_role.reset(token)

    assert output == "ctx", output
