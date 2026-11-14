"""对话附件的抽取、图片识别、归属隔离与多附件消息契约。"""

from __future__ import annotations

import io
import time
import zipfile

import pytest

from app.services import attachment_service as svc


def _docx_bytes(*paragraphs: str) -> bytes:
    """生成含指定段落的最小 DOCX 字节。"""
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    xml = f"<w:document><w:body>{body}</w:body></w:document>"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", xml)
    return buffer.getvalue()


_PNG = b"\x89PNG\r\n\x1a\n" + b"fake-png-body"


class TestExtractText:
    """附件文本抽取与格式校验。"""

    def test_plain_text_is_normalised(self):
        """纯文本归一换行符与连续空行。"""
        text = svc.extract_text("笔记.txt", "第一行\r\n\r\n\r\n\r\n第二行".encode())
        assert text == "第一行\n\n第二行"

    def test_gbk_is_decoded(self):
        """GBK 编码的 csv 能正确解码。"""
        raw = "书名,作者\n红楼梦,曹雪芹".encode("gb18030")
        assert "红楼梦" in svc.extract_text("书目.csv", raw)

    def test_docx_is_read_from_ooxml(self):
        """从 DOCX 的 OOXML 读取段落正文。"""
        text = svc.extract_text("稿.docx", _docx_bytes("第一段", "第二段"))
        assert "第一段" in text and "第二段" in text

    def test_docx_entities_are_unescaped(self):
        """DOCX 中的 XML 实体被还原。"""
        assert "A&B" in svc.extract_text("稿.docx", _docx_bytes("A&amp;B"))

    def test_broken_docx_reports_clearly(self):
        """损坏的 DOCX 报出明确的解析错误。"""
        with pytest.raises(ValueError, match="无法解析"):
            svc.extract_text("坏.docx", b"not a zip")

    @pytest.mark.parametrize("name", ["程序.exe", "压缩包.zip", "无扩展名"])
    def test_unsupported_suffix_is_rejected(self, name):
        """不支持的扩展名被明确拒绝。"""
        with pytest.raises(ValueError, match="不支持的文件类型"):
            svc.extract_text(name, b"MZ")

    @pytest.mark.parametrize("raw", [b"", b"   \n\n  "])
    def test_blank_content_is_rejected(self, raw):
        """空白内容报没有可读取的文字。"""
        with pytest.raises(ValueError, match="没有可读取的文字"):
            svc.extract_text("空.txt", raw)

    def test_truncates_to_the_limit(self):
        """超长正文按字符上限截断。"""
        text = svc.extract_text("长.txt", ("字" * (svc.MAX_ATTACHMENT_CHARS + 500)).encode())
        assert len(text) == svc.MAX_ATTACHMENT_CHARS


class TestPrepare:
    """prepare 生成 MIME、kind 与抽取结果。"""

    def test_text_file_gets_mime_and_kind(self):
        """文本文件得到正确的 MIME 与 kind。"""
        prepared = svc.prepare("笔记.md", "正文".encode())
        assert prepared["kind"] == "text"
        assert prepared["mime"] == "text/markdown"
        assert prepared["chars"] == 2
        assert prepared["text"] == "正文"

    def test_pdf_is_a_document(self, monkeypatch):
        """PDF 归为 document 并携带抽取正文。"""
        monkeypatch.setattr(svc, "extract_text", lambda name, data: "PDF 正文")
        prepared = svc.prepare("论文.pdf", b"%PDF-1.4 fake")
        assert prepared["kind"] == "document"
        assert prepared["mime"] == "application/pdf"
        assert prepared["text"] == "PDF 正文"

    def test_png_is_kept_as_image_with_no_text(self):
        """PNG 归为 image 且不做文本抽取。"""
        prepared = svc.prepare("图.png", _PNG)
        assert prepared["kind"] == "image"
        assert prepared["mime"] == "image/png"
        assert prepared["text"] is None
        assert prepared["chars"] == 0

    def test_fake_png_is_rejected(self):
        """文件头不符的伪造图片被拒绝。"""
        with pytest.raises(ValueError, match="图片格式无法识别"):
            svc.prepare("图.png", b"<html>not an image</html>")

    @pytest.mark.parametrize(
        ("name", "head", "mime"),
        [
            ("a.jpg", b"\xff\xd8\xff\xe0", "image/jpeg"),
            ("a.gif", b"GIF89a", "image/gif"),
            ("a.webp", b"RIFF\x00\x00\x00\x00WEBP", "image/webp"),
        ],
    )
    def test_image_signature_wins_over_suffix(self, name, head, mime):
        """图片 MIME 以文件头为准而非扩展名。"""
        assert svc.prepare(name, head + b"body")["mime"] == mime


class TestGuestStore:
    """游客内存暂存的归属与配额淘汰。"""

    def setup_method(self):
        """每个用例前清空游客暂存。"""
        svc.clear()

    async def test_round_trip_with_owner_check(self):
        """游客附件只能被同一归属读回。"""
        prepared = svc.prepare("笔记.txt", "正文内容".encode())
        saved = await svc.save_upload(
            None,
            prepared=prepared,
            data="正文内容".encode(),
            owner="guest:guest-abcd1234",
            user_id=None,
        )
        records = await svc.load_for_send(None, [saved["id"]], owner="guest:guest-abcd1234", user_id=None)
        assert records[0]["text"] == "正文内容"
        assert await svc.load_for_send(None, [saved["id"]], owner="guest:guest-other123", user_id=None) == []

    async def test_guest_quota_evicts_oldest_of_same_owner(self):
        """单归属超配额时只淘汰自己最早的附件，不动其他归属。"""
        prepared = svc.prepare("a.txt", b"x")
        first = await svc.save_upload(
            None, prepared=prepared, data=b"x", owner="guest:guest-aaaaaaaa", user_id=None
        )
        for _ in range(svc.MAX_ATTACHMENTS_PER_OWNER):
            await svc.save_upload(
                None, prepared=prepared, data=b"x", owner="guest:guest-aaaaaaaa", user_id=None
            )
        other = await svc.save_upload(
            None, prepared=prepared, data=b"x", owner="guest:guest-bbbbbbbb", user_id=None
        )

        assert await svc.load_for_send(None, [first["id"]], owner="guest:guest-aaaaaaaa", user_id=None) == []
        assert await svc.load_for_send(None, [other["id"]], owner="guest:guest-bbbbbbbb", user_id=None)

    async def test_guest_byte_cap_evicts_old_entries(self, monkeypatch):
        """游客附件保留原始字节，只按条数限制会让匿名上传占满内存。"""
        monkeypatch.setattr(svc, "MAX_GUEST_BYTES", 10)
        prepared = svc.prepare("a.txt", b"123456")
        first = await svc.save_upload(
            None, prepared=prepared, data=b"123456", owner="guest:guest-aaaaaaaa", user_id=None
        )
        second = await svc.save_upload(
            None, prepared=prepared, data=b"123456", owner="guest:guest-bbbbbbbb", user_id=None
        )
        assert svc._guest_bytes() <= 10
        assert await svc.load_for_send(None, [first["id"]], owner="guest:guest-aaaaaaaa", user_id=None) == []
        assert await svc.load_for_send(None, [second["id"]], owner="guest:guest-bbbbbbbb", user_id=None)

    async def test_global_eviction_skips_fresh_entries(self):
        """暂存满时新附件仍可写入且总容量不超限。"""
        now = time.time()
        svc._GUEST_STORE.clear()
        prepared = svc.prepare("new.txt", b"x")
        for i in range(svc.MAX_ATTACHMENTS):
            svc._GUEST_STORE[f"fresh-{i}"] = {
                "name": f"f{i}",
                "text": "x",
                "owner": f"guest:guest-{i:08d}",
                "created_at": now,
            }
        saved = await svc.save_upload(
            None, prepared=prepared, data=b"x", owner="guest:guest-99999999", user_id=None
        )
        assert await svc.load_for_send(None, [saved["id"]], owner="guest:guest-99999999", user_id=None)
        assert len(svc._GUEST_STORE) == svc.MAX_ATTACHMENTS


class TestPersistentAttachments:
    """登录用户附件的上传、下载与归属隔离。"""

    def test_upload_download_and_owner_isolation(self, client, student, admin):
        """所有者可下载原件，其他账号得到 404。"""
        response = client.post(
            "/api/v1/chat/attachments",
            files={"file": ("笔记.txt", b"hello", "text/plain")},
            headers=student,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["kind"] == "text"
        assert body["size"] == 5

        download = client.get(f"/api/v1/chat/attachments/{body['id']}", headers=student)
        assert download.status_code == 200
        assert download.content == b"hello"

        # 另一个账号既不能下载，也不能从上传结果里推断 id 是否存在
        assert client.get(f"/api/v1/chat/attachments/{body['id']}", headers=admin).status_code == 404

    def test_image_upload_requires_vision_model(self, client, student, monkeypatch):
        """视觉模型可用时才允许上传图片。"""
        from app.routers import chat as chat_router

        monkeypatch.setattr(chat_router, "vision_available", lambda: False)
        rejected = client.post(
            "/api/v1/chat/attachments",
            files={"file": ("图.png", _PNG, "image/png")},
            headers=student,
        )
        assert rejected.status_code == 422

        monkeypatch.setattr(chat_router, "vision_available", lambda: True)
        accepted = client.post(
            "/api/v1/chat/attachments",
            files={"file": ("图.png", _PNG, "image/png")},
            headers=student,
        )
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["kind"] == "image"


class TestMultiAttachmentMessage:
    """多附件消息的绑定与历史回放。"""

    def test_two_files_are_bound_and_replayed(self, client, student, monkeypatch):
        """两个附件随消息注入并在历史回放，消费后不可复用。"""
        from app.routers import chat as chat_router
        from app.services import chat_title_service

        captured = {}

        async def fake_run_stream(messages, **kwargs):
            """捕获附件参数的流式桩。"""
            captured["attachments"] = kwargs.get("attachments")
            yield {"type": "token", "data": {"text": "已读取。"}}
            yield {"type": "done", "data": {}}

        async def fake_title(content: str) -> str:
            """返回固定会话标题的桩。"""
            return "多附件验证"

        monkeypatch.setattr(chat_router.AgentService, "run_stream", staticmethod(fake_run_stream))
        monkeypatch.setattr(chat_title_service, "generate_session_title", fake_title)

        created = client.post("/api/v1/chat/sessions", json={}, headers=student)
        session_id = created.json()["id"]
        try:
            ids = []
            for name, payload in (("a.txt", b"aaa"), ("b.txt", b"bbb")):
                upload = client.post(
                    "/api/v1/chat/attachments",
                    files={"file": (name, payload, "text/plain")},
                    headers=student,
                )
                assert upload.status_code == 200, upload.text
                ids.append(upload.json()["id"])

            response = client.post(
                "/api/v1/chat/messages",
                json={
                    "session_id": session_id,
                    "content": "两个文件都读一下",
                    "attachment_ids": ids,
                },
                headers=student,
            )
            assert response.status_code == 200, response.text
            assert [item["text"] for item in captured["attachments"]] == ["aaa", "bbb"]

            history = client.get(f"/api/v1/chat/sessions/{session_id}/messages", headers=student)
            user = next(m for m in history.json() if m["role"] == "user")
            assert [item["name"] for item in user["attachments"]] == ["a.txt", "b.txt"]
            # 单附件兼容字段不会把所有名字拼成一条
            assert user["attachment_name"] is None

            # 已被消费的附件不能再次随消息发出
            reused = client.post(
                "/api/v1/chat/messages",
                json={
                    "session_id": session_id,
                    "content": "再读一次",
                    "attachment_ids": ids,
                },
                headers=student,
            )
            assert reused.status_code == 422
        finally:
            client.delete(f"/api/v1/chat/sessions/{session_id}", headers=student)


class TestImageContext:
    """图片附件的多模态内容块构造。"""

    def test_no_image_keeps_plain_string(self):
        """没有图片时保持纯文本问题。"""
        from app.services.agent_service import _build_human_content

        assert _build_human_content("问题", []) == "问题"

    def test_image_becomes_native_content_block(self):
        """图片转成原生 image_url 内容块。"""
        from app.services.agent_service import _build_human_content

        blocks = _build_human_content(
            "这是什么？",
            [{"name": "图.png", "mime": "image/png", "data": _PNG}],
        )
        assert blocks[0] == {"type": "text", "text": "这是什么？"}
        assert blocks[1] == {"type": "text", "text": "[图片附件：图.png]"}
        assert blocks[2]["type"] == "image_url"
        assert blocks[2]["image_url"]["url"].startswith("data:image/png;base64,")


class TestGuestMessage:
    """游客附件的一次性消费。"""

    def test_guest_attachments_are_consumed_by_the_message(self, client, monkeypatch):
        """游客附件发送后即被消费，重复使用返回 422。"""
        from app.routers import chat as chat_router

        captured = {}

        async def fake_run_stream(messages, **kwargs):
            """捕获附件参数的流式桩。"""
            captured["attachments"] = kwargs.get("attachments")
            yield {"type": "token", "data": {"text": "收到。"}}
            yield {"type": "done", "data": {}}

        monkeypatch.setattr(chat_router.AgentService, "run_stream", staticmethod(fake_run_stream))
        session_id = "guest-abcdefgh"
        upload = client.post(
            "/api/v1/chat/attachments",
            data={"session_id": session_id},
            files={"file": ("访客.txt", "访客内容", "text/plain")},
        )
        assert upload.status_code == 200, upload.text
        attachment_id = upload.json()["id"]

        payload = {
            "session_id": session_id,
            "content": "读一下",
            "attachment_ids": [attachment_id],
        }
        first = client.post("/api/v1/chat/messages", json=payload)
        assert first.status_code == 200, first.text
        assert captured["attachments"][0]["text"] == "访客内容"

        # 游客附件发出后即消费，不能被下一条消息重复使用
        second = client.post("/api/v1/chat/messages", json=payload)
        assert second.status_code == 422


class TestAttachmentContract:
    """附件元数据落库、回放与迁移的三层契约。"""

    def test_model_declares_multi_attachment_column(self):
        """模型声明 attachments 列与 chat_attachments 表。"""
        from app.database.models import ChatAttachment, ChatMessage

        assert "attachments" in ChatMessage.__table__.columns
        assert ChatAttachment.__tablename__ == "chat_attachments"

    def test_response_exposes_both_fields(self):
        """请求与响应 schema 同时暴露新旧附件字段。"""
        from app.schemas.chat import MessageRequest, MessageResponse

        assert "attachments" in MessageResponse.model_fields
        assert "attachment_name" in MessageResponse.model_fields
        assert "attachment_ids" in MessageRequest.model_fields

    def test_migration_covers_the_column(self):
        """附件列被 `_run_migrations` 的迁移覆盖。"""
        import pathlib

        from app.database import session as session_module

        source = pathlib.Path(session_module.__file__).read_text(encoding="utf-8")
        assert "chat_messages ADD COLUMN attachment_name" in source
        assert "chat_messages ADD COLUMN attachments" in source
