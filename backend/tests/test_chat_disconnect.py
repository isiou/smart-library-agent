"""客户端中途断开时，这一轮的回答与标题仍必须收口"""

# 断开会跳过流式循环之后的全部代码，收口必须挂在 finally 上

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
    """Request 替身，只暴露 `client` 与 `headers`"""

    def __init__(self) -> None:
        self.client = types.SimpleNamespace(host="203.0.113.9")
        self.headers: dict[str, str] = {}


async def _cleanup(session, session_id: str) -> None:
    """清理测试会话及其消息"""
    # 批量删除不经过 ORM 的 cascade，必须先删子行再删会话
    await session.execute(
        delete(ChatMessage).where(ChatMessage.session_id == session_id)
    )
    await session.execute(delete(ChatSession).where(ChatSession.id == session_id))
    await session.commit()


async def test_disconnect_still_persists_answer_and_title(monkeypatch):
    """断开后半截回答落库且标题收口"""
    session_id = uuid.uuid4().hex

    async def fake_run_stream(messages, **kwargs):
        """发出前半段 token 后挂起的流式桩"""
        # 签名用 **kwargs，路由新增参数时桩不会因 TypeError 被吞成失败帧
        yield {"type": "token", "data": {"text": "前半段回答"}}
        await asyncio.sleep(30)
        yield {"type": "token", "data": {"text": "不该出现的内容"}}

    async def fake_title(content: str) -> str:
        """延迟返回固定标题的桩"""
        await asyncio.sleep(0.01)
        return "借阅规则咨询"

    monkeypatch.setattr(
        chat_router.AgentService, "run_stream", staticmethod(fake_run_stream)
    )
    monkeypatch.setattr(chat_title_service, "generate_session_title", fake_title)

    async with async_session() as session:
        user_id = (
            await session.execute(select(User.id).where(User.username == "student1"))
        ).scalar_one()
        session.add(ChatSession(id=session_id, user_id=user_id, title=None))
        await session.commit()
        user = (
            await session.execute(select(User).where(User.id == user_id))
        ).scalar_one()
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
                await session.execute(
                    select(ChatSession).where(ChatSession.id == session_id)
                )
            ).scalar_one()
            # 立刻取值：finally 删掉这行之后 ORM 属性会失效
            assistant = [m for m in rows if m.role == "assistant"]
            stored_content = assistant[0].content if assistant else None
            stored_title = settled.title
        finally:
            await _cleanup(session, session_id)

    assert (
        stored_content is not None
    ), "断连后回答没有落库，用户刷新只会看到自己那句提问"
    assert "前半段回答" in stored_content
    assert "[响应中断]" in stored_content
    assert "不该出现" not in stored_content
    assert stored_title == "借阅规则咨询"


async def test_anyio_cancellation_still_persists_answer_and_title(monkeypatch):
    """anyio 取消路径下收口仍完成，回答与标题落库"""
    # 收口必须在 anyio.CancelScope(shield=True) 内，否则取消会杀掉收口任务
    import anyio

    session_id = uuid.uuid4().hex
    started = asyncio.Event()

    async def fake_run_stream(messages, **kwargs):
        """报告已启动后挂起的流式桩"""
        yield {"type": "reasoning", "data": {"text": "先想想这个问题"}}
        yield {"type": "token", "data": {"text": "取消前的回答"}}
        started.set()
        await asyncio.sleep(30)

    async def fake_title(content: str) -> str:
        """返回固定标题的桩"""
        return "取消场景标题"

    monkeypatch.setattr(
        chat_router.AgentService, "run_stream", staticmethod(fake_run_stream)
    )
    monkeypatch.setattr(chat_title_service, "generate_session_title", fake_title)

    async with async_session() as session:
        user_id = (
            await session.execute(select(User.id).where(User.username == "student1"))
        ).scalar_one()
        session.add(ChatSession(id=session_id, user_id=user_id, title=None))
        await session.commit()
        user = (
            await session.execute(select(User).where(User.id == user_id))
        ).scalar_one()
        body = MessageRequest(session_id=session_id, content="取消测试")

        try:
            response = await chat_router.send_message(
                request=_Peer(), body=body, db=session, current_user=user
            )

            async def consume():
                """消费响应流的协程"""
                async for _frame in response.body_iterator:
                    pass

            async with anyio.create_task_group() as tg:
                tg.start_soon(consume)
                await asyncio.wait_for(started.wait(), 10)
                # 让生成器停在下一个 await（内层流的 sleep）上，再取消整个作用域
                await asyncio.sleep(0.05)
                tg.cancel_scope.cancel()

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
                await session.execute(
                    select(ChatSession).where(ChatSession.id == session_id)
                )
            ).scalar_one()
            stored = next(
                (message.content for message in rows if message.role == "assistant"),
                None,
            )
            stored_reasoning_seconds = next(
                (
                    message.reasoning_seconds
                    for message in rows
                    if message.role == "assistant"
                ),
                None,
            )
            stored_title = settled.title
        finally:
            await _cleanup(session, session_id)

    assert stored is not None, "anyio 取消路径没有落库，真实断开时回答仍会丢失"
    assert "取消前的回答" in stored
    assert "[响应中断]" in stored
    # 断开发生在“思考结束”事件之前：服务端用首个思考分片补算时长
    assert stored_reasoning_seconds == 1
    assert stored_title == "取消场景标题"


async def test_empty_completion_does_not_persist_a_blank_message(monkeypatch):
    """零 token 结束时不写空助手消息，标题照常收口"""
    session_id = uuid.uuid4().hex

    async def fake_run_stream(messages, **kwargs):
        """只发出 done 的流式桩"""
        yield {"type": "done", "data": {"reasoning_seconds": None}}

    async def fake_title(content: str) -> str:
        """返回固定标题的桩"""
        return "空回答会话"

    monkeypatch.setattr(
        chat_router.AgentService, "run_stream", staticmethod(fake_run_stream)
    )
    monkeypatch.setattr(chat_title_service, "generate_session_title", fake_title)

    async with async_session() as session:
        user_id = (
            await session.execute(select(User.id).where(User.username == "student1"))
        ).scalar_one()
        session.add(ChatSession(id=session_id, user_id=user_id, title=None))
        await session.commit()
        user = (
            await session.execute(select(User).where(User.id == user_id))
        ).scalar_one()
        body = MessageRequest(session_id=session_id, content="零 token 测试")

        try:
            response = await chat_router.send_message(
                request=_Peer(), body=body, db=session, current_user=user
            )
            frames = [frame async for frame in response.body_iterator]
            roles = (
                (
                    await session.execute(
                        select(ChatMessage.role).where(
                            ChatMessage.session_id == session_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            settled_title = (
                (
                    await session.execute(
                        select(ChatSession).where(ChatSession.id == session_id)
                    )
                )
                .scalar_one()
                .title
            )
        finally:
            await _cleanup(session, session_id)

    assert "assistant" not in roles, f"零产出仍然落库了：{roles}"
    assert "event: done" in "".join(frames)
    assert settled_title == "空回答会话"
