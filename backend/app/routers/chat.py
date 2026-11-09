"""对话端点：会话管理、SSE 流式消息（含游客路径）与历史读取。"""

import asyncio
import contextlib
import logging
import re
import time
import uuid
from urllib.parse import quote

import anyio
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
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
    """对话页需要的输入能力；前端据此决定是否显示深度思考与图片入口。"""
    thinking = thinking_available()
    return ChatCapabilities(
        thinking_enabled=thinking,
        reasoning_effort=DEEPSEEK_REASONING_EFFORT if thinking else None,
        image_input=vision_available(),
        max_attachments=MAX_ATTACHMENTS_PER_MESSAGE,
    )


@router.get("/web-images/{image_id}")
async def get_web_image(image_id: str):
    """读取网页图片缓存；地址只接受内容哈希，不接收任意 URL。"""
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


# 有界的、无结构的 id：不含路径分隔符与空白，长度也封顶。
_VALID_SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
# 前端生成的游客 id 形如 `guest-<random>`；强制这个前缀可以避免未登录调用方
# 拿真实会话的 UUID 当自己的会话 id。
_GUEST_SESSION_ID = re.compile(r"^guest-[A-Za-z0-9_-]{4,58}$")
# 只匹配真正的目录错误；成功的检索文本以“在线目录命中 N 条”开头，不能误判。
# “没有返回 …数据”与“返回了无法解析的检索结果”来自 catalog_service 的
# 空响应/坏响应分支，漏了它们会把四种真实失败当成“已完成”记进过程时间线。
# 注意交替项必须逐字接在前缀“在线目录”之后：“无法解析”藏在“返回了 …的”中间，
# 单独作为一个交替项永远匹配不上。
_CATALOG_FAILURE_RE = re.compile(
    r"^在线目录(?:暂时不可用|请求超时|拒绝了本次请求|返回了无法(?:识别|解析)的|检索失败|没有返回)"
)

#: 回放给模型的历史消息条数上限。没有它，每一轮都会把整段会话无界重发。
MAX_HISTORY_MESSAGES = 40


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


def _error_detail(
    exc: Exception,
    *,
    action: str = "chat stream failed",
    message: str = "生成回答时出错，请稍后重试",
) -> tuple[str, str]:
    """记录内部错误，返回可安全外传的 (客户端说明, 关联编号)。

    provider / SQLAlchemy / httpx 的原始异常文本不能外传：这是一个无需认证即可
    访问的端点 —— 上游主机名、文件路径、模型 id 都会随之泄露。
    """
    ref = uuid.uuid4().hex[:12]
    logger.exception("%s (ref=%s)", action, ref)
    return f"{message}（错误编号 {ref}）", ref


_CITED_TITLE_RE = re.compile(r"《([^》]+)》")

# 只用于卡片排序的题名归一化：正文与卡片的冒号、书名号、版次写法经常不一致
# （`AI助力教学：…` / `AI助力教学:…`、`（第 2 版）` / `.2版`），严格相等会漏配。
_ORDER_TITLE_DECORATION = str.maketrans(
    "", "", "《》〈〉「」『』()（）[]【】 \t\u3000：:，,。.、·・；;！!？?—–-_/第版"
)


def _normalize_order_title(value: str) -> str:
    return (value or "").translate(_ORDER_TITLE_DECORATION).lower()


def _title_matches_order(cited_title: str, card_title: str) -> bool:
    left = _normalize_order_title(cited_title)
    right = _normalize_order_title(card_title)
    if not left or not right:
        return False
    if left == right:
        return True
    shorter, longer = (left, right) if len(left) <= len(right) else (right, left)
    return len(shorter) >= 4 and shorter in longer


def _prioritize_cited_books(cards: list[dict], answer: str) -> list[dict]:
    """按正文引用顺序重排推荐候选；只改顺序，字段仍来自工具。

    模型通常从工具返回的 8 本里挑 3 本写理由。卡片如果仍按入藏日期排序，正文点到的
    书可能落在列表后部。这里把命中的候选前置，让用户先看到回答里真正推荐的书；
    未命中的候选保持原顺序。
    """
    cited = _CITED_TITLE_RE.findall(answer or "")
    if not cited:
        return cards
    for card in cards:
        if card.get("mode") != "recommend":
            continue

        def rank(item: dict) -> int:
            title = item.get("title") or ""
            for index, cited_title in enumerate(cited):
                if _title_matches_order(cited_title, title):
                    return index
            return len(cited)

        card["items"] = sorted(card.get("items", []), key=rank)
        card["featured_count"] = sum(1 for item in card["items"] if rank(item) < len(cited))
    return cards


def _tool_result_status(summary: str) -> str:
    """工具结果的机器状态；仅用于过程时间线，不改变给模型的文本。"""
    if summary == "本次未能完成" or summary.startswith("在线目录"):
        return "failed"
    return "done"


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
    # 在线目录的失败原因对用户有用；统一成“本次未能完成”会让过程时间线看不出
    # 是网络超时、服务拒绝还是查询本身失败。
    if _CATALOG_FAILURE_RE.match(head):
        if "检索失败" in head:
            return "在线目录检索失败"
        if "超时" in head:
            return "在线目录响应超时"
        if "拒绝" in head:
            return "在线目录拒绝请求"
        # “无法识别”与“无法解析”都是响应格式坏了，不是服务不在
        if "无法识别" in head or "无法解析" in head:
            return "在线目录响应异常"
        return "在线目录暂不可用"
    if re.match(
        r"^(?:Error:|[^，。；]{0,24}(?:失败|错误)[：:]|无法(?:记录|保存)|未能完成"
        r"|.*需要登录后使用|[^，。；]{0,24}(?:未启用|暂不可用|尚未启用))",
        head,
    ):
        return "本次未能完成"
    if re.match(
        r"^[^，。；]{0,24}(?:未找到|未在|没有找到|暂时没有找到|未发现|暂无|暂未|目前没有)",
        head,
    ):
        return "没有找到匹配内容"
    # 图书类结果用「- 《书名》」，官网/档案类结果用「- [标题](链接)」；两种都要计数。
    count = len(re.findall(r"(?:^|\n)-\s*(?:《|\[)", text))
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


def _session_response(chat_session: ChatSession) -> SessionResponse:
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
    # `body: SessionCreate = SessionCreate()` 会让所有请求共用同一个可变实例，
    # 之后任何一次修改都会串到别的请求上。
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
    """重命名或置顶会话；两者互不影响，可只传其中一个。"""
    values: dict = {}
    if body.title is not None:
        values["title"] = body.title
    if body.pinned is not None:
        values["pinned"] = body.pinned
    if not values:
        raise HTTPException(status_code=400, detail="没有可更新的字段")
    # 显式自赋值压住 `onupdate`：重命名不能把会话的活跃时间改成现在，
    # 否则它会被错误地归入「今天」。置顶排序只看 pinned，不需要改时间。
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
    """批量置顶/取消置顶当前用户的会话。"""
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
    """批量删除当前用户的会话；不属于自己的 id 会被忽略。"""
    count, checkpoints_failed = await _delete_owned_sessions(db, current_user, body.session_ids)
    return {"deleted": True, "count": count, "checkpoints_failed": checkpoints_failed}


async def _delete_owned_sessions(
    db: AsyncSession, current_user: User, session_ids: list[str]
) -> tuple[int, int]:
    """删除给定 id 中属于当前用户的会话；返回 (删除数, checkpoint 清理失败数)。"""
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
    # 必须先删消息：chat_messages.session_id 的外键没有 DB 级 ondelete。
    await db.execute(delete(ChatMessage).where(ChatMessage.session_id.in_(owned)))
    await db.execute(
        delete(ChatSession).where(
            ChatSession.user_id == current_user.id,
            ChatSession.id.in_(owned),
        )
    )
    await db.commit()
    await asyncio.to_thread(attachment_service.delete_files, attachment_keys)
    failed = 0
    for session_id in owned:
        try:
            await AgentService.clear_session_state(_checkpoint_thread_id(session_id, current_user))
        except Exception:
            failed += 1
    if failed:
        logger.warning("Could not clear %d/%d session checkpoints", failed, len(owned))
    return len(owned), failed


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
        raise HTTPException(status_code=404, detail="会话不存在")
    await _delete_owned_sessions(db, current_user, [session_id])
    return {"deleted": True}


@router.delete("/sessions")
async def delete_all_sessions(
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """删除当前用户的全部会话（破坏性操作，需显式触发）。"""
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
    """上传附件：图片保留原件，文档抽取纯文本，元数据按归属保存。

    与对话一致地对游客开放，因此同样受限流约束 —— 解析 PDF 是 CPU 活，
    不限流的话匿名调用方可以拿它打满 CPU。抽取本身走 `asyncio.to_thread`，
    它是同步的 CPU 密集操作，直接在事件循环里跑会卡住所有并发请求。

    附件按上传者归属：登录用户绑定账号并落库，游客绑定校验过的会话 id，
    只存在进程内存里。发送时归属不符按附件缺失处理，避免换号后读到上一位用户的文件。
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
            # 登录用户的待发附件在发送时才知道归属会话；上传阶段不接客户端传的 id，
            # 避免把附件行挂到别人的会话上（或留下指向不存在会话的外键）。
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
    """下载本人上传的附件原件；非所有者与不存在的 id 统一返回 404。"""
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
        raise HTTPException(status_code=400, detail="会话标识格式无效")
    if is_guest and not _GUEST_SESSION_ID.match(body.session_id):
        raise HTTPException(
            status_code=403,
            detail="游客会话必须以 guest- 开头",
        )

    # 功能开关在路由层强制一次：前端隐藏入口只是体验，客户端仍可伪造请求。
    if body.deep_think and not thinking_available():
        raise HTTPException(status_code=422, detail="深度思考未启用")

    requested_ids = list(dict.fromkeys(body.attachment_ids))
    if len(requested_ids) > MAX_ATTACHMENTS_PER_MESSAGE:
        raise HTTPException(
            status_code=422,
            detail=f"一条消息最多带 {MAX_ATTACHMENTS_PER_MESSAGE} 个附件",
        )

    # 附件必须归属匹配且尚未被别的消息消费；缺任何一个都明确报错，
    # 不能静默按「无附件」回答 —— 用户会以为文件已经传上去了。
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

    attachment_summaries = [attachment_service.summarize(item) for item in attachments]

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

        user_msg = ChatMessage(
            session_id=body.session_id,
            role="user",
            content=body.content,
            # 单附件时同时写旧字段，保证没有 `attachments` 的旧消息回放仍一致；
            # 多附件只靠结构化列表，不要把所有名字拼成一条长字符串。
            attachment_name=attachment_summaries[0]["name"] if len(attachment_summaries) == 1 else None,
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
        # 历史窗口在 SQL 里截取：长会话里把全部消息读出来再丢掉除尾部以外的部分，
        # 既浪费内存也浪费数据库开销。
        history = list(reversed(messages_result.scalars().all()))
        chat_history = [{"role": m.role, "content": m.content} for m in history]
        # 历史读取会开启一个读事务；对话流可能持续几十秒，不能让它一直占着
        # SQLite 快照与连接。这里主动结束事务，收尾落库时会自动开启新的短事务。
        await db.commit()
    else:
        chat_history = [{"role": "user", "content": body.content}]
        if attachments:
            # 游客记录只存在于内存中；本轮的文本与图片字节已经取到，发送后即消费，
            # 防止同一附件被后续消息重复使用。
            await attachment_service.bind_to_message(
                db, attachments, message_id=0, session_id=body.session_id
            )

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
        process_steps: list[dict] = []

        # 末尾只做发帧，副作用收在 `_settle_turn` 里：正常结束、流内出错与客户端
        # 断开三条路径都要走到同一个幂等收口。
        finalized = False
        loop_completed = False
        title = ""
        sources: list[dict] = []
        cards: list[dict] = []
        persist_error: str | None = None
        # 提前发送来源：最终回答流式期间 citationCount 必须已经有值，否则前端会把
        # `[参考 N]` 当作没有对应来源而剥离，直到 done 才重新出现。
        sources_sent_count = 0

        async def _settle_turn(*, partial: bool) -> None:
            """收口标题并落库这一轮的内容；重复调用只做一次。

            `partial` 为 true 表示这不是完整回答（流内出错或客户端提前断开）。
            这种情况下一个字都没有产出时不写空消息，但标题仍然要收口 ——
            侧栏里一条永远叫「新对话」的会话比一条没有回答的记录更糟。
            """
            nonlocal finalized, title, sources, cards, persist_error, reasoning_seconds
            if finalized:
                return
            finalized = True

            # 断连或异常时可能留下仍在 running 的工具步骤；历史里不能永远转圈。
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
            # 零产出（模型一个字都没回、也没有工具调用与卡片）不落库：正常结束时它
            # 会变成一条空气泡，提前断开时也没有可保留的内容。
            if not full_response and not tool_steps and not cards:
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
                        process_steps=process_steps or None,
                        sources=sources or None,
                        cards=cards or None,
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

        # 收集检索工具产出的 RAG 引用；ContextVar 持有可变对象之所以能跨 Agent 的
        # 任务边界生效，见 app/utils/context.py。
        sources_collector = SourcesCollector()
        cards_collector = CardCollector()

        uid = current_user.id if current_user else None
        token_user = current_user_id.set(uid)
        token_role = current_user_role.set(current_user.role if current_user else "guest")
        token_sources = current_sources.set(sources_collector)
        token_cards = current_cards.set(cards_collector)
        token_web_search = web_search_allowed.set(bool(body.web_search))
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
                        # 工具轮的前缀已经下发过，必须让前端同步撤回，否则它会留在
                        # 流式草稿里；若最终回答为空，onDone 还会把它当成正文保存。
                        yield sse_event("token_reset", {"keep_chars": max(0, keep)})
                elif etype == "reasoning_done":
                    seconds = data.get("seconds")
                    if isinstance(seconds, int):
                        reasoning_seconds = seconds
                    # 思考段已经结束；后续若还有新的思考分片，会重新开始计时。
                    reasoning_started_at = None
                elif etype == "reasoning":
                    # 思考内容与回答分开走：前端把它渲染成「已思考」折叠块。
                    if reasoning_started_at is None:
                        reasoning_started_at = time.monotonic()
                    text = data.get("text", "")
                    full_reasoning += text
                    if text:
                        # 连续思考分片并成一段；工具调用会把下一段思考另起一项。
                        if process_steps and process_steps[-1].get("type") == "reasoning":
                            process_steps[-1]["text"] += text
                        else:
                            process_steps.append({"type": "reasoning", "text": text})
                    yield sse_event("reasoning", {"text": text})
                elif etype == "tool_call":
                    process_steps.append(
                        {
                            "type": "tool",
                            "call": {
                                "tool": data.get("tool", ""),
                                "status": "running",
                                "summary": "",
                            },
                        }
                    )
                    yield sse_event("tool_call", data)
                elif etype == "tool_result":
                    summary = _tool_step_summary(data.get("content", ""))
                    status = _tool_result_status(summary)
                    # 回填最近一个同名、仍在 running 的步骤；没有对应 tool_call
                    # 的旧事件退化成一条已完成/失败步骤。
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
                    # 原始 content 不下发 —— 那是给模型的检索上下文，含内部标记；
                    # 前端渲染摘要与「参考来源」，不需要原文。
                    payload = {k: v for k, v in data.items() if k != "content"}
                    payload["summary"] = summary
                    payload["status"] = status
                    yield sse_event("tool_result", payload)
                    current_items = sources_collector.items
                    if len(current_items) != sources_sent_count:
                        sources_sent_count = len(current_items)
                        yield sse_event("sources", {"items": list(current_items)})
                elif etype == "error":
                    stream_error = data
                    break
                elif etype == "done":
                    # 服务端算出的思考时长（权威值，会落库），随终止帧带回来。
                    value = data.get("reasoning_seconds")
                    if value is not None:
                        reasoning_seconds = value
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
                current_user_role.reset(token_role)
                current_sources.reset(token_sources)
                current_cards.reset(token_cards)
                web_search_allowed.reset(token_web_search)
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

        # 卡片与引用都必须先于终止帧到达客户端：客户端在 `done` 里把它们挂到它构建的
        # 助手消息上。失败路径同样要发，否则「工具成功但回答失败」时结果被丢掉。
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
    limit: int | None = Query(default=None, ge=1, le=500),
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """读取某会话的消息历史；需要认证且必须是会话所有者。

    默认返回全量消息并按时间正序（原契约不变）；传 `limit` 时只取最近 N 条，
    返回顺序仍是时间正序 —— 调用方裁剪响应体时回放逻辑不用跟着改。
    """
    result = await db.execute(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == current_user.id)
    )
    chat_session = result.scalar_one_or_none()
    if not chat_session:
        raise HTTPException(status_code=404, detail="会话不存在")

    # `created_at` 由默认值生成，只有秒级精度：同一秒内写入的
    # 用户消息与助手消息必须再按主键定序，否则回放顺序会随机颠倒。
    # 历史窗口查询（上面）用的正是同一条 (created_at, id) 次序。
    query = select(ChatMessage).where(ChatMessage.session_id == session_id)
    if limit is None:
        query = query.order_by(ChatMessage.created_at, ChatMessage.id)
    else:
        # 倒序取最近 N 条再在 Python 里反转：SQL 里直接正序 + limit 只能拿到
        # 最早 N 条，而不是最新 N 条。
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
