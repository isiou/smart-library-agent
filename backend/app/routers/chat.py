import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import ChatMessage, ChatSession
from app.database.sqlite import get_session
from app.schemas.chat import MessageRequest, MessageResponse, SessionCreate, SessionResponse
from app.services.agent_service import AgentService
from app.utils.sse import sse_event

router = APIRouter(prefix="/api/v1/chat", tags=["chat"])


@router.post("/sessions", response_model=SessionResponse)
async def create_session(body: SessionCreate = SessionCreate(), session: AsyncSession = Depends(get_session)):
    chat_session = ChatSession(title=body.title)
    session.add(chat_session)
    await session.commit()
    await session.refresh(chat_session)
    return SessionResponse(
        id=chat_session.id,
        title=chat_session.title,
        created_at=chat_session.created_at.isoformat(),
    )


@router.get("/sessions", response_model=list[SessionResponse])
async def list_sessions(session: AsyncSession = Depends(get_session)):
    result = await session.execute(select(ChatSession).order_by(ChatSession.updated_at.desc()))
    sessions = result.scalars().all()
    return [
        SessionResponse(
            id=s.id,
            title=s.title,
            created_at=s.created_at.isoformat(),
        )
        for s in sessions
    ]


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: str, db: AsyncSession = Depends(get_session)):
    result = await db.execute(select(ChatSession).where(ChatSession.id == session_id))
    chat_session = result.scalar_one_or_none()
    if not chat_session:
        raise HTTPException(status_code=404, detail="Session not found")
    await db.delete(chat_session)
    await db.commit()
    return {"deleted": True}


@router.delete("/sessions")
async def delete_all_sessions(db: AsyncSession = Depends(get_session)):
    result = await db.execute(select(ChatMessage))
    for msg in result.scalars().all():
        await db.delete(msg)
    result = await db.execute(select(ChatSession))
    for s in result.scalars().all():
        await db.delete(s)
    await db.commit()
    return {"deleted": True}


@router.post("/messages")
async def send_message(body: MessageRequest, db: AsyncSession = Depends(get_session)):
    result = await db.execute(select(ChatSession).where(ChatSession.id == body.session_id))
    chat_session = result.scalar_one_or_none()
    if not chat_session:
        raise HTTPException(status_code=404, detail="Session not found")

    user_msg = ChatMessage(session_id=body.session_id, role="user", content=body.content)
    db.add(user_msg)

    if not chat_session.title:
        chat_session.title = body.content[:50]

    await db.commit()

    messages_result = await db.execute(
        select(ChatMessage).where(ChatMessage.session_id == body.session_id).order_by(ChatMessage.created_at)
    )
    history = messages_result.scalars().all()

    chat_history = [{"role": m.role, "content": m.content} for m in history]

    async def generate():
        yield sse_event("metadata", {"session_id": body.session_id})

        full_response = ""
        tools_used = None
        retrieved_docs = None
        try:
            async for event in AgentService.run_stream(chat_history):
                etype = event.get("type", "")
                data = event.get("data", {})

                if etype == "metadata":
                    yield sse_event("metadata", {"session_id": body.session_id, **data})
                elif etype == "sources":
                    retrieved_docs = json.dumps(data.get("items", []), ensure_ascii=False)
                    yield sse_event("sources", data)
                elif etype == "token":
                    text = data.get("text", "")
                    full_response += text
                    yield sse_event("token", {"text": text})
                elif etype == "tool_call":
                    yield sse_event("tool_call", data)
                elif etype == "tool_result":
                    tools_used = (tools_used or "") + f"\n[{data.get('tool', '')}]\n{data.get('content', '')}"
                    yield sse_event("tool_result", data)
                elif etype == "error":
                    yield sse_event("error", data)
                    return
                elif etype == "done":
                    pass
        except Exception as e:
            yield sse_event("error", {"detail": str(e)})
            return

        assistant_msg = ChatMessage(
            session_id=body.session_id,
            role="assistant",
            content=full_response,
            tools_used=tools_used,
            retrieved_docs=retrieved_docs,
        )
        db.add(assistant_msg)
        await db.commit()

        yield sse_event("done", {"full_response": full_response})

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/sessions/{session_id}/messages", response_model=list[MessageResponse])
async def get_messages(session_id: str, db: AsyncSession = Depends(get_session)):
    result = await db.execute(
        select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.created_at)
    )
    messages = result.scalars().all()
    return [
        MessageResponse(
            id=m.id,
            session_id=m.session_id,
            role=m.role,
            content=m.content,
            tools_used=m.tools_used,
            retrieved_docs=m.retrieved_docs,
            created_at=m.created_at.isoformat(),
        )
        for m in messages
    ]
