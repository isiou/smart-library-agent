"""对话附件：抽取与暂存。

守两件事：

1) 不支持的格式必须明确报错。 把二进制当文本喂给模型，只会得到一段乱码加一个
   看似正常的回答 —— 那比直接报错难查得多。
2) 抽取结果要能直接注入上下文。 换行归一、压掉连续空行、按上限截断。

暂存部分只测纯生命周期（put / get / clear），它不碰数据库。
"""

from __future__ import annotations

import io
import pathlib
import zipfile

import pytest

from app.services import attachment_service as svc


def _docx_bytes(*paragraphs: str) -> bytes:
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    xml = f"<w:document><w:body>{body}</w:body></w:document>"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", xml)
    return buffer.getvalue()


class TestExtractText:
    def test_plain_text_is_normalised(self):
        text = svc.extract_text("笔记.txt", "第一行\r\n\r\n\r\n\r\n第二行".encode())
        assert text == "第一行\n\n第二行"

    def test_gbk_is_decoded(self):
        """中文用户导出的 csv 大多是 GBK，按 utf-8 硬解会整篇乱码。"""
        raw = "书名,作者\n红楼梦,曹雪芹".encode("gb18030")
        assert "红楼梦" in svc.extract_text("书目.csv", raw)

    def test_docx_is_read_from_ooxml(self):
        text = svc.extract_text("稿.docx", _docx_bytes("第一段", "第二段"))
        assert "第一段" in text and "第二段" in text

    def test_docx_entities_are_unescaped(self):
        assert "A&B" in svc.extract_text("稿.docx", _docx_bytes("A&amp;B"))

    def test_broken_docx_reports_clearly(self):
        with pytest.raises(ValueError, match="无法解析"):
            svc.extract_text("坏.docx", b"not a zip")

    @pytest.mark.parametrize("name", ["程序.exe", "压缩包.zip", "无扩展名"])
    def test_unsupported_suffix_is_rejected(self, name):
        with pytest.raises(ValueError, match="不支持的文件类型"):
            svc.extract_text(name, b"MZ")

    @pytest.mark.parametrize("raw", [b"", b"   \n\n  "])
    def test_blank_content_is_rejected(self, raw):
        with pytest.raises(ValueError, match="没有可读取的文字"):
            svc.extract_text("空.txt", raw)

    def test_truncates_to_the_limit(self):
        text = svc.extract_text("长.txt", ("字" * (svc.MAX_ATTACHMENT_CHARS + 500)).encode())
        assert len(text) == svc.MAX_ATTACHMENT_CHARS


class TestStore:
    def setup_method(self):
        svc.clear()

    def test_round_trip(self):
        saved = svc.put("论文.pdf", "正文内容", owner="user:1")
        assert saved["chars"] == 4
        assert saved["name"] == "论文.pdf"
        assert svc.get(saved["id"], owner="user:1") == {"name": "论文.pdf", "text": "正文内容"}

    def test_preview_is_bounded(self):
        assert len(svc.put("长.txt", "字" * 5000, owner="user:1")["preview"]) == 200

    def test_unknown_id_returns_none(self):
        assert svc.get("不存在的-id", owner="user:1") is None
        assert svc.get(None, owner="user:1") is None

    def test_name_is_stripped_of_paths(self):
        """名字来自客户端，不能让它带着路径回显到界面上。"""
        assert svc.put("/etc/passwd", "x", owner="user:1")["name"] == "passwd"

    def test_store_is_bounded(self):
        for i in range(svc.MAX_ATTACHMENTS + 5):
            svc.put(f"f{i}.txt", "x", owner="user:1")
        assert len(svc._STORE) <= svc.MAX_ATTACHMENTS

    def test_clear_empties_the_store(self):
        svc.put("a.txt", "x", owner="user:1")
        svc.clear()
        assert svc._STORE == {}

    def test_owner_mismatch_returns_none(self):
        """换号后不能读到上一位用户的附件。"""
        saved = svc.put("私有.txt", "机密", owner="user:1")
        assert svc.get(saved["id"], owner="user:2") is None
        assert svc.get(saved["id"], owner="guest:guest-abcd1234") is None
        assert svc.get(saved["id"], owner="user:1")["text"] == "机密"


class TestAttachmentNameContract:
    """附件名要落库并回放，否则刷新后「这条消息带过哪个文件」就消失了。

    这一条锁的是跨层契约（模型列 → 响应字段），任何一层漏了都会让附件卡片
    在刷新后静默不见 —— 那种缺失不会有异常，只会让人觉得「我明明传了」。
    """

    def test_model_declares_the_column(self):
        from app.database.models import ChatMessage

        assert "attachment_name" in ChatMessage.__table__.columns

    def test_response_exposes_the_field(self):
        from app.schemas.chat import MessageResponse

        assert "attachment_name" in MessageResponse.model_fields

    def test_migration_covers_the_column(self):
        """列加了但没进 `_run_migrations`，存量数据库会一直缺这一列。"""
        from app.database import session as session_module

        source = pathlib.Path(session_module.__file__).read_text(encoding="utf-8")
        assert "chat_messages ADD COLUMN attachment_name" in source


class TestUploadEndpointOwnership:
    """游客上传必须绑定会话；没有会话的匿名上传直接拒绝。"""

    def test_guest_upload_without_session_is_rejected(self, client):
        response = client.post(
            "/api/v1/chat/attachments",
            files={"file": ("note.txt", b"hello", "text/plain")},
        )
        assert response.status_code == 422

    def test_guest_upload_with_session_is_accepted(self, client):
        response = client.post(
            "/api/v1/chat/attachments",
            data={"session_id": "guest-abcdefgh"},
            files={"file": ("note.txt", b"hello", "text/plain")},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["name"] == "note.txt"
        assert body["chars"] == 5
