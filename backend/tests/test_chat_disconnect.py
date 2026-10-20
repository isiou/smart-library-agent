"""客户端中途断开时，这一轮仍然必须收口。

`StreamingResponse` 的生成器在断开时收到 GeneratorExit，它从流式循环里最后那个
`yield` 抛出，跳过循环之后的全部收尾。修复前的后果有两条，都不报错：

  1) 已经吐出来的半截回答永远不落库 —— 用户刷新后只看到自己那句提问；
  2) 标题任务没人收口，侧栏里这条会话一直叫「新对话」。

所以断开后必须能在库里看到带 `[响应中断]` 的助手消息与已入库的标题。

走的是直接调用端点函数 + `aclose()` 的路子，而不是 HTTP：TestClient 会读完整个响应体，
读不到「提前断开」这个时刻。
"""

from __future__ import annotations

import asyncio
import types
import uuid

from sqlalchemy import delete, select

from app.database.models import ChatMessage, ChatSession, User
from app.database.session import async_session
from app.routers import chat as chat_router
from app.schemas.chat import MessageRequest
from app.services import chat_title_service


class _Peer:
    """够用的 Request 替身：限流只读 `client` 与 `headers`。"""

    def __init__(self) -> None:
        self.client = types.SimpleNamespace(host="203.0.113.9")
        self.headers: dict[str, str] = {}


async def _cleanup(session, session_id: str) -> None:
    # 批量删除不经过 ORM 的 cascade，必须先删子行再删会话
    await session.execute(delete(ChatMessage).where(ChatMessage.session_id == session_id))
    await session.execute(delete(ChatSession).where(ChatSession.id == session_id))
    await session.commit()


async def test_disconnect_still_persists_answer_and_title(monkeypatch):
    session_id = uuid.uuid4().hex

    async def fake_run_stream(messages, **kwargs):
        # 签名用 `**kwargs`：路由以后再加参数时，桩函数不会因 TypeError 被
        # `except Exception` 吞成失败帧，这条用例就会「断言错误分支却仍然通过」。
        yield {"type": "token", "data": {"text": "前半段回答"}}
        await asyncio.sleep(30)
        yield {"type": "token", "data": {"text": "不该出现的内容"}}

    async def fake_title(content: str) -> str:
        await asyncio.sleep(0.01)
        return "借阅规则咨询"

    monkeypatch.setattr(chat_router.AgentService, "run_stream", staticmethod(fake_run_stream))
    monkeypatch.setattr(chat_title_service, "generate_session_title", fake_title)

    async with async_session() as session:
        user_id = (await session.execute(select(User.id).where(User.username == "student1"))).scalar_one()
        session.add(ChatSession(id=session_id, user_id=user_id, title=None))
        await session.commit()
        user = (await session.execute(select(User).where(User.id == user_id))).scalar_one()
        body = MessageRequest(session_id=session_id, content="借阅规则是什么")

        try:
            response = await chat_router.send_message(
                request=_Peer(), body=body, db=session, current_user=user
            )
            frames = response.body_iterator
            await asyncio.wait_for(frames.__anext__(), 10)  # metadata
            token_frame = await asyncio.wait_for(frames.__anext__(), 10)
            assert "前半段回答" in token_frame

            await asyncio.wait_for(frames.aclose(), 10)

            rows = (
                (
                    await session.execute(
                        select(ChatMessage)
                        .where(ChatMessage.session_id == session_id)
                        .order_by(ChatMessage.id)
                    )
                )
                .scalars()
                .all()
            )
            settled = (
                await session.execute(select(ChatSession).where(ChatSession.id == session_id))
            ).scalar_one()
            # 立刻取值：finally 删掉这行之后 ORM 属性会失效
            assistant = [m for m in rows if m.role == "assistant"]
            stored_content = assistant[0].content if assistant else None
            stored_title = settled.title
        finally:
            await _cleanup(session, session_id)

    assert stored_content is not None, "断连后回答没有落库，用户刷新只会看到自己那句提问"
    assert "前半段回答" in stored_content
    assert "[响应中断]" in stored_content
    assert "不该出现" not in stored_content
    assert stored_title == "借阅规则咨询"
