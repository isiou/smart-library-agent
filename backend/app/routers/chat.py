"""对话端点与会话管理"""

import asyncio
import contextlib
import logging
import re
import time
import uuid
from urllib.parse import quote

import anyio
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import (
    DEEPSEEK_REASONING_EFFORT,
    MAX_ATTACHMENT_BYTES,
    MAX_ATTACHMENT_TOTAL_BYTES,
    MAX_ATTACHMENTS_PER_MESSAGE,
)
from app.database.models import ChatMessage, ChatSession, User
from app.database.session import get_session
from app.schemas.chat import (
    AttachmentResponse,
    ChatCapabilities,
    MessageRequest,
    MessageResponse,
    PinSessionsRequest,
    SessionCreate,
    SessionIdsRequest,
    SessionResponse,
    SessionUpdate,
)
from app.services import attachment_service, chat_title_service
from app.services.agent_service import AgentService
from app.services.llm_factory import thinking_available, vision_available
from app.services.web_image_service import image_file as web_image_file
from app.utils import rate_limit
from app.utils.auth import get_current_user, get_optional_user
from app.utils.context import (
    CardCollector,
    SourcesCollector,
    current_cards,
    current_question,
    current_sources,
    current_user_id,
    current_user_role,
    web_search_allowed,
)
from app.utils.datetimes import as_local_iso, now_local_naive
from app.utils.sse import sse_event


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/chat", tags=["chat"])


@router.get("/capabilities", response_model=ChatCapabilities)
async def chat_capabilities():
    """查询对话页支持的输入能力

    Returns:
        处理结果
    """
    thinking = thinking_available()
    return ChatCapabilities(
        thinking_enabled=thinking,
        reasoning_effort=DEEPSEEK_REASONING_EFFORT if thinking else None,
        image_input=vision_available(),
        max_attachments=MAX_ATTACHMENTS_PER_MESSAGE,
    )


@router.get("/web-images/{image_id}")
async def get_web_image(image_id: str):
    """按内容哈希读取网页图片缓存

    Args:
        image_id: 文本结果

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    found = web_image_file(image_id)
    if found is None:
        raise HTTPException(status_code=404, detail="图片不存在")
    path, media_type = found
    return FileResponse(
        path,
        media_type=media_type,
        headers={
            "Cache-Control": "public, max-age=604800, immutable",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "inline",
            "Referrer-Policy": "no-referrer",
        },
    )


# 限制缓存标识为无路径分隔符的有界字符串
_VALID_SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_GUEST_SESSION_ID = re.compile(r"^guest-[A-Za-z0-9_-]{4,58}$")
_CATALOG_FAILURE_RE = re.compile(
    r"^在线目录(?:暂时不可用|请求超时|拒绝了本次请求|返回了无法(?:识别|解析)的|检索失败|没有返回)"
)

# 回放给模型的历史消息条数上限
MAX_HISTORY_MESSAGES = 40


def _checkpoint_thread_id(session_id: str, user: User | None) -> str:
    """按主体命名空间化会话线程标识"""
    if user is None:
        return f"guest:{session_id}"
    return f"user:{user.id}:{session_id}"


def _attachment_owner(user: User | None, session_id: str | None) -> str:
    """生成附件归属标识"""
    if user is not None:
        return f"user:{user.id}"
    return f"guest:{session_id}"


def _error_detail(
    exc: Exception,
    *,
    action: str = "chat stream failed",
    message: str = "生成回答时出错，请稍后重试",
) -> tuple[str, str]:
    """记录内部错误并返回安全提示"""
    ref = uuid.uuid4().hex[:12]
    logger.exception("%s (ref=%s)", action, ref)
    return f"{message}（错误编号 {ref}）", ref


_CITED_TITLE_RE = re.compile(r"《([^》]+)》")

_ORDER_TITLE_DECORATION = str.maketrans(
    "", "", "《》〈〉「」『』()（）[]【】 \t\u3000：:，,。.、·・；;！!？?—–-_/第版"
)


def _normalize_order_title(value: str) -> str:
    """归一化题名用于匹配"""
    return (value or "").translate(_ORDER_TITLE_DECORATION).lower()


def _title_matches_order(cited_title: str, card_title: str) -> bool:
    """判断引用题名与卡片题名是否匹配"""
    left = _normalize_order_title(cited_title)
    right = _normalize_order_title(card_title)
    if not left or not right:
        return False
    if left == right:
        return True
    shorter, longer = (left, right) if len(left) <= len(right) else (right, left)
    return len(shorter) >= 4 and shorter in longer


def _prioritize_cited_books(cards: list[dict], answer: str) -> list[dict]:
    """按引用顺序前置推荐候选"""
    cited = _CITED_TITLE_RE.findall(answer or "")
    if not cited:
        return cards
    for card in cards:
        if card.get("mode") != "recommend":
            continue

        def rank(item: dict) -> int:
            """rank信息

            Args:
                item: 字典结果

            Returns:
                整数结果
            """
            title = item.get("title") or ""
            for index, cited_title in enumerate(cited):
                if _title_matches_order(cited_title, title):
                    return index
            return len(cited)

        card["items"] = sorted(card.get("items", []), key=rank)
        card["featured_count"] = sum(1 for item in card["items"] if rank(item) < len(cited))
    return cards


def _tool_result_status(summary: str) -> str:
    """生成工具结果的机器状态"""
    if summary == "本次未能完成" or summary.startswith("在线目录"):
        return "failed"
    return "done"


def _tool_step_summary(content: str) -> str:
    """生成工具结果摘要"""
    text = (content or "").strip()
    if not text:
        return "已完成"
    head = text.splitlines()[0]
    if _CATALOG_FAILURE_RE.match(head):
        if "检索失败" in head:
            return "在线目录检索失败"
        if "超时" in head:
            return "在线目录响应超时"
        if "拒绝" in head:
            return "在线目录拒绝请求"
        # 响应格式错误与无法识别同属服务异常
        if "无法识别" in head or "无法解析" in head:
            return "在线目录响应异常"
        return "在线目录暂不可用"
    if re.match(
        r"^(?:Error:|[^，。；]{0,24}(?<!《)(?:失败|错误|出错)(?=[，。；、:：\s]|$)"
        r"|无法(?:记录|保存)|未能完成"
        r"|.*需要登录后使用|[^，。；]{0,24}(?:未启用|暂不可用|暂时不可用|尚未启用))",
        head,
    ):
        return "本次未能完成"
    if re.match(
        r"^[^，。；]{0,24}(?:未找到|未在|没有找到|暂时没有|未发现|暂无|暂未|目前没有)",
        head,
    ):
        return "没有找到匹配内容"
    count = len(re.findall(r"(?:^|\n)(?:-\s*(?:《|\[)|\d{1,2}\.\s+\S)", text))
    if count:
        return f"找到 {count} 条结果"
    return "已完成"


async def _settle_title(
    task: asyncio.Task,
    first_message: str,
    chat_session: ChatSession,
    db: AsyncSession,
) -> str:
    """等待标题任务完成并落库"""
    try:
        title = await asyncio.wait_for(task, timeout=chat_title_service.TITLE_WAIT_SECONDS)
    except Exception:
        # 超时任务取消后回退首句截断
        logger.warning("会话标题未就绪，改用首句截断")
        title = ""
    title = (title or "").strip() or chat_title_service.fallback_title(first_message)
    try:
        chat_session.title = title
        await db.commit()
    except Exception:
        with contextlib.suppress(Exception):
            await db.rollback()
        logger.exception("会话标题写库失败")
    return title


def _session_response(chat_session: ChatSession) -> SessionResponse:
    """构造会话响应"""
    return SessionResponse(
        id=chat_session.id,
        title=chat_session.title,
        created_at=as_local_iso(chat_session.created_at) or "",
        updated_at=as_local_iso(chat_session.updated_at) or "",
        pinned=bool(chat_session.pinned),
    )


@router.post("/sessions", response_model=SessionResponse, status_code=201)
async def create_session(
    body: SessionCreate | None = None,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """新建会话

    Args:
        body: 参数值
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果
    """
    chat_session = ChatSession(title=(body.title if body else None), user_id=current_user.id)
    session.add(chat_session)
    await session.commit()
    await session.refresh(chat_session)
    return _session_response(chat_session)


@router.get("/sessions", response_model=list[SessionResponse])
async def list_sessions(
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """列出当前用户的会话

    Args:
        session: 会话参数
        current_user: 参数值

    Returns:
        处理结果
    """
    result = await session.execute(
        select(ChatSession)
        .where(ChatSession.user_id == current_user.id)
        .order_by(ChatSession.pinned.desc(), ChatSession.updated_at.desc())
    )
    return [_session_response(row) for row in result.scalars().all()]


@router.patch("/sessions/{session_id}", response_model=SessionResponse)
async def update_session(
    session_id: str,
    body: SessionUpdate,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """重命名或置顶会话

    Args:
        session_id: 文本结果
        body: 参数值
        db: 参数值
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    values: dict = {}
    if body.title is not None:
        values["title"] = body.title
    if body.pinned is not None:
        values["pinned"] = body.pinned
    if not values:
        raise HTTPException(status_code=400, detail="没有可更新的字段")
    values["updated_at"] = ChatSession.updated_at
    result = await db.execute(
        update(ChatSession)
        .where(ChatSession.id == session_id, ChatSession.user_id == current_user.id)
        .values(**values)
    )
    if not result.rowcount:
        raise HTTPException(status_code=404, detail="会话不存在")
    await db.commit()
    row = (
        await db.execute(
            select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == current_user.id)
        )
    ).scalar_one()
    return _session_response(row)


@router.post("/sessions/batch-pin")
async def batch_pin_sessions(
    body: PinSessionsRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """批量修改会话置顶状态

    Args:
        body: 参数值
        db: 参数值
        current_user: 参数值

    Returns:
        处理结果
    """
    result = await db.execute(
        update(ChatSession)
        .where(ChatSession.user_id == current_user.id, ChatSession.id.in_(body.session_ids))
        .values(pinned=body.pinned, updated_at=ChatSession.updated_at)
    )
    await db.commit()
    return {"updated": int(result.rowcount or 0)}


@router.post("/sessions/batch-delete")
async def batch_delete_sessions(
    body: SessionIdsRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """批量删除当前用户的会话

    Args:
        body: 参数值
        db: 参数值
        current_user: 参数值

    Returns:
        处理结果
    """
    count, checkpoints_failed = await _delete_owned_sessions(db, current_user, body.session_ids)
    return {"deleted": True, "count": count, "checkpoints_failed": checkpoints_failed}


async def _delete_owned_sessions(
    db: AsyncSession, current_user: User, session_ids: list[str]
) -> tuple[int, int]:
    """删除指定会话并返回清理统计"""
    if not session_ids:
        return 0, 0
    result = await db.execute(
        select(ChatSession.id).where(
            ChatSession.user_id == current_user.id,
            ChatSession.id.in_(session_ids),
        )
    )
    owned = list(result.scalars().all())
    if not owned:
        return 0, 0
    attachment_keys = await attachment_service.storage_keys_for_sessions(db, owned)
    remote_file_ids = await attachment_service.file_ids_for_sessions(db, owned)
    # 先删消息以满足外键约束
    await db.execute(delete(ChatMessage).where(ChatMessage.session_id.in_(owned)))
    await db.execute(
        delete(ChatSession).where(
            ChatSession.user_id == current_user.id,
            ChatSession.id.in_(owned),
        )
    )
    await db.commit()
    await asyncio.to_thread(attachment_service.delete_files, attachment_keys)
    await attachment_service.delete_remote_files(remote_file_ids)
    failed = 0
    for session_id in owned:
        try:
            await AgentService.clear_session_state(_checkpoint_thread_id(session_id, current_user))
        except Exception:
            failed += 1
    if failed:
        logger.warning("清理会话检查点失败 %d/%d", failed, len(owned))
    return len(owned), failed


@router.delete("/sessions/{session_id}")
async def delete_session(
    session_id: str,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """删除单个会话及其关联数据

    Args:
        session_id: 文本结果
        db: 参数值
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    result = await db.execute(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == current_user.id)
    )
    chat_session = result.scalar_one_or_none()
    if not chat_session:
        raise HTTPException(status_code=404, detail="会话不存在")
    await _delete_owned_sessions(db, current_user, [session_id])
    return {"deleted": True}


@router.delete("/sessions")
async def delete_all_sessions(
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """删除当前用户的全部会话

    Args:
        db: 参数值
        current_user: 参数值

    Returns:
        处理结果
    """
    result = await db.execute(select(ChatSession.id).where(ChatSession.user_id == current_user.id))
    session_ids = list(result.scalars().all())
    count, checkpoints_failed = await _delete_owned_sessions(db, current_user, session_ids)
    return {"deleted": True, "count": count, "checkpoints_failed": checkpoints_failed}


@router.post("/attachments", response_model=AttachmentResponse)
async def upload_attachment(
    request: Request,
    file: UploadFile = File(...),
    session_id: str | None = Form(default=None),
    db: AsyncSession = Depends(get_session),
    current_user: User | None = Depends(get_optional_user),
):
    """上传对话附件

    Args:
        request: 请求参数
        file: 文件参数
        session_id: 参数值
        db: 参数值
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    rate_limit.check(request, current_user)

    if current_user is None and (not session_id or not _GUEST_SESSION_ID.match(session_id)):
        raise HTTPException(status_code=422, detail="游客上传附件需要有效的会话 ID")

    data = await file.read(MAX_ATTACHMENT_BYTES + 1)
    if not data:
        raise HTTPException(status_code=422, detail="文件是空的")
    if len(data) > MAX_ATTACHMENT_BYTES:
        limit_mb = MAX_ATTACHMENT_BYTES // 1024 // 1024
        raise HTTPException(status_code=413, detail=f"文件过大，上限 {limit_mb} MB")

    try:
        prepared = await asyncio.to_thread(attachment_service.prepare, file.filename or "", data)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception:
        logger.exception("附件解析失败: %s", file.filename)
        raise HTTPException(status_code=422, detail="这个文件无法解析") from None

    if prepared["kind"] == "image" and not vision_available():
        raise HTTPException(
            status_code=422,
            detail="当前对话模型不支持读取图片，请改用文本、PDF 或 Word 文件",
        )

    owner = _attachment_owner(current_user, session_id)
    try:
        saved = await attachment_service.save_upload(
            db,
            prepared=prepared,
            data=data,
            owner=owner,
            user_id=current_user.id if current_user is not None else None,
            session_id=session_id if current_user is None else None,
        )
    except Exception:
        logger.exception("附件保存失败: %s", file.filename)
        raise HTTPException(status_code=500, detail="附件保存失败，请稍后重试") from None

    await attachment_service.cleanup_orphans(db)
    return saved


@router.get("/attachments/{attachment_id}")
async def download_attachment(
    attachment_id: str,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """下载本人上传的附件原件

    Args:
        attachment_id: 文本结果
        db: 参数值
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    record = await attachment_service.get_for_download(db, attachment_id, user_id=current_user.id)
    if record is None:
        raise HTTPException(status_code=404, detail="附件不存在")
    filename = quote(record["name"] or "附件")
    return Response(
        content=record["data"],
        media_type=record["mime"],
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/messages")
async def send_message(
    request: Request,
    body: MessageRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User | None = Depends(get_optional_user),
):
    """发送消息并以流式返回回答

    Args:
        request: 请求参数
        body: 参数值
        db: 参数值
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    is_guest = current_user is None

    rate_limit.check(request, current_user)

    if not _VALID_SESSION_ID.match(body.session_id):
        raise HTTPException(status_code=400, detail="会话标识格式无效")
    if is_guest and not _GUEST_SESSION_ID.match(body.session_id):
        raise HTTPException(
            status_code=403,
            detail="游客会话必须以 guest- 开头",
        )

    # 在路由层强制功能开关
    if body.deep_think and not thinking_available():
        raise HTTPException(status_code=422, detail="深度思考未启用")

    requested_ids = list(dict.fromkeys(body.attachment_ids))
    if len(requested_ids) > MAX_ATTACHMENTS_PER_MESSAGE:
        raise HTTPException(
            status_code=422,
            detail=f"一条消息最多带 {MAX_ATTACHMENTS_PER_MESSAGE} 个附件",
        )

    try:
        attachments = await attachment_service.load_for_send(
            db,
            requested_ids,
            owner=_attachment_owner(current_user, body.session_id),
            user_id=current_user.id if current_user is not None else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if len(attachments) != len(requested_ids):
        raise HTTPException(status_code=422, detail="附件已过期或不属于当前用户，请重新上传")
    total_bytes = sum(item.get("size") or 0 for item in attachments)
    if total_bytes > MAX_ATTACHMENT_TOTAL_BYTES:
        limit_mb = MAX_ATTACHMENT_TOTAL_BYTES // 1024 // 1024
        raise HTTPException(status_code=413, detail=f"附件合计过大，上限 {limit_mb} MB")

    if not is_guest:
        result = await db.execute(
            select(ChatSession).where(
                ChatSession.id == body.session_id,
                ChatSession.user_id == current_user.id,
            )
        )
        chat_session = result.scalar_one_or_none()
        if not chat_session:
            raise HTTPException(status_code=404, detail="会话不存在")

        # 会话校验后再惰性上传远端文件
        await attachment_service.ensure_deepseek_files(db, attachments)

        attachment_summaries = [attachment_service.summarize(item) for item in attachments]

        user_msg = ChatMessage(
            session_id=body.session_id,
            role="user",
            content=body.content,
            attachment_name=(attachment_summaries[0]["name"] if len(attachment_summaries) == 1 else None),
            attachments=attachment_summaries or None,
        )
        db.add(user_msg)
        chat_session.updated_at = now_local_naive()
        await db.flush()
        if attachments:
            await attachment_service.bind_to_message(
                db, attachments, message_id=user_msg.id, session_id=body.session_id
            )

        await db.commit()

        messages_result = await db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == body.session_id)
            .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
            .limit(MAX_HISTORY_MESSAGES)
        )
        history = list(reversed(messages_result.scalars().all()))
        chat_history = [
            {
                "role": m.role,
                "content": m.content,
                **({"server_tool_items": m.server_tool_items} if m.server_tool_items else {}),
            }
            for m in history
        ]
        await db.commit()
    else:
        chat_history = [{"role": "user", "content": body.content}]
        if attachments:
            await attachment_service.bind_to_message(
                db, attachments, message_id=0, session_id=body.session_id
            )

    thread_id = _checkpoint_thread_id(body.session_id, current_user)

    title_task: asyncio.Task | None = None
    if not is_guest and not chat_session.title:
        title_task = asyncio.create_task(chat_title_service.generate_session_title(body.content))

    async def generate():
        """generate信息"""
        full_response = ""
        full_reasoning = ""
        reasoning_seconds: int | None = None
        reasoning_started_at: float | None = None
        tool_steps: list[dict] = []
        process_steps: list[dict] = []
        # 工具原始项只落库供回传
        server_tool_items: list[dict] = []

        finalized = False
        loop_completed = False
        title = ""
        sources: list[dict] = []
        cards: list[dict] = []
        persist_error: str | None = None
        sources_sent_count = 0
        cards_sent_signature = ""

        async def _settle_turn(*, partial: bool) -> None:
            """幂等收口本轮标题与落库"""
            nonlocal finalized, title, sources, cards, persist_error, reasoning_seconds
            if finalized:
                return
            finalized = True

            # 收尾未结束的工具步骤
            for step in process_steps:
                call = step.get("call") if step.get("type") == "tool" else None
                if call and call.get("status") == "running":
                    call["status"] = "failed"
                    call["summary"] = "本次未能完成"

            sources = sources_collector.items
            cards = _prioritize_cited_books(cards_collector.items, full_response)
            if title_task is not None:
                title = await _settle_title(title_task, body.content, chat_session, db)

            if is_guest:
                return
            if not full_response and not tool_steps and not cards:
                return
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
                        process_steps=process_steps or None,
                        sources=sources or None,
                        cards=cards or None,
                        server_tool_items=server_tool_items or None,
                        reasoning=full_reasoning or None,
                        reasoning_seconds=reasoning_seconds,
                    )
                )
                await db.commit()
            except Exception as exc:
                persist_error = _error_detail(
                    exc,
                    action=f"Post-stream persistence failed for session {body.session_id}",
                    message="回答保存失败，请稍后重试",
                )[0]

        sources_collector = SourcesCollector()
        cards_collector = CardCollector()

        uid = current_user.id if current_user else None
        token_user = current_user_id.set(uid)
        token_role = current_user_role.set(current_user.role if current_user else "guest")
        token_sources = current_sources.set(sources_collector)
        token_cards = current_cards.set(cards_collector)
        token_web_search = web_search_allowed.set(bool(body.web_search))
        token_question = current_question.set(body.content)
        stream_error: dict | None = None
        try:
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
                attachments=attachments,
            ):
                etype = event.get("type", "")
                data = event.get("data", {})

                if etype == "metadata":
                    yield sse_event("metadata", {"session_id": body.session_id, **data})
                elif etype == "token":
                    text = data.get("text", "")
                    full_response += text
                    yield sse_event("token", {"text": text})
                elif etype == "token_reset":
                    keep = data.get("keep_chars")
                    if isinstance(keep, int):
                        full_response = full_response[: max(0, keep)]
                        yield sse_event("token_reset", {"keep_chars": max(0, keep)})
                elif etype == "reasoning_done":
                    seconds = data.get("seconds")
                    if isinstance(seconds, int):
                        reasoning_seconds = seconds
                    # 思考段结束后重新计时
                    reasoning_started_at = None
                elif etype == "reasoning":
                    # 思考内容与回答分别下发
                    if reasoning_started_at is None:
                        reasoning_started_at = time.monotonic()
                    text = data.get("text", "")
                    full_reasoning += text
                    if text:
                        # 连续思考分片合并为一段
                        if process_steps and process_steps[-1].get("type") == "reasoning":
                            process_steps[-1]["text"] += text
                        else:
                            process_steps.append({"type": "reasoning", "text": text})
                    yield sse_event("reasoning", {"text": text})
                elif etype == "tool_call":
                    # 本地工具等待结果帧收口
                    status = data.get("status") or "running"
                    summary = data.get("summary") or ""
                    process_steps.append(
                        {
                            "type": "tool",
                            "call": {
                                "tool": data.get("tool", ""),
                                "status": status,
                                "summary": summary,
                            },
                        }
                    )
                    if status != "running":
                        tool_steps.append(
                            {
                                "tool": data.get("tool", ""),
                                "status": status,
                                "summary": summary,
                            }
                        )
                    yield sse_event("tool_call", data)
                elif etype == "tool_result":
                    summary = _tool_step_summary(data.get("content", ""))
                    status = _tool_result_status(summary)
                    for step in reversed(process_steps):
                        call = step.get("call") if step.get("type") == "tool" else None
                        if call and call.get("tool") == data.get("tool") and call.get("status") == "running":
                            call["status"] = status
                            call["summary"] = summary
                            break
                    else:
                        process_steps.append(
                            {
                                "type": "tool",
                                "call": {
                                    "tool": data.get("tool", ""),
                                    "status": status,
                                    "summary": summary,
                                },
                            }
                        )
                    tool_steps.append(
                        {
                            "tool": data.get("tool", ""),
                            "status": status,
                            "summary": summary,
                        }
                    )
                    payload = {k: v for k, v in data.items() if k != "content"}
                    payload["summary"] = summary
                    payload["status"] = status
                    yield sse_event("tool_result", payload)
                    current_items = sources_collector.items
                    if len(current_items) != sources_sent_count:
                        sources_sent_count = len(current_items)
                        yield sse_event("sources", {"items": list(current_items)})
                    card_snapshot = cards_collector.items
                    signature = repr(card_snapshot)
                    if signature != cards_sent_signature:
                        cards_sent_signature = signature
                        yield sse_event("cards", {"items": card_snapshot})
                elif etype == "error":
                    stream_error = data
                    break
                elif etype == "done":
                    # 服务端思考时长随终止帧返回
                    value = data.get("reasoning_seconds")
                    if value is not None:
                        reasoning_seconds = value
                    # 服务端工具项随终止帧返回并落库
                    server_tool_items = data.get("server_tool_items") or []
            loop_completed = True
        except Exception as exc:
            detail, ref = _error_detail(exc)
            stream_error = {"detail": detail, "ref": ref}
        finally:
            try:
                cleanup_task = asyncio.create_task(AgentService.clear_session_state(thread_id))
                try:
                    with anyio.CancelScope(shield=True):
                        await cleanup_task
                except Exception:
                    logger.warning(
                        "清理线程 %s 的检查点失败，下一轮可能出现重复历史",
                        thread_id,
                    )
            finally:
                current_user_id.reset(token_user)
                current_user_role.reset(token_role)
                current_sources.reset(token_sources)
                current_cards.reset(token_cards)
                web_search_allowed.reset(token_web_search)
                current_question.reset(token_question)
                if not loop_completed:
                    settle_task = asyncio.create_task(_settle_turn(partial=True))
                    try:
                        with anyio.CancelScope(shield=True):
                            await settle_task
                    except Exception:
                        logger.exception("Aborted turn finalization failed for %s", thread_id)

        with anyio.CancelScope(shield=True):
            await _settle_turn(partial=stream_error is not None)

        if title:
            yield sse_event("title", {"session_id": body.session_id, "title": title})

        if cards:
            yield sse_event("cards", {"items": cards})

        if sources:
            yield sse_event("sources", {"items": sources})

        if stream_error is not None:
            yield sse_event("error", stream_error)
            return

        if persist_error is not None:
            yield sse_event("error", {"detail": persist_error})
            return

        # 记忆落库由工具自身负责
        if is_guest:
            yield sse_event("done", {"full_response": full_response})
        else:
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
    limit: int | None = Query(default=None, ge=1, le=500),
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """读取会话消息历史

    Args:
        limit: 只取最近若干条
        session_id: 文本结果
        db: 参数值
        current_user: 参数值

    Returns:
        处理结果

    Raises:
        HTTPException: 异常情形
    """
    result = await db.execute(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == current_user.id)
    )
    chat_session = result.scalar_one_or_none()
    if not chat_session:
        raise HTTPException(status_code=404, detail="会话不存在")

    query = select(ChatMessage).where(ChatMessage.session_id == session_id)
    if limit is None:
        query = query.order_by(ChatMessage.created_at, ChatMessage.id)
    else:
        query = query.order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc()).limit(limit)
    result = await db.execute(query)
    messages = list(result.scalars().all())
    if limit is not None:
        messages.reverse()
    return [
        MessageResponse(
            id=m.id,
            session_id=m.session_id,
            role=m.role,
            content=m.content,
            tool_steps=m.tool_steps,
            process_steps=m.process_steps,
            sources=m.sources,
            cards=m.cards,
            attachment_name=m.attachment_name,
            attachments=m.attachments,
            reasoning=m.reasoning,
            reasoning_seconds=m.reasoning_seconds,
            created_at=as_local_iso(m.created_at) or "",
        )
        for m in messages
    ]
