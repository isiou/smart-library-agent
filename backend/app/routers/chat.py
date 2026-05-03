from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import ChatMessage, ChatSession, RecommendationRecord, User
from app.database.sqlite import get_session
from app.schemas.chat import MessageRequest, MessageResponse, SessionCreate, SessionResponse
from app.services.agent_service import AgentService
from app.services.memory_store import upsert_preference_tag
from app.utils.auth import get_current_user
from app.utils.sse import sse_event

router = APIRouter(prefix="/api/v1/chat", tags=["chat"])


@router.post("/sessions", response_model=SessionResponse)
async def create_session(
    body: SessionCreate = SessionCreate(),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    chat_session = ChatSession(title=body.title, user_id=current_user.id)
    session.add(chat_session)
    await session.commit()
    await session.refresh(chat_session)
    return SessionResponse(
        id=chat_session.id,
        title=chat_session.title,
        created_at=chat_session.created_at.isoformat(),
    )


@router.get("/sessions", response_model=list[SessionResponse])
async def list_sessions(
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    result = await session.execute(
        select(ChatSession)
        .where(ChatSession.user_id == current_user.id)
        .order_by(ChatSession.updated_at.desc())
    )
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
async def delete_session(
    session_id: str,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == current_user.id)
    )
    chat_session = result.scalar_one_or_none()
    if not chat_session:
        raise HTTPException(status_code=404, detail="Session not found")
    await db.delete(chat_session)
    await db.commit()
    return {"deleted": True}


@router.delete("/sessions")
async def delete_all_sessions(
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(ChatSession).where(ChatSession.user_id == current_user.id))
    sessions = result.scalars().all()
    for s in sessions:
        await db.delete(s)
    await db.commit()
    # Also clear agent checkpoint for all user sessions
    for s in sessions:
        try:
            await AgentService.clear_session_state(s.id)
        except Exception:
            pass
    return {"deleted": True}


@router.post("/messages")
async def send_message(
    body: MessageRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(ChatSession).where(ChatSession.id == body.session_id, ChatSession.user_id == current_user.id)
    )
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
        memory_events = []  # Track memory tool calls for persistence

        try:
            async for event in AgentService.run_stream(
                chat_history, user=current_user, session_id=body.session_id, keep_context=body.keep_context
            ):
                etype = event.get("type", "")
                data = event.get("data", {})

                if etype == "metadata":
                    yield sse_event("metadata", {"session_id": body.session_id, **data})
                elif etype == "token":
                    text = data.get("text", "")
                    full_response += text
                    yield sse_event("token", {"text": text})
                elif etype == "tool_call":
                    yield sse_event("tool_call", data)
                elif etype == "tool_result":
                    tool_name = data.get("tool", "")
                    tools_used = (tools_used or "") + f"\n[{tool_name}]\n{data.get('content', '')}"
                    if tool_name == "search_knowledge_base":
                        retrieved_docs = data.get("content")
                    # Track memory tool results for persistence
                    if tool_name in ("remember_user_preference", "log_recommendation_feedback"):
                        memory_events.append({"tool": tool_name, "result": data.get("content", "")})
                    yield sse_event("tool_result", data)
                elif etype == "error":
                    yield sse_event("error", data)
                    return
                elif etype == "done":
                    pass
        except Exception as e:
            yield sse_event("error", {"detail": str(e)})
            return

        # Persist memory events
        await _persist_memory_events(current_user.id, memory_events, body.content, db)

        # Default: clear short-term conversation state
        try:
            await AgentService.clear_session_state(body.session_id)
        except Exception:
            pass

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
async def get_messages(
    session_id: str,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Get message history for a session. Requires authentication and session ownership."""
    # Verify session belongs to current user
    result = await db.execute(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == current_user.id)
    )
    chat_session = result.scalar_one_or_none()
    if not chat_session:
        raise HTTPException(status_code=404, detail="Session not found")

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


async def _persist_memory_events(user_id: int, events: list[dict], user_query: str, db: AsyncSession):
    """Extract and persist memory data from tool call results."""
    for evt in events:
        if evt.get("tool") == "remember_user_preference":
            # Parse "已记录偏好: [tag] detail" format
            result_text = evt.get("result", "")
            if result_text.startswith("已记录偏好:"):
                inner = result_text.replace("已记录偏好:", "").strip()
                # Extract tag from brackets: [tag]
                if inner.startswith("[") and "]" in inner:
                    end = inner.index("]")
                    tag = inner[1:end]
                    if tag:
                        await upsert_preference_tag(user_id, tag, source="chat")

        elif evt.get("tool") == "log_recommendation_feedback":
            result_text = evt.get("result", "")
            interested = "感兴趣" in result_text
            # Update the latest recommendation record
            rec_result = await db.execute(
                select(RecommendationRecord)
                .where(RecommendationRecord.user_id == user_id)
                .order_by(RecommendationRecord.created_at.desc())
                .limit(1)
            )
            latest = rec_result.scalar_one_or_none()
            if latest:
                latest.accepted = interested
                await db.commit()
