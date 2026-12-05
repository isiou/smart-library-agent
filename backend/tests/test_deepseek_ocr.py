"""OCR 客户端：multipart 顺序、按页拼接、标记剥离与错误映射"""

import types

import httpx
import pytest
from fastapi import HTTPException

import app.services.deepseek.ocr as ocr_mod
from app.services.deepseek.ocr import OcrError
from app.utils import rate_limit


@pytest.fixture(autouse=True)
def _stable_config(monkeypatch):
    """固定 Key 与基址，避免读到开发者本机配置"""
    monkeypatch.setattr(ocr_mod, "DEEPSEEK_API_KEY", "k")
    monkeypatch.setattr(ocr_mod, "DEEPSEEK_BASE_URL", "https://api.deepseek.com")


def _response(pages, **extra):
    """构造一份成功的 OCR 响应体"""
    body = {
        "id": "ocr-1",
        "object": "ocr.result",
        "purpose": "text_recognition",
        "page_count": len(pages),
        "pages": pages,
    }
    body.update(extra)
    return httpx.Response(200, json=body)


class TestRecognize:
    """识别请求的形状与文本拼接"""

    @pytest.mark.asyncio
    async def test_joins_pages_and_strips_markers(self, mock_httpx, tmp_path):
        """测试joinspagesstripsmarkers信息

        Args:
            mock_httpx: 参数值
            tmp_path: 参数值

        Returns:
            处理结果
        """
        pdf = tmp_path / "a.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake")
        seen = {}

        def handler(request):
            """处理器信息

            Args:
                request: 请求参数

            Returns:
                处理结果
            """
            seen["body"] = request.content
            return _response(
                [
                    {
                        "index": 0,
                        "text": "第一页<｜ref｜>标题<｜/ref｜><｜box｜>[[1,2,3,4]]<｜/box｜>",
                        "finish_reason": "stop",
                    },
                    {"index": 1, "text": "第二页", "finish_reason": "stop"},
                ]
            )

        mock_httpx(handler)
        text = await ocr_mod.recognize_document(str(pdf))
        assert seen["body"].index(b'name="purpose"') < seen["body"].index(b'name="file"')
        assert text == "第一页标题\n\n第二页"

    @pytest.mark.asyncio
    async def test_error_body_with_http_200_raises(self, mock_httpx, tmp_path):
        """测试错误bodyHTTP200抛出信息"""
        pdf = tmp_path / "a.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake")
        mock_httpx(
            lambda request: httpx.Response(200, json={"error": {"message": "OCR did not finish in time"}})
        )
        with pytest.raises(OcrError):
            await ocr_mod.recognize_document(str(pdf))

    @pytest.mark.asyncio
    async def test_http_error_raises_readable(self, mock_httpx, tmp_path):
        """测试HTTP错误抛出readable信息"""
        pdf = tmp_path / "a.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake")
        mock_httpx(lambda request: httpx.Response(402))
        with pytest.raises(OcrError) as exc:
            await ocr_mod.recognize_document(str(pdf))
        assert "DEEPSEEK" not in str(exc.value)

    @pytest.mark.asyncio
    async def test_missing_key_raises(self, monkeypatch, tmp_path):
        """测试缺失键抛出信息"""
        monkeypatch.setattr(ocr_mod, "DEEPSEEK_API_KEY", "")
        pdf = tmp_path / "a.pdf"
        pdf.write_bytes(b"x")
        with pytest.raises(OcrError):
            await ocr_mod.recognize_document(str(pdf))

    @pytest.mark.asyncio
    async def test_pages_without_text_raises(self, mock_httpx, tmp_path):
        """整份文档没有可保留文字时不能返回空串，调用方需要回退"""
        pdf = tmp_path / "a.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake")
        mock_httpx(lambda request: _response([{"index": 0, "text": "  ", "finish_reason": "stop"}]))
        with pytest.raises(OcrError):
            await ocr_mod.recognize_document(str(pdf))

    @pytest.mark.asyncio
    async def test_malformed_base_url_raises_ocr_error(self, mock_httpx, monkeypatch, tmp_path):
        """畸形基址在组装请求时抛 InvalidURL，必须折算成 OcrError 才能回退"""
        calls = []

        def handler(request):
            """处理器信息"""
            calls.append(str(request.url))
            return _response([{"index": 0, "text": "x", "finish_reason": "stop"}])

        mock_httpx(handler)
        monkeypatch.setattr(ocr_mod, "DEEPSEEK_BASE_URL", "http://[::1")
        pdf = tmp_path / "a.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake")
        with pytest.raises(OcrError):
            await ocr_mod.recognize_document(str(pdf))
        assert calls == []


async def _insert_placeholder(title: str) -> int:
    """写入一条 processing 占位条目"""
    from app.database.models import KnowledgeEntry
    from app.database.session import async_session

    async with async_session() as session:
        entry = KnowledgeEntry(
            title=title,
            content="",
            category="通用资料",
            source="PDF 文档导入",
            status="processing",
        )
        session.add(entry)
        await session.commit()
        await session.refresh(entry)
        return entry.id


async def _read_entry(entry_id: int):
    """读取占位条目的当前状态"""
    from app.database.models import KnowledgeEntry
    from app.database.session import async_session

    async with async_session() as session:
        return await session.get(KnowledgeEntry, entry_id)


async def _delete_entry(entry_id: int) -> None:
    """清理用例写入的条目"""
    from sqlalchemy import delete

    from app.database.models import KnowledgeEntry
    from app.database.session import async_session

    async with async_session() as session:
        await session.execute(delete(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
        await session.commit()


def _wire_pipeline(monkeypatch, calls: dict, *, provider: str, ocr_result, api_key: str = "k"):
    """把流水线步骤 1 的外部依赖换成计数替身"""
    from app.routers import knowledge as knowledge_router

    async def fake_ocr(file_path, purpose="text_recognition"):
        """fakeocr信息"""
        calls["ocr"] += 1
        calls["purpose"] = purpose
        if isinstance(ocr_result, Exception):
            raise ocr_result
        return ocr_result

    def fake_pypdf(file_path, max_pages=None):
        """fakepypdf信息"""
        calls["pypdf"] += 1
        return "pypdf 正文"

    monkeypatch.setattr(knowledge_router, "KNOWLEDGE_OCR_PROVIDER", provider)
    monkeypatch.setattr(knowledge_router, "DEEPSEEK_API_KEY", api_key)
    monkeypatch.setattr(knowledge_router.ocr, "recognize_document", fake_ocr)
    monkeypatch.setattr(
        knowledge_router.DocumentService,
        "extract_text_from_pdf",
        staticmethod(fake_pypdf),
    )
    monkeypatch.setattr(
        knowledge_router.RAGService,
        "replace_entry_vectors",
        staticmethod(lambda **kwargs: 1),
    )


async def _run_pipeline(tmp_path, entry_marker: str) -> tuple[int, object]:
    """跑一次不整理档的 PDF 流水线，返回条目 id 与条目快照"""
    from app.routers.knowledge import _process_pdf_task

    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    entry_id = await _insert_placeholder(entry_marker)
    await _process_pdf_task(entry_id, str(pdf), entry_marker, "通用资料", False, "")
    return entry_id, await _read_entry(entry_id)


class TestKnowledgeWiring:
    """知识库流水线步骤 1：deepseek 轨走 OCR，失败回退 pypdf"""

    @pytest.mark.asyncio
    async def test_deepseek_track_uses_ocr(self, monkeypatch, tmp_path):
        """测试DeepSeektrack使用ocr信息

        Args:
            monkeypatch: 参数值
            tmp_path: 参数值
        """
        calls = {"ocr": 0, "pypdf": 0}
        _wire_pipeline(monkeypatch, calls, provider="deepseek", ocr_result="OCR 正文")
        entry_id, entry = await _run_pipeline(tmp_path, "OCR 命中用例")
        try:
            assert calls["ocr"] == 1
            assert calls["pypdf"] == 0
            assert calls["purpose"] == "text_recognition"
            assert entry.status == "completed"
            assert "OCR 正文" in entry.content
        finally:
            await _delete_entry(entry_id)

    @pytest.mark.asyncio
    async def test_ocr_failure_falls_back_to_pypdf(self, monkeypatch, tmp_path):
        """测试ocr失败fallspypdf信息"""
        calls = {"ocr": 0, "pypdf": 0}
        _wire_pipeline(monkeypatch, calls, provider="deepseek", ocr_result=OcrError("识别失败"))
        entry_id, entry = await _run_pipeline(tmp_path, "OCR 回退用例")
        try:
            assert calls["ocr"] == 1
            assert calls["pypdf"] == 1
            assert entry.status == "completed"
            assert "pypdf 正文" in entry.content
        finally:
            await _delete_entry(entry_id)

    @pytest.mark.asyncio
    async def test_local_provider_skips_ocr(self, monkeypatch, tmp_path):
        """测试本地提供方跳过ocr信息"""
        calls = {"ocr": 0, "pypdf": 0}
        _wire_pipeline(monkeypatch, calls, provider="local", ocr_result="不该被调用")
        entry_id, entry = await _run_pipeline(tmp_path, "本地轨用例")
        try:
            assert calls["ocr"] == 0
            assert calls["pypdf"] == 1
            assert "pypdf 正文" in entry.content
        finally:
            await _delete_entry(entry_id)

    @pytest.mark.asyncio
    async def test_missing_key_skips_ocr(self, monkeypatch, tmp_path):
        """provider 选了 deepseek 但没有 Key 时不发请求，直接用 pypdf"""
        calls = {"ocr": 0, "pypdf": 0}
        _wire_pipeline(monkeypatch, calls, provider="deepseek", ocr_result="不该被调用", api_key="")
        entry_id, entry = await _run_pipeline(tmp_path, "缺 Key 用例")
        try:
            assert calls["ocr"] == 0
            assert calls["pypdf"] == 1
            assert "pypdf 正文" in entry.content
        finally:
            await _delete_entry(entry_id)


class TestUploadQuota:
    """上传端点的管理端 AI 配额：OCR 轨是付费调用，与整理开关无关"""

    @classmethod
    def _consume_admin_ai(cls, client, admin, times: int = 1) -> None:
        """直接向管理端 AI 桶记账，主体与端点解析结果一致"""
        admin_id = client.get("/api/v1/auth/me", headers=admin).json()["id"]
        request = types.SimpleNamespace(client=None, headers={})
        user = types.SimpleNamespace(id=admin_id)
        for _ in range(times):
            rate_limit.check(request, user, limit=rate_limit.ADMIN_AI_LIMIT, scope="admin_ai")

    @staticmethod
    def _upload(client, admin, *, refine: str):
        """以管理员身份上传一份内容非法的 PDF，请求只走到限流与文件校验"""
        return client.post(
            "/api/v1/knowledge/upload-pdf",
            files={"file": ("quota.pdf", b"%PDF-1.4\nfake", "application/pdf")},
            data={"refine": refine},
            headers=admin,
        )

    def test_deepseek_track_counts_admin_ai_without_refine(self, client, admin, monkeypatch):
        """deepseek 轨的 OCR 不看整理开关，未整理也要占用管理端 AI 配额"""
        from app.routers import knowledge as knowledge_router

        monkeypatch.setattr(knowledge_router, "KNOWLEDGE_OCR_PROVIDER", "deepseek")
        monkeypatch.setattr(knowledge_router, "DEEPSEEK_API_KEY", "k")
        # 留最后一个名额给这次上传
        self._consume_admin_ai(client, admin, rate_limit.ADMIN_AI_LIMIT[1] - 1)

        response = self._upload(client, admin, refine="false")
        assert response.status_code != 429

        # 唯一剩余名额已被 OCR 轨用掉，桶随之用尽
        with pytest.raises(HTTPException) as excinfo:
            self._consume_admin_ai(client, admin)
        assert excinfo.value.status_code == 429

    def test_local_track_skips_admin_ai_without_refine(self, client, admin, monkeypatch):
        """local 轨没有付费调用，未整理时不动管理端 AI 配额"""
        from app.routers import knowledge as knowledge_router

        monkeypatch.setattr(knowledge_router, "KNOWLEDGE_OCR_PROVIDER", "local")
        # 留最后一个名额：本地轨必须原样留着
        self._consume_admin_ai(client, admin, rate_limit.ADMIN_AI_LIMIT[1] - 1)

        response = self._upload(client, admin, refine="false")
        assert response.status_code != 429

        self._consume_admin_ai(client, admin)
        with pytest.raises(HTTPException) as excinfo:
            self._consume_admin_ai(client, admin)
        assert excinfo.value.status_code == 429
