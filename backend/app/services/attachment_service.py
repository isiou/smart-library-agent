"""对话附件处理与元数据持久化"""

from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import re
import time
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from html import unescape
from pathlib import Path
from tempfile import NamedTemporaryFile

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import (
    ATTACHMENT_PARSER,
    DEEPSEEK_FILE_PURPOSE,
    MAX_ATTACHMENTS_PER_MESSAGE,
)
from app.database.models import ChatAttachment
from app.services.attachment_storage import get_storage
from app.services.deepseek import files as files_api
from app.services.document_service import DocumentService
from app.utils.datetimes import normalize_local_naive, now_local_naive


logger = logging.getLogger(__name__)

# 注入模型的正文字符上限
MAX_ATTACHMENT_CHARS = 20000
# 对话附件的 PDF 页数上限
MAX_PDF_PAGES = 200
# DOCX 正文 XML 解压上限
_MAX_DOCX_XML_BYTES = 20 * 1024 * 1024
# 游客附件暂存数量上限
MAX_ATTACHMENTS = 32
# 游客附件全局字节上限
MAX_GUEST_BYTES = 64 * 1024 * 1024
# 单个 owner 待发附件上限
MAX_ATTACHMENTS_PER_OWNER = MAX_ATTACHMENTS_PER_MESSAGE
# 全局淘汰时保护新建条目
_NEW_ENTRY_GRACE_SECONDS = 60.0
# 游客附件存活时长
ATTACHMENT_TTL_SECONDS = 30 * 60
# 登录用户未发送附件保留时长
ORPHAN_TTL_SECONDS = 24 * 3600
# 孤儿清理最小间隔
_ORPHAN_CLEANUP_INTERVAL = 3600
# 文件临近过期时重传的提前量
_FILE_REUSE_MARGIN = timedelta(hours=1)

# 直接按文本解码的后缀
TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".csv", ".json", ".log", ".yaml", ".yml"}
PDF_SUFFIXES = {".pdf"}
DOCX_SUFFIXES = {".docx"}
IMAGE_MIME_BY_SUFFIX = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}
ALLOWED_SUFFIXES = TEXT_SUFFIXES | PDF_SUFFIXES | DOCX_SUFFIXES | set(IMAGE_MIME_BY_SUFFIX)

_TEXT_MIME_BY_SUFFIX = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".csv": "text/csv",
    ".json": "application/json",
    ".log": "text/plain",
    ".yaml": "text/yaml",
    ".yml": "text/yaml",
}

# 逐个尝试的文本编码
_TEXT_ENCODINGS = ("utf-8-sig", "utf-8", "gb18030", "latin-1")

# 游客附件缓存与写入顺序
_GUEST_STORE: dict[str, dict] = {}
_last_orphan_cleanup = 0.0


def _suffix(filename: str) -> str:
    """suffix信息"""
    return Path(filename or "").suffix.lower()


def _safe_name(filename: str) -> str:
    """safe名称信息"""
    return Path(filename or "附件").name[:120]


def _decode_text(data: bytes) -> str:
    """decode文本信息"""
    for encoding in _TEXT_ENCODINGS:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


def _extract_docx(data: bytes) -> str:
    """从 DOCX 提取正文文本"""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            info = archive.getinfo("word/document.xml")
            if info.file_size > _MAX_DOCX_XML_BYTES:
                raise ValueError("这个 .docx 的正文过大，无法解析")
            with archive.open(info) as handle:
                raw = handle.read(_MAX_DOCX_XML_BYTES + 1)
    except (KeyError, zipfile.BadZipFile) as exc:
        raise ValueError("这个 .docx 文件无法解析，可能已损坏或不是 Word 文档") from exc

    if len(raw) > _MAX_DOCX_XML_BYTES:
        raise ValueError("这个 .docx 的正文过大，无法解析")
    xml = raw.decode("utf-8", "replace")

    # 段落边界转换为换行并剥离标签
    xml = re.sub(r"</w:p\s*>", "\n", xml)
    return unescape(re.sub(r"<[^>]+>", "", xml))


def _extract_pdf(data: bytes) -> str:
    # 解析前写入临时文件
    """提取pdf信息"""
    with NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(data)
        temp_path = handle.name
    try:
        return DocumentService.extract_text_from_pdf(temp_path, max_pages=MAX_PDF_PAGES)
    finally:
        Path(temp_path).unlink(missing_ok=True)


def sniff_image_mime(data: bytes) -> str | None:
    """按文件头识别图片类型

    Args:
        data: 数据参数

    Returns:
        处理结果
    """
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def extract_text(filename: str, data: bytes) -> str:
    """按后缀抽取纯文本

    Args:
        filename: 文本结果
        data: 数据参数

    Returns:
        文本结果

    Raises:
        ValueError: 异常情形
    """
    suffix = _suffix(filename)
    if suffix not in ALLOWED_SUFFIXES:
        allowed = "、".join(sorted(ALLOWED_SUFFIXES))
        raise ValueError(f"不支持的文件类型 {suffix or '（无扩展名）'}；支持：{allowed}")
    if suffix in IMAGE_MIME_BY_SUFFIX:
        raise ValueError("图片文件不进行文本抽取")

    if suffix in PDF_SUFFIXES:
        text = _extract_pdf(data)
    elif suffix in DOCX_SUFFIXES:
        text = _extract_docx(data)
    else:
        text = _decode_text(data)

    # 规范换行并压缩空行
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text).strip()

    if not text:
        raise ValueError("这个文件里没有可读取的文字（可能是扫描件或图片）")
    return text[:MAX_ATTACHMENT_CHARS]


def prepare(filename: str, data: bytes) -> dict:
    """完成格式判定与文本抽取

    Args:
        filename: 文本结果
        data: 数据参数

    Returns:
        字典结果

    Raises:
        ValueError: 异常情形
    """
    suffix = _suffix(filename)
    name = _safe_name(filename)
    if suffix not in ALLOWED_SUFFIXES:
        allowed = "、".join(sorted(ALLOWED_SUFFIXES))
        raise ValueError(f"不支持的文件类型 {suffix or '（无扩展名）'}；支持：{allowed}")

    if suffix in IMAGE_MIME_BY_SUFFIX:
        mime = sniff_image_mime(data)
        if mime is None:
            raise ValueError("图片格式无法识别；支持 JPEG、PNG、GIF 与 WebP")
        return {
            "name": name,
            "mime": mime,
            "kind": "image",
            "text": None,
            "chars": 0,
            "preview": "",
        }

    text = extract_text(filename, data)
    if suffix in PDF_SUFFIXES:
        mime, kind = "application/pdf", "document"
    elif suffix in DOCX_SUFFIXES:
        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        kind = "document"
    else:
        mime, kind = _TEXT_MIME_BY_SUFFIX.get(suffix, "text/plain"), "text"
    return {
        "name": name,
        "mime": mime,
        "kind": kind,
        "text": text,
        "chars": len(text),
        "preview": text[:200],
    }


def _guest_bytes() -> int:
    """游客bytes信息"""
    return sum(len(entry.get("data") or b"") for entry in _GUEST_STORE.values())


def _sweep_guests(now: float, *, incoming: int = 0) -> None:
    """淘汰过期与超量游客附件"""
    for key in [k for k, v in _GUEST_STORE.items() if now - v["created_at"] > ATTACHMENT_TTL_SECONDS]:
        _GUEST_STORE.pop(key, None)
    while len(_GUEST_STORE) >= MAX_ATTACHMENTS or _guest_bytes() + incoming > MAX_GUEST_BYTES:
        evictable = [k for k, v in _GUEST_STORE.items() if now - v["created_at"] >= _NEW_ENTRY_GRACE_SECONDS]
        victim_pool = evictable or list(_GUEST_STORE)
        if not victim_pool:
            break
        oldest = min(victim_pool, key=lambda k: _GUEST_STORE[k]["created_at"])
        _GUEST_STORE.pop(oldest, None)


def _evict_owner_beyond_quota(owner: str, *, incoming: int = 1) -> None:
    """淘汰 owner 超出配额的旧附件"""
    own = [k for k, v in _GUEST_STORE.items() if v["owner"] == owner]
    excess = len(own) + incoming - MAX_ATTACHMENTS_PER_OWNER
    for key in sorted(own, key=lambda k: _GUEST_STORE[k]["created_at"])[: max(excess, 0)]:
        _GUEST_STORE.pop(key, None)


def summarize(record: dict) -> dict:
    """生成附件摘要

    Args:
        record: 字典结果

    Returns:
        字典结果
    """
    return {
        "id": record["id"],
        "name": record["name"],
        "mime": record["mime"],
        "size": record["size"],
        "kind": record["kind"],
        # 游客附件无下载端点
        "downloadable": bool(record.get("persistent")),
    }


async def save_upload(
    db: AsyncSession,
    *,
    prepared: dict,
    data: bytes,
    owner: str,
    user_id: int | None,
    session_id: str | None = None,
) -> dict:
    """保存原件与元数据

    Args:
        db: 参数值
        prepared: 字典结果
        data: 数据参数
        owner: 文本结果
        user_id: 参数值
        session_id: 参数值

    Returns:
        字典结果
    """
    attachment_id = uuid.uuid4().hex
    storage_key = f"{attachment_id}{_suffix(prepared['name'])}"
    await asyncio.to_thread(get_storage().save, storage_key, data)

    record = {
        **prepared,
        "id": attachment_id,
        "size": len(data),
        "storage_key": storage_key,
        "owner": owner,
        "data": data,
    }
    if user_id is not None:
        try:
            db.add(
                ChatAttachment(
                    id=attachment_id,
                    owner=owner,
                    session_id=session_id,
                    filename=prepared["name"],
                    mime=prepared["mime"],
                    size=len(data),
                    kind=prepared["kind"],
                    storage_key=storage_key,
                    sha256=hashlib.sha256(data).hexdigest(),
                    text=prepared["text"],
                )
            )
            await db.commit()
        except Exception:
            # 数据库失败时删除孤儿原件
            await asyncio.to_thread(get_storage().delete, storage_key)
            raise
        record["persistent"] = True
    else:
        now = time.time()
        _sweep_guests(now, incoming=len(data))
        _evict_owner_beyond_quota(owner)
        _GUEST_STORE[attachment_id] = {**record, "created_at": now}
        record["persistent"] = False

    return {
        **summarize(record),
        "chars": prepared["chars"],
        "preview": prepared["preview"],
    }


def _guest_records(ids: list[str], owner: str) -> list[dict]:
    """按归属读取未过期游客附件"""
    now = time.time()
    records = []
    for attachment_id in ids:
        entry = _GUEST_STORE.get(attachment_id)
        if entry is None or entry.get("owner") != owner:
            continue
        if now - entry["created_at"] > ATTACHMENT_TTL_SECONDS:
            _GUEST_STORE.pop(attachment_id, None)
            continue
        records.append({k: v for k, v in entry.items() if k != "created_at"})
    return records


async def load_for_send(
    db: AsyncSession,
    ids: list[str],
    *,
    owner: str,
    user_id: int | None,
) -> list[dict]:
    """读取归属匹配的待发附件

    Args:
        db: 参数值
        ids: 参数值
        owner: 文本结果
        user_id: 参数值

    Returns:
        处理结果

    Raises:
        ValueError: 异常情形
    """
    ordered = list(dict.fromkeys(ids))
    if not ordered:
        return []

    if user_id is None:
        return _guest_records(ordered, owner)

    result = await db.execute(
        select(ChatAttachment).where(
            ChatAttachment.id.in_(ordered),
            ChatAttachment.owner == owner,
            ChatAttachment.message_id.is_(None),
        )
    )
    rows = {row.id: row for row in result.scalars().all()}
    records = []
    for attachment_id in ordered:
        row = rows.get(attachment_id)
        if row is None:
            continue
        record = {
            "id": row.id,
            "name": row.filename,
            "mime": row.mime,
            "size": row.size,
            "kind": row.kind,
            "text": row.text,
            "storage_key": row.storage_key,
            "persistent": True,
            "file_id": row.file_id,
            "file_expires_at": row.file_expires_at,
        }
        if row.kind == "image":
            try:
                record["data"] = await asyncio.to_thread(get_storage().load, row.storage_key)
            except OSError as exc:
                logger.warning("图片附件原件缺失: %s", row.storage_key)
                raise ValueError("图片附件原件已丢失，请重新上传") from exc
        records.append(record)
    return records


async def ensure_deepseek_files(db: AsyncSession, records: list[dict]) -> None:
    """为登录用户文档附件上传 Files API

    Args:
        db: 请求会话
        records: 待发送附件记录
    """
    if ATTACHMENT_PARSER != "deepseek":
        return
    for record in records:
        if not record.get("persistent") or record.get("kind") != "document":
            continue
        if record.get("file_id"):
            expires = record.get("file_expires_at")
            # 过期时间未知按已过期处理
            if expires is not None and expires > now_local_naive() + _FILE_REUSE_MARGIN:
                continue
        try:
            data = await asyncio.to_thread(get_storage().load, record["storage_key"])
            uploaded = await files_api.upload_file(data, record["name"], DEEPSEEK_FILE_PURPOSE)
        except (OSError, files_api.FileApiError) as e:
            logger.warning("附件 Files API 上传失败，回退本地文本: %s", e)
            continue
        record["file_id"] = uploaded["id"]
        expires_at = uploaded.get("expires_at")
        # 上游有效期解析失败按过期处理
        try:
            record["file_expires_at"] = (
                normalize_local_naive(datetime.fromtimestamp(expires_at, UTC))
                if isinstance(expires_at, (int, float))
                else None
            )
        except (OverflowError, OSError, ValueError):
            logger.warning("附件有效期字段无法解析，按过期处理: %r", expires_at)
            record["file_expires_at"] = None
        await db.execute(
            update(ChatAttachment)
            .where(ChatAttachment.id == record["id"])
            .values(file_id=record["file_id"], file_expires_at=record["file_expires_at"])
        )
        await db.commit()


async def bind_to_message(
    db: AsyncSession,
    records: list[dict],
    *,
    message_id: int,
    session_id: str,
) -> None:
    """将附件绑定到消息并消费游客记录

    Args:
        db: 参数值
        records: 参数值
        message_id: 整数结果
        session_id: 文本结果
    """
    persistent_ids = [r["id"] for r in records if r.get("persistent")]
    if persistent_ids:
        await db.execute(
            update(ChatAttachment)
            .where(ChatAttachment.id.in_(persistent_ids))
            .values(message_id=message_id, session_id=session_id)
        )
        await db.commit()
    for record in records:
        if not record.get("persistent"):
            _GUEST_STORE.pop(record["id"], None)


async def get_for_download(db: AsyncSession, attachment_id: str, *, user_id: int) -> dict | None:
    """按归属读取原始文件

    Args:
        db: 参数值
        attachment_id: 文本结果
        user_id: 整数结果

    Returns:
        处理结果
    """
    result = await db.execute(
        select(ChatAttachment).where(
            ChatAttachment.id == attachment_id,
            ChatAttachment.owner == f"user:{user_id}",
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        return None
    try:
        data = await asyncio.to_thread(get_storage().load, row.storage_key)
    except OSError:
        logger.warning("附件原件缺失，下载请求按不存在处理: %s", row.storage_key)
        return None
    return {"name": row.filename, "mime": row.mime, "data": data}


async def storage_keys_for_sessions(db: AsyncSession, session_ids: list[str]) -> list[str]:
    """删除前取出附件存储键

    Args:
        db: 参数值
        session_ids: 参数值

    Returns:
        处理结果
    """
    if not session_ids:
        return []
    result = await db.execute(
        select(ChatAttachment.storage_key).where(ChatAttachment.session_id.in_(session_ids))
    )
    return list(result.scalars().all())


def delete_files(keys: list[str]) -> None:
    """删除附件原始文件

    Args:
        keys: 参数值
    """
    storage = get_storage()
    for key in keys:
        try:
            storage.delete(key)
        except Exception:
            logger.warning("附件文件删除失败: %s", key)


async def file_ids_for_sessions(db: AsyncSession, session_ids: list[str]) -> list[str]:
    """删除前取出远端文件 id

    Args:
        db: 参数值
        session_ids: 参数值

    Returns:
        处理结果
    """
    if not session_ids:
        return []
    result = await db.execute(
        select(ChatAttachment.file_id).where(
            ChatAttachment.session_id.in_(session_ids),
            ChatAttachment.file_id.is_not(None),
        )
    )
    return list(result.scalars().all())


async def delete_remote_files(file_ids: list[str]) -> None:
    """尽力删除 Files API 文件

    Args:
        file_ids: 参数值
    """
    for file_id in file_ids:
        try:
            await files_api.delete_file(file_id)
        except Exception:
            logger.warning("附件 Files API 删除失败: %s", file_id)


async def cleanup_orphans(db: AsyncSession) -> int:
    """清理未发送的过期附件

    Args:
        db: 参数值

    Returns:
        整数结果
    """
    global _last_orphan_cleanup
    now = time.time()
    if now - _last_orphan_cleanup < _ORPHAN_CLEANUP_INTERVAL:
        return 0
    _last_orphan_cleanup = now
    try:
        cutoff = now_local_naive() - timedelta(seconds=ORPHAN_TTL_SECONDS)
        result = await db.execute(
            select(ChatAttachment.storage_key).where(
                ChatAttachment.message_id.is_(None),
                ChatAttachment.created_at < cutoff,
            )
        )
        keys = list(result.scalars().all())
        if not keys:
            return 0
        await db.execute(delete(ChatAttachment).where(ChatAttachment.storage_key.in_(keys)))
        await db.commit()
        await asyncio.to_thread(delete_files, keys)
        logger.info("已清理 %d 个未发送的过期附件", len(keys))
        return len(keys)
    except Exception:
        # 清理失败不阻断上传成功
        _last_orphan_cleanup = 0
        logger.exception("过期附件清理失败")
        return 0


def clear() -> None:
    """清空游客附件"""
    _GUEST_STORE.clear()
