import asyncio
import logging
import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import ChatMessage, ChatSession, User
from app.database.session import get_session
from app.schemas.chat import (
    MessageRequest,
    MessageResponse,
    SessionCreate,
    SessionResponse,
)
from app.services.agent_service import AgentService
from app.utils import rate_limit
from app.utils.auth import get_current_user, get_optional_user
from app.utils.context import SourcesCollector, current_sources, current_user_id
from app.utils.sse import sse_event


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/chat", tags=["chat"])

# Bounded, opaque id: no path separators, no whitespace, no unbounded length.
_VALID_SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
# The frontend generates guest ids as `guest-<random>`; requiring the prefix keeps
# an unauthenticated caller from naming a real UUID session.
_GUEST_SESSION_ID = re.compile(r"^guest-[A-Za-z0-9_-]{4,58}$")

# Upper bound on how much prior conversation is replayed to the model. The full
# session used to be re-sent on every turn with no ceiling.
MAX_HISTORY_MESSAGES = 40


def _checkpoint_thread_id(session_id: str, user: User | None) -> str:
    """Namespace the LangGraph thread id by principal.

    Was the raw client-supplied session id, which meant a guest could address
    another user's conversation state by guessing/knowing its UUID.
    """
    if user is None:
        return f"guest:{session_id}"
    return f"user:{user.id}:{session_id}"


def _error_detail(exc: Exception) -> tuple[str, str]:
    """Log an internal error and return a safe (client_detail, correlation_id).

    Raw provider/SQLAlchemy/httpx exception text was returned to clients on an
    endpoint reachable without authentication, leaking upstream hostnames, file
    paths and model ids.
    """
    ref = uuid.uuid4().hex[:12]
    logger.exception("chat stream failed (ref=%s)", ref)
    return f"生成回答时出错，请稍后重试（错误编号 {ref}）", ref


@router.post("/sessions", response_model=SessionResponse, status_code=201)
async def create_session(
    body: SessionCreate | None = None,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    # `body: SessionCreate = SessionCreate()` shared one mutable instance across
    # every request; a later mutation would have leaked between them.
    chat_session = ChatSession(title=(body.title if body else None), user_id=current_user.id)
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
    # Drop the conversation's checkpoint too, otherwise the thread lingers and a
    # later session reusing the id would resume stale state.
    try:
        await AgentService.clear_session_state(_checkpoint_thread_id(session_id, current_user))
    except Exception:
        logger.warning("Could not clear checkpoint for deleted session %s", session_id)
    return {"deleted": True}


@router.delete("/sessions")
async def delete_all_sessions(
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Delete every session of the current user (destructive, explicit action)."""
    result = await db.execute(select(ChatSession).where(ChatSession.user_id == current_user.id))
    sessions = result.scalars().all()
    for s in sessions:
        await db.delete(s)
    await db.commit()

    failed = 0
    for s in sessions:
        try:
            await AgentService.clear_session_state(_checkpoint_thread_id(s.id, current_user))
        except Exception:
            failed += 1
    if failed:
        # Reported rather than silently suppressed: stale threads make the next
        # turn re-append to old state.
        logger.warning("Could not clear %d/%d session checkpoints", failed, len(sessions))
    return {"deleted": True, "count": len(sessions), "checkpoints_failed": failed}


@router.post("/messages")
async def send_message(
    request: Request,
    body: MessageRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User | None = Depends(get_optional_user),
):
    is_guest = current_user is None

    # Every message costs a real DeepSeek call, and this endpoint is open to guests
    # by design. Without a limit, an anonymous caller can drain the API quota —
    # see app/utils/rate_limit.py. Checked before any DB or LLM work.
    rate_limit.check(request, current_user)

    # The checkpoint thread id is derived from the session id, so an unvalidated
    # client-supplied value let an unauthenticated caller name *another user's*
    # session and append to (or resume from) that conversation's state. Guests
    # must use the frontend's own `guest-…` namespace, and every thread id is
    # additionally namespaced by principal below.
    if not _VALID_SESSION_ID.match(body.session_id):
        raise HTTPException(status_code=400, detail="Invalid session_id")
    if is_guest and not _GUEST_SESSION_ID.match(body.session_id):
        raise HTTPException(
            status_code=403,
            detail="Guest sessions must use a 'guest-' session id",
        )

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

        user_msg = ChatMessage(session_id=body.session_id, role="user", content=body.content)
        db.add(user_msg)

        chat_session.updated_at = func.now()
        if not chat_session.title:
            chat_session.title = body.content.strip()[:50]

        await db.commit()

        messages_result = await db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == body.session_id)
            .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
            .limit(MAX_HISTORY_MESSAGES)
        )
        # Apply the history window in SQL. Loading every message in a long-running
        # session only to discard all but the tail wastes memory and DB work.
        history = list(reversed(messages_result.scalars().all()))
        chat_history = [{"role": m.role, "content": m.content} for m in history]
    else:
        chat_history = [{"role": "user", "content": body.content}]

    thread_id = _checkpoint_thread_id(body.session_id, current_user)

    async def generate():
        yield sse_event("metadata", {"session_id": body.session_id})

        full_response = ""
        tools_used = None
        retrieved_docs = None

        # Collects RAG citations produced inside the retrieval tool; see
        # app/utils/context.py for why a ContextVar holding a mutable object
        # is the mechanism that works across the agent's task boundaries.
        sources_collector = SourcesCollector()

        uid = current_user.id if current_user else None
        token_user = current_user_id.set(uid)
        token_sources = current_sources.set(sources_collector)
        stream_error: dict | None = None
        try:
            async for event in AgentService.run_stream(
                chat_history,
                user=current_user,
                session_id=thread_id,
                keep_context=body.keep_context,
                persona=body.persona,
                use_reader_profile=body.use_reader_profile,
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
                    yield sse_event("tool_result", data)
                elif etype == "error":
                    stream_error = data
                    break
                elif etype == "done":
                    pass
        except Exception as exc:
            detail, ref = _error_detail(exc)
            stream_error = {"detail": detail, "ref": ref}
        finally:
            # StreamingResponse can cancel this generator when a client disconnects.
            # Put checkpoint cleanup here so cancellation follows the same path.
            try:
                cleanup_task = asyncio.create_task(AgentService.clear_session_state(thread_id))
                try:
                    await asyncio.shield(cleanup_task)
                except asyncio.CancelledError:
                    # Wait for the shielded cleanup before allowing a quick retry
                    # to reuse the same checkpoint thread.
                    try:
                        await cleanup_task
                    except Exception:
                        logger.warning("Checkpoint cleanup failed during stream cancellation")
                    raise
                except Exception:
                    logger.warning(
                        "Could not clear checkpoint for thread %s; the next turn may see duplicated history",
                        thread_id,
                    )
            finally:
                current_user_id.reset(token_user)
                current_sources.reset(token_sources)

        # Citations must reach the client before the terminal frame, because the
        # client attaches them to the assistant message it builds on `done`.
        # Emitted on the failure path too: they used to be dropped whenever the
        # stream errored, even though the retrieval had already succeeded.
        sources = sources_collector.items
        if sources:
            yield sse_event("sources", {"items": sources})

        if stream_error is not None:
            # Persist whatever was produced so the question is not left without an
            # answer, then report the failure in a terminal frame.
            if not is_guest and full_response:
                db.add(
                    ChatMessage(
                        session_id=body.session_id,
                        role="assistant",
                        content=full_response + "\n\n[响应中断]",
                        tools_used=tools_used,
                        retrieved_docs=retrieved_docs,
                        sources=sources or None,
                    )
                )
                try:
                    await db.commit()
                except Exception:
                    logger.exception("Could not persist partial response")
            yield sse_event("error", stream_error)
            return

        # Save the assistant message.
        # (Memory tools persist themselves — see app/tools/memory_tools.py.)
        if is_guest:
            yield sse_event("done", {"full_response": full_response})
        else:
            try:
                assistant_msg = ChatMessage(
                    session_id=body.session_id,
                    role="assistant",
                    content=full_response,
                    tools_used=tools_used,
                    retrieved_docs=retrieved_docs,
                    sources=sources or None,
                )
                db.add(assistant_msg)
                await db.commit()

                yield sse_event("done", {"full_response": full_response})
            except Exception as exc:
                logger.exception("Post-stream persistence failed for session %s", body.session_id)
                yield sse_event("error", {"detail": _error_detail(exc)[0]})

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
            sources=m.sources,
            created_at=m.created_at.isoformat(),
        )
        for m in messages
    ]
