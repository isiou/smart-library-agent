"""对话附件：把上传文件抽成纯文本并暂存。

抽取支持 PDF（`pypdf`）、DOCX（直接解析 OOXML）与纯文本类（txt/md/csv/json/log）。
其它格式明确报错，不做「尽力而为」的猜测 —— 把二进制当文本喂给模型，只会得到
一段乱码加一个看似正常的回答。

DOCX 为什么手写解析：本仓库的依赖是锁定的，而 `python-docx` 只为「读正文文字」这一个
需求引入一个不小的依赖并不划算。代价是只取正文，表格、页眉页脚、批注不保证覆盖 ——
附件是给模型看的辅助材料，不是版式还原。

暂存为什么只在内存里：项目本就单进程（SQLite 单写者 + 嵌入式 ChromaDB），而附件是
「随下一条消息发出」的短命数据，不值得为它建表。条目有数量与时间双上限，
长时间运行不会无限增长。
"""

from __future__ import annotations

import io
import logging
import re
import time
import uuid
import zipfile
from html import unescape
from pathlib import Path
from tempfile import NamedTemporaryFile

from app.services.document_service import DocumentService


logger = logging.getLogger(__name__)

# 注入模型的正文字符上限。超出部分截断 —— 附件是补充材料，不该挤掉对话与检索结果。
MAX_ATTACHMENT_CHARS = 20000
# 对话附件的 PDF 页数上限：高页数 PDF 会让解析线程长时间占用 CPU，而该端点对游客开放。
MAX_PDF_PAGES = 200
# DOCX 解压后的正文 XML 上限。压缩包可以把几 MB 展开成几 GB（zip bomb）。
_MAX_DOCX_XML_BYTES = 20 * 1024 * 1024
# 同时保留的附件数量上限（超出时淘汰最旧的）。
MAX_ATTACHMENTS = 32
# 附件存活时间（秒）。超过后即便没被淘汰也不再可用。
ATTACHMENT_TTL_SECONDS = 30 * 60

# 纯文本类后缀，直接按文本解码。
TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".csv", ".json", ".log", ".yaml", ".yml"}
PDF_SUFFIXES = {".pdf"}
DOCX_SUFFIXES = {".docx"}
ALLOWED_SUFFIXES = TEXT_SUFFIXES | PDF_SUFFIXES | DOCX_SUFFIXES

# 逐个尝试的文本编码。GBK 必须在内：中文用户导出的 csv 大多是 GBK。
_TEXT_ENCODINGS = ("utf-8-sig", "utf-8", "gb18030", "latin-1")

# （附件 id → 记录）与插入顺序，用来做数量上限的淘汰。
_STORE: dict[str, dict] = {}


def _suffix(filename: str) -> str:
    return Path(filename or "").suffix.lower()


def _decode_text(data: bytes) -> str:
    for encoding in _TEXT_ENCODINGS:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    # `latin-1` 不会失败，所以走到这里说明 data 是空的或逻辑有变。
    return data.decode("utf-8", "replace")


def _extract_docx(data: bytes) -> str:
    """从 `.docx` 取正文文字（只读 `word/document.xml`）。

    解压后按上限读取：压缩包能把 10 MB 展开成几 GB（zip bomb），而附件对游客开放。
    `ZipInfo.file_size` 只是中央目录里的声明值，真正的边界是带上限的 `read()`。
    """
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

    # `</w:p>` 是段落边界，先换成换行，再去掉所有标签留下文本节点。
    xml = re.sub(r"</w:p\s*>", "\n", xml)
    text = re.sub(r"<[^>]+>", "", xml)
    return unescape(text)


def _extract_pdf(data: bytes) -> str:
    # `extract_text_from_pdf` 收的是路径，所以要落一个临时文件。
    with NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(data)
        temp_path = handle.name
    try:
        return DocumentService.extract_text_from_pdf(temp_path, max_pages=MAX_PDF_PAGES)
    finally:
        Path(temp_path).unlink(missing_ok=True)


def extract_text(filename: str, data: bytes) -> str:
    """按后缀抽取纯文本；不支持的格式抛 `ValueError`（消息可直接展示给用户）。"""
    suffix = _suffix(filename)
    if suffix not in ALLOWED_SUFFIXES:
        allowed = "、".join(sorted(ALLOWED_SUFFIXES))
        raise ValueError(f"不支持的文件类型 {suffix or '（无扩展名）'}；支持：{allowed}")

    if suffix in PDF_SUFFIXES:
        text = _extract_pdf(data)
    elif suffix in DOCX_SUFFIXES:
        text = _extract_docx(data)
    else:
        text = _decode_text(data)

    # 统一换行并压掉多余空行：PDF 抽出来的文本常带大量空行，白占上下文。
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text).strip()

    if not text:
        raise ValueError("这个文件里没有可读取的文字（可能是扫描件或图片）")
    return text[:MAX_ATTACHMENT_CHARS]


def _sweep() -> None:
    """淘汰过期与超量的条目。每次写入前调用一次即可。"""
    now = time.time()
    for key in [k for k, v in _STORE.items() if now - v["created_at"] > ATTACHMENT_TTL_SECONDS]:
        _STORE.pop(key, None)
    while len(_STORE) >= MAX_ATTACHMENTS:
        oldest = min(_STORE, key=lambda k: _STORE[k]["created_at"])
        _STORE.pop(oldest, None)


def put(filename: str, text: str, *, owner: str) -> dict:
    """存入抽取好的文本，返回可回传给前端的摘要。

    `owner` 是归属键（`user:<id>` 或 `guest:<session_id>`），发送时必须一致。
    附件暂存在进程内存里，没有它就无法阻止同一浏览器换号后读取上一位用户的文件。
    """
    _sweep()
    attachment_id = uuid.uuid4().hex
    _STORE[attachment_id] = {
        "name": Path(filename or "附件").name[:120],
        "text": text,
        "owner": owner,
        "created_at": time.time(),
    }
    return {
        "id": attachment_id,
        "name": _STORE[attachment_id]["name"],
        "chars": len(text),
        "preview": text[:200],
    }


def get(attachment_id: str | None, *, owner: str) -> dict | None:
    """按 id 与归属取出附件；不存在、已过期或归属不符返回 None。"""
    if not attachment_id:
        return None
    entry = _STORE.get(attachment_id)
    if entry is None or entry.get("owner") != owner:
        return None
    if time.time() - entry["created_at"] > ATTACHMENT_TTL_SECONDS:
        _STORE.pop(attachment_id, None)
        return None
    return {"name": entry["name"], "text": entry["text"]}


def clear() -> None:
    """清空全部附件（测试用）。"""
    _STORE.clear()
