# DeepSeek API 迁移 Phase 3 实现计划：附件双轨（Files API）+ OCR

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 附件解析双轨可配置（默认本地，可切 DeepSeek Files API），管理端知识库 PDF 导入可切换 DeepSeek OCR。

**Architecture:** 新增 `app/services/deepseek/files.py`（上传/删除）与 `ocr.py`（按页识别）。登录用户文档附件在首次发送时惰性上传 Files API，`file_id` 落 `chat_attachments` 新列，消息用原生 `input_file` 块（探针已证实 LangChain 透传，无需补丁）；失败回退本地抽取文本。游客与图片附件不变。知识库 PDF 流水线步骤 1 按配置切换 OCR，失败回退 pypdf。

**Tech Stack:** FastAPI、httpx（multipart 有序字段）、SQLAlchemy 迁移、pytest（离线 mock）。

**Spec:** `docs/specs/2026-11-15-deepseek-api-migration-design.md`（§5，附录 B 遗留顺带承接）

## Global Constraints

- Python 一律 `backend/.venv/Scripts/python.exe`；测试在 backend 下跑，聚焦 `-n 0`。
- `ATTACHMENT_PARSER=local|deepseek` 默认 local；`DEEPSEEK_FILE_PURPOSE=text_recognition|rich_layout_recognition` 默认前者；`KNOWLEDGE_OCR_PROVIDER=local|deepseek` 默认 local。
- `.env.example` 与私有 `backend/.env` 必须同步新键（test_env_contract 守卫键+注释全等）。
- Files API 上传 multipart 中 `purpose` 必须在 `file` 之前；`expires_after[anchor]=created_at`、`expires_after[seconds]=2592000`。
- 上传+解析同步完成（≤120 秒），httpx 超时 180 秒；失败回退本地文本，回合不失败。
- 游客附件保持纯本地；图片附件继续 base64 视觉块；text 类附件（txt/md/csv 等）继续本地解码，不上传。
- 加列必须走 `_run_migrations`（ALTER TABLE），幂等。
- 上游错误文案不泄露 DEEPSEEK_* 配置项名；注释中文、单反引号、无 Markdown 装饰。
- 测试强制离线（mock_httpx）；计数经 check_docs.py --fix。
- 提交风格 `feat-261115-…`；Task 4 跑全量守卫。
- 承接附录 B：触碰 ASR 测试时补 httpx.HTTPError 用例与 _active autouse fixture（若本阶段触碰）；api/ 薄包装不写 JSDoc。

---

### Task 1: 配置与 Files API 客户端

**Files:**

- Modify: `backend/app/config.py`、`backend/.env.example`、`backend/.env`（私有，同步键）
- Modify: `backend/app/services/deepseek/endpoints.py`（FILES_PATH）
- Create: `backend/app/services/deepseek/files.py`
- Test: `backend/tests/test_deepseek_files.py`（新建）

**Interfaces:**

- Consumes: `endpoints.api_base`、`mock_httpx`。
- Produces: `files.upload_file(data, filename, purpose) -> dict`（返回含 `id`、`expires_at` 的文件对象；失败抛 `FileApiError`）、`files.delete_file(file_id) -> bool`（best-effort）、`FileApiError`。Task 2/3 依赖。

- [ ] **Step 1: 写失败测试**

新建 `backend/tests/test_deepseek_files.py`：

```python
"""Files API 客户端：purpose 字段顺序、有效期、错误映射与删除。"""

import httpx
import pytest

import app.services.deepseek.files as files_mod
from app.services.deepseek.files import FileApiError


@pytest.fixture(autouse=True)
def _stable_config(monkeypatch):
    monkeypatch.setattr(files_mod, "DEEPSEEK_API_KEY", "k")
    monkeypatch.setattr(files_mod, "DEEPSEEK_BASE_URL", "https://api.deepseek.com")


class TestUpload:
    @pytest.mark.asyncio
    async def test_purpose_precedes_file_and_expiry_sent(self, mock_httpx):
        seen = {}

        def handler(request):
            seen["url"] = str(request.url)
            seen["body"] = request.content
            return httpx.Response(
                200,
                json={"id": "file-api-1", "object": "file", "bytes": 3, "filename": "a.pdf", "purpose": "text_recognition", "expires_at": 1800000000},
            )

        mock_httpx(handler)
        result = await files_mod.upload_file(b"abc", "a.pdf", "text_recognition")
        assert seen["url"] == "https://api.deepseek.com/files"
        body = seen["body"]
        assert body.index(b'name="purpose"') < body.index(b'name="file"')
        assert b"2592000" in body
        assert b"created_at" in body
        assert result["id"] == "file-api-1"

    @pytest.mark.asyncio
    async def test_missing_key_raises(self, monkeypatch):
        monkeypatch.setattr(files_mod, "DEEPSEEK_API_KEY", "")
        with pytest.raises(FileApiError):
            await files_mod.upload_file(b"abc", "a.pdf", "text_recognition")

    @pytest.mark.asyncio
    async def test_upstream_error_is_readable(self, mock_httpx):
        mock_httpx(lambda request: httpx.Response(413, json={"error": {"message": "file is too large"}}))
        with pytest.raises(FileApiError) as exc:
            await files_mod.upload_file(b"abc", "a.pdf", "text_recognition")
        assert "DEEPSEEK" not in str(exc.value)

    @pytest.mark.asyncio
    async def test_malformed_response_raises(self, mock_httpx):
        mock_httpx(lambda request: httpx.Response(200, json={"no_id": True}))
        with pytest.raises(FileApiError):
            await files_mod.upload_file(b"abc", "a.pdf", "text_recognition")


class TestDelete:
    @pytest.mark.asyncio
    async def test_delete_returns_true_on_success(self, mock_httpx):
        seen = {}

        def handler(request):
            seen["method"] = request.method
            seen["url"] = str(request.url)
            return httpx.Response(200, json={"id": "file-api-1", "deleted": True})

        mock_httpx(handler)
        assert await files_mod.delete_file("file-api-1") is True
        assert seen["method"] == "DELETE"
        assert seen["url"] == "https://api.deepseek.com/files/file-api-1"

    @pytest.mark.asyncio
    async def test_delete_swallows_failure(self, mock_httpx):
        mock_httpx(lambda request: httpx.Response(500))
        assert await files_mod.delete_file("file-api-1") is False
```

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_deepseek_files.py -n 0`
Expected: FAIL（模块不存在）。

- [ ] **Step 3: 实现配置与客户端**

`config.py` 在语音段后追加：

```python
# 附件解析双轨：local 本地抽取（默认，离线可用）；deepseek 走 Files API 服务端解析（按页计费）。
ATTACHMENT_PARSER = _env_str("ATTACHMENT_PARSER", "local", allowed=("local", "deepseek"))
DEEPSEEK_FILE_PURPOSE = _env_str(
    "DEEPSEEK_FILE_PURPOSE", "text_recognition", allowed=("text_recognition", "rich_layout_recognition")
)
# 知识库 PDF 导入的识别引擎：local 用 pypdf；deepseek 用 OCR API（按页计费，失败回退 pypdf）。
KNOWLEDGE_OCR_PROVIDER = _env_str("KNOWLEDGE_OCR_PROVIDER", "local", allowed=("local", "deepseek"))
if ATTACHMENT_PARSER == "deepseek" and not DEEPSEEK_API_KEY:
    logger.warning("ATTACHMENT_PARSER=deepseek 但缺少 DEEPSEEK_API_KEY，附件按本地解析运行")
```

`.env.example` 与私有 `.env` 同步追加（注释一致）：

```bash
# 附件解析：local=本地抽取（默认）；deepseek=Files API 服务端解析（需 Key，按页计费）
ATTACHMENT_PARSER=local
# Files API 解析方式：text_recognition=纯文字；rich_layout_recognition=图文混排
DEEPSEEK_FILE_PURPOSE=text_recognition
# 知识库 PDF 导入识别：local=pypdf（默认）；deepseek=OCR API（按页计费，失败回退 pypdf）
KNOWLEDGE_OCR_PROVIDER=local
```

`endpoints.py` 追加 `FILES_PATH = "/files"`。

`app/services/deepseek/files.py`：

```python
"""DeepSeek Files API：上传解析与删除；purpose 字段必须先于 file。"""

from __future__ import annotations

import logging

import httpx

from app.config import DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL
from app.services.deepseek.endpoints import FILES_PATH, api_base


logger = logging.getLogger(__name__)

# 上传加服务端解析的总超时：解析最长 120 秒，留上传余量。
UPLOAD_TIMEOUT_SECONDS = 180.0
DELETE_TIMEOUT_SECONDS = 15.0
# 文件有效期 30 天，到期上游自动清理。
FILE_TTL_SECONDS = 2592000


class FileApiError(RuntimeError):
    """Files API 失败；消息是用户可读中文。"""


async def upload_file(data: bytes, filename: str, purpose: str) -> dict:
    """上传文件并等待服务端解析完成，返回文件对象（含 id 与 expires_at）。

    Args:
        data: 文件字节。
        filename: 文件名。
        purpose: text_recognition / rich_layout_recognition / user_data。

    Raises:
        FileApiError: 未配置、上游失败或响应畸形。
    """
    if not DEEPSEEK_API_KEY:
        raise FileApiError("文件解析服务未配置")
    url = f"{api_base(DEEPSEEK_BASE_URL)}{FILES_PATH}"
    # 有序元组列表保证 purpose 在 file 之前（官方硬要求，颠倒返回 400）。
    fields = [
        ("purpose", (None, purpose)),
        ("expires_after[anchor]", (None, "created_at")),
        ("expires_after[seconds]", (None, str(FILE_TTL_SECONDS))),
        ("file", (filename, data, "application/octet-stream")),
    ]
    try:
        async with httpx.AsyncClient(timeout=UPLOAD_TIMEOUT_SECONDS) as client:
            response = await client.post(
                url, headers={"Authorization": f"Bearer {DEEPSEEK_API_KEY}"}, files=fields
            )
    except httpx.HTTPError as e:
        logger.warning("Files upload failed: %s", e)
        raise FileApiError("文件解析暂时不可用，请稍后重试") from e
    if response.status_code != 200:
        logger.warning("Files upload returned HTTP %d", response.status_code)
        raise FileApiError("文件解析暂时不可用，请稍后重试")
    try:
        body = response.json()
    except ValueError as e:
        raise FileApiError("文件解析返回了无法解析的内容") from e
    if not isinstance(body, dict) or not isinstance(body.get("id"), str):
        raise FileApiError("文件解析返回了无法解析的内容")
    return body


async def delete_file(file_id: str) -> bool:
    """best-effort 删除远端文件；失败只记日志，不阻断调用方。"""
    if not DEEPSEEK_API_KEY or not file_id:
        return False
    url = f"{api_base(DEEPSEEK_BASE_URL)}{FILES_PATH}/{file_id}"
    try:
        async with httpx.AsyncClient(timeout=DELETE_TIMEOUT_SECONDS) as client:
            response = await client.request(
                "DELETE", url, headers={"Authorization": f"Bearer {DEEPSEEK_API_KEY}"}
            )
        return response.status_code == 200
    except httpx.HTTPError:
        logger.warning("Files delete failed for %s", file_id)
        return False
```

- [ ] **Step 4: 运行确认通过**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_deepseek_files.py tests/test_env_contract.py -n 0`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add backend/app/config.py backend/.env.example backend/app/services/deepseek/endpoints.py backend/app/services/deepseek/files.py backend/tests/test_deepseek_files.py
git commit -m "feat-261115-Files API 客户端与附件双轨配置"
```

---

### Task 2: 附件双轨接线

**Files:**

- Modify: `backend/app/database/models.py`（ChatAttachment 新列）
- Modify: `backend/app/database/session.py`（_run_migrations 加列）
- Modify: `backend/app/services/attachment_service.py`（load_for_send 带 file_id、ensure_deepseek_files、file_ids_for_sessions）
- Modify: `backend/app/services/agent_service.py`（input_file 块）
- Modify: `backend/app/routers/chat.py`（发送前 ensure、删除时清远端）
- Test: `backend/tests/test_attachments.py`（追加双轨契约类）

**Interfaces:**

- Consumes: Task 1 `upload_file`/`delete_file`/`FileApiError`；`ATTACHMENT_PARSER`/`DEEPSEEK_FILE_PURPOSE`。
- Produces: `attachment_service.ensure_deepseek_files(db, records) -> None`（就地给 record 设 `file_id`，失败留空走文本）；`file_ids_for_sessions(db, session_ids) -> list[str]`；`_build_human_content(content, images, files)` 三参。

- [ ] **Step 1: 写失败测试**

在 `backend/tests/test_attachments.py` 追加（沿用文件既有风格；服务层用例直接用 `async_session`）：

```python
class _FakeStorage:
    def __init__(self, data):
        self._data = data

    def load(self, key):
        return self._data

    def delete(self, key):
        pass


class TestDeepSeekParser:
    """附件双轨：惰性上传、失败回退、游客本地、input_file 块。"""

    def test_build_human_content_includes_input_file(self):
        from app.services.agent_service import _build_human_content

        blocks = _build_human_content("问题", [], [{"name": "a.pdf", "file_id": "file-api-1"}])
        assert {"type": "input_file", "file_id": "file-api-1"} in blocks
        assert any(
            b.get("type") == "text" and b.get("text") == "[文档附件：a.pdf]" for b in blocks
        )

    def test_build_human_content_without_files_keeps_shape(self):
        from app.services.agent_service import _build_human_content

        assert _build_human_content("问题", []) == "问题"

    def test_migration_covers_file_columns(self):
        import pathlib

        from app.database import session as session_module

        source = pathlib.Path(session_module.__file__).read_text(encoding="utf-8")
        assert "chat_attachments ADD COLUMN file_id" in source
        assert "chat_attachments ADD COLUMN file_expires_at" in source

    @pytest.mark.asyncio
    async def test_ensure_uploads_document_and_persists_file_id(self, monkeypatch):
        import app.services.attachment_service as att_mod
        from app.database.models import ChatAttachment
        from app.database.session import async_session
        from app.services.deepseek import files as files_api

        monkeypatch.setattr(att_mod, "ATTACHMENT_PARSER", "deepseek")
        calls = []

        async def fake_upload(data, filename, purpose):
            calls.append(filename)
            return {"id": "file-api-1", "expires_at": 4102444800}

        monkeypatch.setattr(files_api, "upload_file", fake_upload)
        monkeypatch.setattr(att_mod, "get_storage", lambda: _FakeStorage(b"pdf-bytes"))
        async with async_session() as db:
            db.add(
                ChatAttachment(
                    id="att-ds-1", owner="user:1", filename="a.pdf", mime="application/pdf",
                    size=9, kind="document", storage_key="att-ds-1.pdf", sha256="x", text="本地文本",
                )
            )
            await db.commit()
            records = [
                {"id": "att-ds-1", "name": "a.pdf", "kind": "document", "persistent": True,
                 "storage_key": "att-ds-1.pdf", "text": "本地文本", "file_id": None, "file_expires_at": None}
            ]
            await att_mod.ensure_deepseek_files(db, records)
            assert records[0]["file_id"] == "file-api-1"
            assert calls == ["a.pdf"]
            row = await db.get(ChatAttachment, "att-ds-1")
            assert row.file_id == "file-api-1"

    @pytest.mark.asyncio
    async def test_ensure_reuses_valid_file_id(self, monkeypatch):
        import app.services.attachment_service as att_mod
        from app.services.deepseek import files as files_api
        from app.utils.datetimes import now_local_naive
        from datetime import timedelta

        monkeypatch.setattr(att_mod, "ATTACHMENT_PARSER", "deepseek")
        calls = []

        async def fake_upload(data, filename, purpose):
            calls.append(filename)
            return {"id": "file-api-new"}

        monkeypatch.setattr(files_api, "upload_file", fake_upload)
        records = [
            {"id": "att-ds-2", "name": "a.pdf", "kind": "document", "persistent": True,
             "storage_key": "k", "text": "t", "file_id": "file-api-old",
             "file_expires_at": now_local_naive() + timedelta(days=10)}
        ]
        await att_mod.ensure_deepseek_files(None, records)
        assert calls == []
        assert records[0]["file_id"] == "file-api-old"

    @pytest.mark.asyncio
    async def test_ensure_falls_back_on_upload_error(self, monkeypatch):
        import app.services.attachment_service as att_mod
        from app.services.deepseek import files as files_api

        monkeypatch.setattr(att_mod, "ATTACHMENT_PARSER", "deepseek")

        async def fake_upload(data, filename, purpose):
            raise files_api.FileApiError("文件解析暂时不可用，请稍后重试")

        monkeypatch.setattr(files_api, "upload_file", fake_upload)
        monkeypatch.setattr(att_mod, "get_storage", lambda: _FakeStorage(b"pdf-bytes"))
        records = [
            {"id": "att-ds-3", "name": "a.pdf", "kind": "document", "persistent": True,
             "storage_key": "k", "text": "本地文本", "file_id": None, "file_expires_at": None}
        ]
        await att_mod.ensure_deepseek_files(None, records)
        assert records[0].get("file_id") is None
        assert records[0]["text"] == "本地文本"

    @pytest.mark.asyncio
    async def test_guest_image_text_skip_upload(self, monkeypatch):
        import app.services.attachment_service as att_mod
        from app.services.deepseek import files as files_api

        monkeypatch.setattr(att_mod, "ATTACHMENT_PARSER", "deepseek")
        calls = []

        async def fake_upload(data, filename, purpose):
            calls.append(filename)
            return {"id": "file-api-x"}

        monkeypatch.setattr(files_api, "upload_file", fake_upload)
        records = [
            {"id": "g", "kind": "document", "persistent": False, "storage_key": "k", "text": "t"},
            {"id": "i", "kind": "image", "persistent": True, "storage_key": "k"},
            {"id": "t", "kind": "text", "persistent": True, "storage_key": "k", "text": "t"},
        ]
        await att_mod.ensure_deepseek_files(None, records)
        assert calls == []
```

注意：`ensure_deepseek_files(None, records)` 传 None 作 db 仅用于不触库的分支（复用/跳过/上传失败回退不写库）；上传成功用例会写真库。

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_attachments.py -k DeepSeekParser -n 0`
Expected: FAIL。

- [ ] **Step 3: 模型与迁移**

`models.py` ChatAttachment 在 `text` 列后追加：

```python
    # deepseek 轨的 Files API 文件 id 与过期时间；本地轨为空。
    file_id = Column(String(128))
    file_expires_at = Column(DateTime)
```

`session.py` `_run_migrations` 按既有 `get_column_names` 形态追加（放在 chat_messages 段之后）：

```python
    # chat_attachments：附件双轨的 Files API 引用与过期时间
    attachment_cols = await get_column_names("chat_attachments")
    if "file_id" not in attachment_cols:
        await conn.execute(text("ALTER TABLE chat_attachments ADD COLUMN file_id VARCHAR(128)"))
    if "file_expires_at" not in attachment_cols:
        await conn.execute(text("ALTER TABLE chat_attachments ADD COLUMN file_expires_at DATETIME"))
```

- [ ] **Step 4: 服务层接线**

`attachment_service.py`：

1. 导入 `from app.config import ATTACHMENT_PARSER, DEEPSEEK_FILE_PURPOSE, MAX_ATTACHMENTS_PER_MESSAGE` 与 `from app.services.deepseek import files as files_api`（按实际包导出调整）。
2. `load_for_send` 的 record 追加 `"file_id": row.file_id, "file_expires_at": row.file_expires_at`。
3. 新增：

```python
async def ensure_deepseek_files(db: AsyncSession, records: list[dict]) -> None:
    """deepseek 轨：为登录用户的文档附件惰性上传 Files API，就地设置 file_id。

    失败只记日志并留空 file_id，调用方按本地抽取文本回退；游客、图片与纯文本不上传。

    Args:
        db: 请求会话。
        records: load_for_send 返回的附件记录。
    """
    if ATTACHMENT_PARSER != "deepseek":
        return
    for record in records:
        if not record.get("persistent") or record.get("kind") != "document":
            continue
        if record.get("file_id"):
            expires = record.get("file_expires_at")
            if expires is None or expires > now_local_naive() + timedelta(hours=1):
                continue
        try:
            data = await asyncio.to_thread(get_storage().load, record["storage_key"])
            uploaded = await files_api.upload_file(data, record["name"], DEEPSEEK_FILE_PURPOSE)
        except (OSError, files_api.FileApiError) as e:
            logger.warning("附件 Files API 上传失败，回退本地文本: %s", e)
            continue
        record["file_id"] = uploaded["id"]
        expires_at = uploaded.get("expires_at")
        record["file_expires_at"] = (
            datetime.fromtimestamp(expires_at) if isinstance(expires_at, (int, float)) else None
        )
        await db.execute(
            update(ChatAttachment)
            .where(ChatAttachment.id == record["id"])
            .values(file_id=record["file_id"], file_expires_at=record["file_expires_at"])
        )
        await db.commit()
```

（导入 `datetime`；`now_local_naive` 已有。expires_at 是 Unix 秒，转本地 naive 与全系统时区约定一致——先核对 utils/datetimes 是否有现成转换助手，有则用。）

4. 新增 `file_ids_for_sessions`（仿 storage_keys_for_sessions，select file_id 非空）与 `delete_remote_files(file_ids)`（async，逐个 best-effort `files_api.delete_file`）。

`agent_service.py`：

1. `_build_human_content(content, images, files=None)`：files 非空时同样产出 blocks，每个文件前加 `{"type":"text","text":f"[文档附件：{name}]"}`，再追加 `{"type":"input_file","file_id":fid}`。
2. run_stream 附件循环：`files = [item for item in attachment_list if item.get("file_id")]`；有 file_id 的项不再走 attachment_block 文本注入；调用改 `_build_human_content(content, images, files)`。

`routers/chat.py`：

1. 发送路径在 `load_for_send` 之后、`run_stream` 之前：`await attachment_service.ensure_deepseek_files(db, attachments)`（先定位实际变量名）。
2. 删除会话路径（单删与 batch-delete，grep `storage_keys_for_sessions` 找全调用点）：收集 file_ids，数据库删除提交后 `await attachment_service.delete_remote_files(file_ids)`。

- [ ] **Step 5: 运行确认通过**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_attachments.py tests/test_chat_streaming.py -n 0`
Expected: PASS。再跑全量 `pytest -q` 确认无回归。

- [ ] **Step 6: 提交**

```bash
git add backend/app/database/models.py backend/app/database/session.py backend/app/services/attachment_service.py backend/app/services/agent_service.py backend/app/routers/chat.py backend/tests/test_attachments.py
git commit -m "feat-261115-附件双轨接入 Files API 与本地回退"
```

---

### Task 3: OCR 服务与知识库 PDF 导入

**Files:**

- Create: `backend/app/services/deepseek/ocr.py`
- Modify: `backend/app/routers/knowledge.py`（_process_pdf_task 步骤 1）
- Test: `backend/tests/test_deepseek_ocr.py`（新建）

**Interfaces:**

- Consumes: `KNOWLEDGE_OCR_PROVIDER`、`DEEPSEEK_API_KEY`、`endpoints.tools_endpoint`（name="ocr"）。
- Produces: `ocr.recognize_document(file_path, purpose="text_recognition") -> str`（按页拼接、剥坐标标记；失败抛 `OcrError`）。

- [ ] **Step 1: 写失败测试**

新建 `backend/tests/test_deepseek_ocr.py`：

```python
"""OCR 客户端：multipart 顺序、按页拼接、标记剥离与错误映射。"""

import httpx
import pytest

import app.services.deepseek.ocr as ocr_mod
from app.services.deepseek.ocr import OcrError


@pytest.fixture(autouse=True)
def _stable_config(monkeypatch):
    monkeypatch.setattr(ocr_mod, "DEEPSEEK_API_KEY", "k")
    monkeypatch.setattr(ocr_mod, "DEEPSEEK_BASE_URL", "https://api.deepseek.com")


def _response(pages, **extra):
    body = {"id": "ocr-1", "object": "ocr.result", "purpose": "text_recognition", "page_count": len(pages), "pages": pages}
    body.update(extra)
    return httpx.Response(200, json=body)


class TestRecognize:
    @pytest.mark.asyncio
    async def test_joins_pages_and_strips_markers(self, mock_httpx, tmp_path):
        pdf = tmp_path / "a.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake")
        seen = {}

        def handler(request):
            seen["body"] = request.content
            return _response([
                {"index": 0, "text": "第一页<｜ref｜>标题<｜/ref｜><｜box｜>[[1,2,3,4]]<｜/box｜>", "finish_reason": "stop"},
                {"index": 1, "text": "第二页", "finish_reason": "stop"},
            ])

        mock_httpx(handler)
        text = await ocr_mod.recognize_document(str(pdf))
        assert seen["body"].index(b'name="purpose"') < seen["body"].index(b'name="file"')
        assert text == "第一页标题\n\n第二页"

    @pytest.mark.asyncio
    async def test_error_body_with_http_200_raises(self, mock_httpx, tmp_path):
        pdf = tmp_path / "a.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake")
        mock_httpx(lambda request: httpx.Response(200, json={"error": {"message": "OCR did not finish in time"}}))
        with pytest.raises(OcrError):
            await ocr_mod.recognize_document(str(pdf))

    @pytest.mark.asyncio
    async def test_http_error_raises_readable(self, mock_httpx, tmp_path):
        pdf = tmp_path / "a.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake")
        mock_httpx(lambda request: httpx.Response(402))
        with pytest.raises(OcrError) as exc:
            await ocr_mod.recognize_document(str(pdf))
        assert "DEEPSEEK" not in str(exc.value)

    @pytest.mark.asyncio
    async def test_missing_key_raises(self, monkeypatch, tmp_path):
        monkeypatch.setattr(ocr_mod, "DEEPSEEK_API_KEY", "")
        pdf = tmp_path / "a.pdf"
        pdf.write_bytes(b"x")
        with pytest.raises(OcrError):
            await ocr_mod.recognize_document(str(pdf))
```

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_deepseek_ocr.py -n 0`
Expected: FAIL。

- [ ] **Step 3: 实现 OCR 客户端**

`app/services/deepseek/ocr.py`：

```python
"""DeepSeek OCR：按页识别文档文字，剥离坐标标记后拼接。"""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path

import httpx

from app.config import DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL
from app.services.deepseek.endpoints import tools_endpoint


logger = logging.getLogger(__name__)

# 上传加识别的总超时：官方总时长上限 180 秒。
OCR_TIMEOUT_SECONDS = 200.0

_BOX_RE = re.compile(r"<｜box｜>.*?<｜/box｜>", re.DOTALL)
_REF_RE = re.compile(r"<｜/?ref｜>")


class OcrError(RuntimeError):
    """OCR 失败；消息是用户可读中文。"""


def _clean_page(text: str) -> str:
    """剥离坐标与引用标记，保留文字。"""
    return _REF_RE.sub("", _BOX_RE.sub("", text)).strip()


async def recognize_document(file_path: str, purpose: str = "text_recognition") -> str:
    """识别 PDF/Word/PPT/图片，返回按页拼接的纯文本。

    Args:
        file_path: 本地文件路径。
        purpose: text_recognition 或 rich_layout_recognition。

    Raises:
        OcrError: 未配置、上游失败、响应畸形或识别超时。
    """
    if not DEEPSEEK_API_KEY:
        raise OcrError("OCR 服务未配置")
    data = await asyncio.to_thread(Path(file_path).read_bytes)
    filename = Path(file_path).name
    fields = [
        ("purpose", (None, purpose)),
        ("file", (filename, data, "application/octet-stream")),
    ]
    try:
        async with httpx.AsyncClient(timeout=OCR_TIMEOUT_SECONDS) as client:
            response = await client.post(
                tools_endpoint(DEEPSEEK_BASE_URL, "ocr"),
                headers={"Authorization": f"Bearer {DEEPSEEK_API_KEY}"},
                files=fields,
            )
    except httpx.HTTPError as e:
        logger.warning("OCR request failed: %s", e)
        raise OcrError("文档识别暂时不可用，请稍后重试") from e
    if response.status_code != 200:
        logger.warning("OCR returned HTTP %d", response.status_code)
        raise OcrError("文档识别暂时不可用，请稍后重试")
    try:
        body = response.json()
    except ValueError as e:
        raise OcrError("文档识别返回了无法解析的内容") from e
    if not isinstance(body, dict):
        raise OcrError("文档识别返回了无法解析的内容")
    if isinstance(body.get("error"), dict):
        logger.warning("OCR error body: %s", body["error"].get("message"))
        raise OcrError("文档识别失败，请检查文件后重试")
    pages = body.get("pages")
    if not isinstance(pages, list) or not pages:
        raise OcrError("文档识别返回了无法解析的内容")
    parts = []
    for page in pages:
        if not isinstance(page, dict):
            continue
        if page.get("finish_reason") == "length":
            logger.warning("OCR page %s truncated", page.get("index"))
        text = _clean_page(page.get("text") or "")
        if text:
            parts.append(text)
    if not parts:
        raise OcrError("文档里没有可识别的文字")
    return "\n\n".join(parts)
```

- [ ] **Step 4: 知识库接线**

`routers/knowledge.py` `_process_pdf_task` 步骤 1 改为（导入 KNOWLEDGE_OCR_PROVIDER、DEEPSEEK_API_KEY 与 ocr 模块）：

```python
        # 步骤 1：从 PDF 提取文本（deepseek 轨走 OCR，失败回退 pypdf）
        raw_text = None
        if KNOWLEDGE_OCR_PROVIDER == "deepseek" and DEEPSEEK_API_KEY:
            try:
                raw_text = await ocr.recognize_document(file_path)
                logger.info("Step 1: OCR recognized %d chars", len(raw_text))
            except ocr.OcrError as e:
                logger.warning("OCR 失败，回退 pypdf: %s", e)
        if raw_text is None:
            raw_text = await asyncio.to_thread(DocumentService.extract_text_from_pdf, file_path, MAX_PDF_PAGES)
            logger.info("Step 1: extracted %d chars from PDF", len(raw_text))
```

补一个集成用例（放 test_deepseek_ocr.py 或既有 knowledge 测试文件）：monkeypatch ocr.recognize_document 与配置，断言 deepseek 轨调用 OCR、失败轨回退 pypdf（monkeypatch DocumentService.extract_text_from_pdf 计数）。

- [ ] **Step 5: 运行确认通过**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_deepseek_ocr.py tests/test_knowledge.py -n 0`
Expected: PASS（knowledge 测试文件名以实际为准）。

- [ ] **Step 6: 提交**

```bash
git add backend/app/services/deepseek/ocr.py backend/app/routers/knowledge.py backend/tests/test_deepseek_ocr.py
git commit -m "feat-261115-OCR 服务与知识库 PDF 导入双轨"
```

---

### Task 4: P3 文档同步与全量守卫

**Files:**

- Modify: `AGENTS.md`（§5.6 附件双轨、§8.2 OCR、§10.4 计数模板约束）
- Modify: `DEPLOY.md`（env、Files/OCR 计费、排障）
- Modify: `backend/README.md`、`frontend/README.md`（如需）

**Interfaces:**

- Consumes: Task 1–3 全部改动。
- Produces: 文档与代码一致，`python start.py --check` 全绿。

- [ ] **Step 1: 同步文档**

AGENTS.md §5.6 追加双轨契约：`ATTACHMENT_PARSER` 默认 local；deepseek 轨首次发送惰性上传、purpose 先于 file、30 天有效期、失败回退本地文本、游客/图片/纯文本不上传、`input_file` 块经 LangChain 原生透传（探针证实，无需补丁）、删除会话清远端文件。§8.2 补 OCR 双轨与回退。§10.4 自我约束补一条：路由计数依赖“N 个模块，M 个端点”相邻写法（附录 B.4）。DEPLOY.md 补三个 env、Files 按页计费与 OCR 1.5 元/千页、上传 120 秒解析超时排障。计数经 check_docs --fix。

- [ ] **Step 2: 格式化与全量守卫**

Run: `cd frontend && npx prettier --config .prettierrc --write ../AGENTS.md ../DEPLOY.md ../backend/README.md`
Run: `python start.py --check`
Expected: 全绿。

- [ ] **Step 3: 提交**

```bash
git add AGENTS.md DEPLOY.md backend/README.md README.md
git commit -m "docs-261115-同步附件双轨与 OCR 契约"
```
