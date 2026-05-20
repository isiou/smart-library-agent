import logging

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import ChatMessage, ChatSession, User
from app.database.session import async_session as _bg_session
from app.database.session import get_session
from app.schemas.chat import (
    MessageRequest,
    MessageResponse,
    SessionCreate,
    SessionResponse,
)
from app.services.agent_service import AgentService
from app.services.memory_store import upsert_preference_tag
from app.services.recommendation_feedback_service import record_recommendation_feedback
from app.utils.auth import get_current_user, get_optional_user
from app.utils.context import current_user_id
from app.utils.sse import sse_event

logger = logging.getLogger(__name__)

MEMORY_TOOL_NAMES = frozenset(
    {"remember_user_preference", "log_recommendation_feedback"}
)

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
        select(ChatSession).where(
            ChatSession.id == session_id, ChatSession.user_id == current_user.id
        )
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
    result = await db.execute(
        select(ChatSession).where(ChatSession.user_id == current_user.id)
    )
    sessions = result.scalars().all()
    for s in sessions:
        await db.delete(s)
    await db.commit()
    # Also clear agent checkpoint for all user sessions
    import contextlib

    for s in sessions:
        with contextlib.suppress(Exception):
            await AgentService.clear_session_state(s.id)
    return {"deleted": True}


@router.post("/messages")
async def send_message(
    body: MessageRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User | None = Depends(get_optional_user),
):
    is_guest = current_user is None

    if not is_guest:
        result = await db.execute(
            select(ChatSession).where(
                ChatSession.id == body.session_id,
                ChatSession.user_id == current_user.id,
            )
        )
        chat_session = result.scalar_one_or_none()
        if not chat_session:
            raise HTTPException(status_code=404, detail="Session not found")

        user_msg = ChatMessage(
            session_id=body.session_id, role="user", content=body.content
        )
        db.add(user_msg)

        chat_session.updated_at = func.now()
        if not chat_session.title:
            chat_session.title = body.content.strip()[:50]

        await db.commit()

        messages_result = await db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == body.session_id)
            .order_by(ChatMessage.created_at)
        )
        history = messages_result.scalars().all()
        chat_history = [{"role": m.role, "content": m.content} for m in history]
    else:
        chat_history = [{"role": "user", "content": body.content}]

    async def generate():
        yield sse_event("metadata", {"session_id": body.session_id})

        full_response = ""
        tools_used = None
        retrieved_docs = None
        memory_events = []  # Track memory tool calls for persistence

        uid = current_user.id if current_user else None
        token = current_user_id.set(uid)
        try:
            async for event in AgentService.run_stream(
                chat_history,
                user=current_user,
                session_id=body.session_id,
                keep_context=body.keep_context,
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
                    # Capture structured args for memory tools
                    tool_name = data.get("tool", "")
                    tool_args = data.get("args", {})
                    if tool_name in MEMORY_TOOL_NAMES:
                        memory_events.append(
                            {"tool": tool_name, "result": "", "args": tool_args}
                        )
                    yield sse_event("tool_call", data)
                elif etype == "tool_result":
                    tool_name = data.get("tool", "")
                    tools_used = (
                        tools_used or ""
                    ) + f"\n[{tool_name}]\n{data.get('content', '')}"
                    if tool_name == "search_knowledge_base":
                        retrieved_docs = data.get("content")
                    yield sse_event("tool_result", data)
                elif etype == "error":
                    yield sse_event("error", data)
                    return
                elif etype == "done":
                    pass
        except Exception as e:
            yield sse_event("error", {"detail": str(e)})
            return
        finally:
            current_user_id.reset(token)

        # Persist memory events, clear checkpoint, save assistant message
        if is_guest:
            yield sse_event("done", {"full_response": full_response})
        else:
            try:
                await _persist_memory_events(
                    current_user.id, memory_events, body.content
                )

                import contextlib

                with contextlib.suppress(Exception):
                    await AgentService.clear_session_state(body.session_id)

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
            except Exception as e:
                logger.exception(
                    "Post-stream persistence failed for session %s", body.session_id
                )
                yield sse_event(
                    "error",
                    {"detail": "Response generated but persistence failed: " + str(e)},
                )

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
        select(ChatSession).where(
            ChatSession.id == session_id, ChatSession.user_id == current_user.id
        )
    )
    chat_session = result.scalar_one_or_none()
    if not chat_session:
        raise HTTPException(status_code=404, detail="Session not found")

    result = await db.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.created_at)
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


async def _persist_memory_events(
    user_id: int, events: list[dict], user_query: str
) -> None:
    """Extract and persist memory data from structured tool call arguments.

    Uses fresh database sessions internally — safe to call after a long-running stream.
    """
    for evt in events:
        tool_name = evt.get("tool", "")
        tool_args = evt.get("args", {})

        if tool_name == "remember_user_preference":
            tag = tool_args.get("tag", "")
            if tag:
                await upsert_preference_tag(user_id, tag, source="chat")

        elif tool_name == "log_recommendation_feedback":
            interested = (
                tool_args.get("interested", True)
                if isinstance(tool_args, dict)
                else True
            )
            book_title = (
                tool_args.get("book_title", "") if isinstance(tool_args, dict) else ""
            )
            async with _bg_session() as fresh_db:
                matched_existing = await record_recommendation_feedback(
                    fresh_db, user_id, book_title, interested
                )
                if not matched_existing:
                    logger.warning(
                        "Stored unmatched recommendation feedback for book_title=%r user_id=%s",
                        book_title,
                        user_id,
                    )
