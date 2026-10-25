"""对话端点：会话管理、SSE 流式消息（含游客路径）与历史读取。"""

import asyncio
import contextlib
import logging
import re
import time
import uuid

import anyio
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import ChatMessage, ChatSession, User
from app.database.session import get_session
from app.schemas.chat import (
    AttachmentResponse,
    MessageRequest,
    MessageResponse,
    SessionCreate,
    SessionResponse,
)
from app.services import attachment_service, chat_title_service
from app.services.agent_service import AgentService
from app.utils import rate_limit
from app.utils.auth import get_current_user, get_optional_user
from app.utils.context import SourcesCollector, current_sources, current_user_id
from app.utils.datetimes import as_utc_iso
from app.utils.sse import sse_event


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/chat", tags=["chat"])

# 有界的、无结构的 id：不含路径分隔符与空白，长度也封顶。
_VALID_SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
# 前端生成的游客 id 形如 `guest-<random>`；强制这个前缀可以避免未登录调用方
# 拿真实会话的 UUID 当自己的会话 id。
_GUEST_SESSION_ID = re.compile(r"^guest-[A-Za-z0-9_-]{4,58}$")

#: 回放给模型的历史消息条数上限。没有它，每一轮都会把整段会话无界重发。
MAX_HISTORY_MESSAGES = 40

#: 单个附件的原始字节上限。抽取后的文本另有 `attachment_service.MAX_ATTACHMENT_CHARS` 上限。
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024


def _checkpoint_thread_id(session_id: str, user: User | None) -> str:
    """按主体给 LangGraph 的 thread id 加命名空间。

    不加命名空间时 thread id 就是客户端传来的裸会话 id，游客只要知道（或猜到）
    别人的 UUID，就能操作那个人的会话状态。
    """
    if user is None:
        return f"guest:{session_id}"
    return f"user:{user.id}:{session_id}"


def _attachment_owner(user: User | None, session_id: str | None) -> str:
    """附件归属键。登录用户只认账号，游客只认可校验过的游客会话。"""
    if user is not None:
        return f"user:{user.id}"
    return f"guest:{session_id}"


def _error_detail(exc: Exception) -> tuple[str, str]:
    """记录内部错误，返回可安全外传的 (客户端说明, 关联编号)。

    provider / SQLAlchemy / httpx 的原始异常文本不能外传：这是一个无需认证即可
    访问的端点 —— 上游主机名、文件路径、模型 id 都会随之泄露。
    """
    ref = uuid.uuid4().hex[:12]
    logger.exception("chat stream failed (ref=%s)", ref)
    return f"生成回答时出错，请稍后重试（错误编号 {ref}）", ref


def _tool_step_summary(content: str) -> str:
    """工具结果的一行人类可读摘要，唯一来源在后端。

    前端只渲染这个摘要，不渲染原始返回 —— 原始返回是给模型的检索上下文，
    带 `[参考 N] (相关度)` 这类内部标记。摘要随 `tool_result` 帧下发，也随
    `chat_messages.tool_steps` 落库，供刷新后的历史回放。

    否定判定只看第一行，并要求否定词出现在首句开头若干字内：正文里出现
    「暂无简介」这类字段值，不能把一次成功的检索说成没有结果。
    """
    text = (content or "").strip()
    if not text:
        return "已完成"
    head = text.splitlines()[0]
    if re.match(
        r"^(?:Error:|[^，。；]{0,24}(?:失败|错误)[：:]|无法(?:记录|保存)|未能完成|.*需要登录后使用)",
        head,
    ):
        return "本次未能完成"
    if re.match(
        r"^[^，。；]{0,24}(?:未找到|未在|没有找到|暂时没有找到|未发现|暂无|暂未|目前没有)",
        head,
    ):
        return "没有找到匹配内容"
    count = len(re.findall(r"(?:^|\n)-\s*《", text))
    if count:
        return f"找到 {count} 条结果"
    return "已完成"


async def _settle_title(
    task: asyncio.Task,
    first_message: str,
    chat_session: ChatSession,
    db: AsyncSession,
) -> str:
    """等标题任务落地（有界等待），写库并返回最终标题。

    超时或失败一律退回 `chat_title_service.fallback_title()`，所以标题永不为空；
    写库失败只记日志 —— 标题是装饰性信息，不该让一轮已经答完的对话变成失败。
    """
    try:
        title = await asyncio.wait_for(task, timeout=chat_title_service.TITLE_WAIT_SECONDS)
    except Exception:
        # TimeoutError 也走这里：超时会取消这个任务，然后退回首句截断。
        logger.warning("会话标题未就绪，改用首句截断")
        title = ""
    title = (title or "").strip() or chat_title_service.fallback_title(first_message)
    try:
        chat_session.title = title
        await db.commit()
    except Exception:
        # 回滚：不清掉失败的事务状态时，同一会话上紧接着的助手消息 commit 会直接失败，
        # 一条装饰性信息就把整轮回答拖没了。
        with contextlib.suppress(Exception):
            await db.rollback()
        logger.exception("会话标题写库失败")
    return title


@router.post("/sessions", response_model=SessionResponse, status_code=201)
async def create_session(
    body: SessionCreate | None = None,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    # `body: SessionCreate = SessionCreate()` 会让所有请求共用同一个可变实例，
    # 之后任何一次修改都会串到别的请求上。
    chat_session = ChatSession(title=(body.title if body else None), user_id=current_user.id)
    session.add(chat_session)
    await session.commit()
    await session.refresh(chat_session)
    return SessionResponse(
        id=chat_session.id,
        title=chat_session.title,
        created_at=as_utc_iso(chat_session.created_at) or "",
        updated_at=as_utc_iso(chat_session.updated_at) or "",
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
            created_at=as_utc_iso(s.created_at) or "",
            updated_at=as_utc_iso(s.updated_at) or "",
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
    # 连会话的 checkpoint 一起删掉，否则线程会残留，之后复用同一 id 的会话
    # 会从过期状态继续。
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
    """删除当前用户的全部会话（破坏性操作，需显式触发）。"""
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
        # 上报而不是静默吞掉：残留的线程会让下一轮把历史重复追加。
        logger.warning("Could not clear %d/%d session checkpoints", failed, len(sessions))
    return {"deleted": True, "count": len(sessions), "checkpoints_failed": failed}


@router.post("/attachments", response_model=AttachmentResponse)
async def upload_attachment(
    request: Request,
    file: UploadFile = File(...),
    session_id: str | None = Form(default=None),
    current_user: User | None = Depends(get_optional_user),
):
    """上传附件并抽取纯文本。

    与对话一致地对游客开放，因此同样受限流约束 —— 解析 PDF 是 CPU 活，
    不限流的话匿名调用方可以拿它打满 CPU。抽取本身走 `asyncio.to_thread`，
    它是同步的 CPU 密集操作，直接在事件循环里跑会卡住所有并发请求。

    附件按上传者归属：登录用户绑定账号，游客绑定校验过的会话 id。
    发送时归属不符会按「无附件」处理，避免换号后读到上一位用户的文件。
    """
    rate_limit.check(request, current_user)

    if current_user is None and (not session_id or not _GUEST_SESSION_ID.match(session_id)):
        raise HTTPException(status_code=422, detail="游客上传附件需要有效的会话 ID")

    # 按上限 +1 字节读，而不是 `await file.read()`：后者会把整个请求体读进内存之后
    # 才比较大小，没有体积上限的客户端可以先把进程内存打满。超出的部分直接丢掉。
    data = await file.read(MAX_ATTACHMENT_BYTES + 1)
    if not data:
        raise HTTPException(status_code=422, detail="文件是空的")
    if len(data) > MAX_ATTACHMENT_BYTES:
        limit_mb = MAX_ATTACHMENT_BYTES // 1024 // 1024
        raise HTTPException(status_code=413, detail=f"文件过大，上限 {limit_mb} MB")

    try:
        text = await asyncio.to_thread(attachment_service.extract_text, file.filename or "", data)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception:
        logger.exception("附件抽取失败: %s", file.filename)
        raise HTTPException(status_code=422, detail="这个文件无法解析") from None

    owner = _attachment_owner(current_user, session_id)
    return attachment_service.put(file.filename or "附件", text, owner=owner)


@router.post("/messages")
async def send_message(
    request: Request,
    body: MessageRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User | None = Depends(get_optional_user),
):
    is_guest = current_user is None

    # 每条消息都会真实调用 DeepSeek，而这个端点按产品设计对游客开放。没有限流时，
    # 匿名调用方可以把 API 额度刷光 —— 见 app/utils/rate_limit.py。
    # 这里在任何数据库或 LLM 操作之前检查。
    rate_limit.check(request, current_user)

    # checkpoint 的 thread id 由会话 id 推导，所以未校验的客户端输入会让未登录
    # 调用方指到别人的会话，并往那个会话的状态里追加内容（或从它继续）。
    # 游客必须使用前端自带的 `guest-…` 命名空间，而且下面每个 thread id 还会
    # 再按主体加一层命名空间。
    if not _VALID_SESSION_ID.match(body.session_id):
        raise HTTPException(status_code=400, detail="Invalid session_id")
    if is_guest and not _GUEST_SESSION_ID.match(body.session_id):
        raise HTTPException(
            status_code=403,
            detail="Guest sessions must use a 'guest-' session id",
        )

    # 附件在这里解析一次，之后整轮都用这份文本。id 不存在（过期或伪造）时按
    # 「没有附件」处理并明确告知前端，而不是静默丢掉 —— 用户会以为文件传上去了。
    # 必须在写用户消息之前取，那条记录要带上附件名。
    attachment = attachment_service.get(
        body.attachment_id,
        owner=_attachment_owner(current_user, body.session_id),
    )
    if body.attachment_id and attachment is None:
        logger.info("附件 %s 不存在、已过期或不属于当前用户，本轮按无附件处理", body.attachment_id)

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
            session_id=body.session_id,
            role="user",
            content=body.content,
            attachment_name=attachment["name"] if attachment else None,
        )
        db.add(user_msg)

        chat_session.updated_at = func.now()

        await db.commit()

        messages_result = await db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == body.session_id)
            .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
            .limit(MAX_HISTORY_MESSAGES)
        )
        # 历史窗口在 SQL 里截取：长会话里把全部消息读出来再丢掉除尾部以外的部分，
        # 既浪费内存也浪费数据库开销。
        history = list(reversed(messages_result.scalars().all()))
        chat_history = [{"role": m.role, "content": m.content} for m in history]
    else:
        chat_history = [{"role": "user", "content": body.content}]

    thread_id = _checkpoint_thread_id(body.session_id, current_user)

    # 标题由模型生成，与回答并发：生成一次约 0.5–1.5 秒，串在回答之前会直接
    # 抬高首字延迟；并发跑则通常被回答本身的时间覆盖掉。入库与告知前端在回合末尾
    # （见 `_settle_title`），所以失败也不会影响这一轮回答。
    # 游客的会话不落库，没有标题可存，因此这里只对已登录用户启动。
    title_task: asyncio.Task | None = None
    if not is_guest and not chat_session.title:
        title_task = asyncio.create_task(chat_title_service.generate_session_title(body.content))

    async def generate():
        full_response = ""
        full_reasoning = ""
        reasoning_seconds: int | None = None
        reasoning_started_at: float | None = None
        tool_steps: list[dict] = []

        # 末尾只做发帧，副作用收在 `_settle_turn` 里：正常结束、流内出错与客户端
        # 断开三条路径都要走到同一个幂等收口。
        finalized = False
        loop_completed = False
        title = ""
        sources: list[dict] = []
        persist_error: str | None = None

        async def _settle_turn(*, partial: bool) -> None:
            """收口标题并落库这一轮的内容；重复调用只做一次。

            `partial` 为 true 表示这不是完整回答（流内出错或客户端提前断开）。
            这种情况下一个字都没有产出时不写空消息，但标题仍然要收口 ——
            侧栏里一条永远叫「新对话」的会话比一条没有回答的记录更糟。
            """
            nonlocal finalized, title, sources, persist_error, reasoning_seconds
            if finalized:
                return
            finalized = True

            sources = sources_collector.items
            if title_task is not None:
                title = await _settle_title(title_task, body.content, chat_session, db)

            if is_guest:
                return
            # 零产出（模型一个字都没回、也没有工具调用）不落库：正常结束时它会变成
            # 一条空气泡，提前断开时也没有可保留的内容。
            if not full_response and not tool_steps:
                return
            # 断开发生在「思考结束」事件之前时，服务端还没来得及给出权威时长；
            # 用本轮首个思考分片到现在的时间补一个，刷新后仍能显示「已思考（N 秒）」。
            if reasoning_seconds is None and full_reasoning and reasoning_started_at is not None:
                reasoning_seconds = max(1, round(time.monotonic() - reasoning_started_at))

            content = full_response + ("\n\n[响应中断]" if partial else "")
            try:
                db.add(
                    ChatMessage(
                        session_id=body.session_id,
                        role="assistant",
                        content=content,
                        tool_steps=tool_steps or None,
                        sources=sources or None,
                        reasoning=full_reasoning or None,
                        reasoning_seconds=reasoning_seconds,
                    )
                )
                await db.commit()
            except Exception as exc:
                logger.exception("Post-stream persistence failed for session %s", body.session_id)
                persist_error = _error_detail(exc)[0]

        # 收集检索工具产出的 RAG 引用；ContextVar 持有可变对象之所以能跨 Agent 的
        # 任务边界生效，见 app/utils/context.py。
        sources_collector = SourcesCollector()

        uid = current_user.id if current_user else None
        token_user = current_user_id.set(uid)
        token_sources = current_sources.set(sources_collector)
        stream_error: dict | None = None
        try:
            # 元数据帧也在 try 里发：如果在第一个 yield 上就断开，finally 仍然要
            # 收口标题任务，否则它就成了没人取消的孤儿任务。
            yield sse_event("metadata", {"session_id": body.session_id})

            async for event in AgentService.run_stream(
                chat_history,
                user=current_user,
                session_id=thread_id,
                keep_context=body.keep_context,
                persona=body.persona,
                use_reader_profile=body.use_reader_profile,
                deep_think=body.deep_think,
                web_search=body.web_search,
                attachment=attachment,
            ):
                etype = event.get("type", "")
                data = event.get("data", {})

                if etype == "metadata":
                    yield sse_event("metadata", {"session_id": body.session_id, **data})
                elif etype == "token":
                    text = data.get("text", "")
                    full_response += text
                    yield sse_event("token", {"text": text})
                elif etype == "reasoning":
                    # 思考内容与回答分开走：前端把它渲染成「已思考」折叠块。
                    if reasoning_started_at is None:
                        reasoning_started_at = time.monotonic()
                    full_reasoning += data.get("text", "")
                    yield sse_event("reasoning", {"text": data.get("text", "")})
                elif etype == "tool_call":
                    yield sse_event("tool_call", data)
                elif etype == "tool_result":
                    summary = _tool_step_summary(data.get("content", ""))
                    tool_steps.append(
                        {
                            "tool": data.get("tool", ""),
                            "status": "done",
                            "summary": summary,
                        }
                    )
                    # 原始 content 不下发 —— 那是给模型的检索上下文，含内部标记；
                    # 前端渲染摘要与「参考来源」，不需要原文。
                    payload = {k: v for k, v in data.items() if k != "content"}
                    payload["summary"] = summary
                    yield sse_event("tool_result", payload)
                elif etype == "error":
                    stream_error = data
                    break
                elif etype == "done":
                    # 服务端算出的思考时长（权威值，会落库），随终止帧带回来。
                    reasoning_seconds = data.get("reasoning_seconds")
            loop_completed = True
        except Exception as exc:
            detail, ref = _error_detail(exc)
            stream_error = {"detail": detail, "ref": ref}
        finally:
            # 客户端断开时 StreamingResponse 会取消这个生成器；把 checkpoint 清理
            # 放在这里，取消走的就是同一条路径。
            try:
                cleanup_task = asyncio.create_task(AgentService.clear_session_state(thread_id))
                # anyio 的取消作用域会在每个 await 上重复投递 CancelledError。
                # `asyncio.shield` 只保护「内层任务不被取消」；一旦在 recovery 分支里
                # 再 `await cleanup_task`，它就成为当前任务的 _fut_waiter，下一次取消
                # 会把清理任务本身杀掉。shield 住整个作用域才真的跑得完。
                try:
                    with anyio.CancelScope(shield=True):
                        await cleanup_task
                except Exception:
                    logger.warning(
                        "Could not clear checkpoint for thread %s; the next turn may see duplicated history",
                        thread_id,
                    )
            finally:
                current_user_id.reset(token_user)
                current_sources.reset(token_sources)
                if not loop_completed:
                    # 客户端断开或任务被取消时，GeneratorExit / CancelledError 从循环里的
                    # 某个 yield 抛出，末尾的发帧与落库一步都走不到：这条提问会留下一段
                    # 永不落库的回答，标题任务也成了没人收口的孤儿任务（侧栏永远显示
                    # 「新对话」）。这里补一次收口，且必须在屏蔽取消的作用域里等待 ——
                    # 真实断开走的是 anyio 取消，不屏蔽时会连收口任务一起被杀掉。
                    settle_task = asyncio.create_task(_settle_turn(partial=True))
                    try:
                        with anyio.CancelScope(shield=True):
                            await settle_task
                    except Exception:
                        logger.exception("Aborted turn finalization failed for %s", thread_id)

        # 先做完所有有副作用的事，再发帧：中途被断开时落库已经发生，不会像把落库
        # 放在最后一个 yield 之后那样整个跳过。这里同样屏蔽取消：循环跑完之后、
        # 标题的有界等待期间仍可能断开。
        with anyio.CancelScope(shield=True):
            await _settle_turn(partial=stream_error is not None)

        # 标题必须在 `done` 之前发出：前端在终结帧里把它写回会话列表。
        # 失败路径同样发 —— 标题已经生成并入库了，没有理由丢掉。
        if title:
            yield sse_event("title", {"session_id": body.session_id, "title": title})

        # 引用必须先于终止帧到达客户端：客户端在 `done` 里把引用挂到它构建的助手
        # 消息上。失败路径同样要发，否则「检索成功但回答失败」时引用被丢掉。
        if sources:
            yield sse_event("sources", {"items": sources})

        if stream_error is not None:
            yield sse_event("error", stream_error)
            return

        if persist_error is not None:
            yield sse_event("error", {"detail": persist_error})
            return

        # 记忆工具自己落库（见 app/tools/memory_tools.py），这里不要再加一层按工具名拦截。
        if is_guest:
            yield sse_event("done", {"full_response": full_response})
        else:
            # 终止帧带上权威的思考时长：前端自己按帧计时会有网络抖动，
            # 落库的值才是刷新后要显示的那个。
            yield sse_event(
                "done",
                {
                    "full_response": full_response,
                    "reasoning_seconds": reasoning_seconds,
                },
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
    """读取某会话的消息历史；需要认证且必须是会话所有者。"""
    result = await db.execute(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == current_user.id)
    )
    chat_session = result.scalar_one_or_none()
    if not chat_session:
        raise HTTPException(status_code=404, detail="Session not found")

    # `created_at` 是 SQLite 的 CURRENT_TIMESTAMP，只有秒级精度：同一秒内写入的
    # 用户消息与助手消息必须再按主键定序，否则回放顺序会随机颠倒。
    # 历史窗口查询（上面）用的正是同一条 (created_at, id) 次序。
    result = await db.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.created_at, ChatMessage.id)
    )
    messages = result.scalars().all()
    return [
        MessageResponse(
            id=m.id,
            session_id=m.session_id,
            role=m.role,
            content=m.content,
            tool_steps=m.tool_steps,
            sources=m.sources,
            attachment_name=m.attachment_name,
            reasoning=m.reasoning,
            reasoning_seconds=m.reasoning_seconds,
            created_at=as_utc_iso(m.created_at) or "",
        )
        for m in messages
    ]
