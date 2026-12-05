"""Files API 客户端：purpose 字段顺序、有效期、错误映射与删除"""

import httpx
import pytest

import app.services.deepseek.files as files_mod
from app.services.deepseek.files import FileApiError


@pytest.fixture(autouse=True)
def _stable_config(monkeypatch):
    """stable配置信息"""
    monkeypatch.setattr(files_mod, "DEEPSEEK_API_KEY", "k")
    monkeypatch.setattr(files_mod, "DEEPSEEK_BASE_URL", "https://api.deepseek.com")


class TestUpload:
    @pytest.mark.asyncio
    async def test_purpose_precedes_file_and_expiry_sent(self, mock_httpx):
        """测试purposeprecedes文件expirysent信息

        Args:
            mock_httpx: 参数值

        Returns:
            处理结果
        """
        seen = {}

        def handler(request):
            """处理器信息

            Args:
                request: 请求参数

            Returns:
                处理结果
            """
            seen["url"] = str(request.url)
            seen["body"] = request.content
            return httpx.Response(
                200,
                json={
                    "id": "file-api-1",
                    "object": "file",
                    "bytes": 3,
                    "filename": "a.pdf",
                    "purpose": "text_recognition",
                    "expires_at": 1800000000,
                },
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
        """测试缺失键抛出信息"""
        monkeypatch.setattr(files_mod, "DEEPSEEK_API_KEY", "")
        with pytest.raises(FileApiError):
            await files_mod.upload_file(b"abc", "a.pdf", "text_recognition")

    @pytest.mark.asyncio
    async def test_upstream_error_is_readable(self, mock_httpx):
        """测试upstream错误判断readable信息"""
        mock_httpx(lambda request: httpx.Response(413, json={"error": {"message": "file is too large"}}))
        with pytest.raises(FileApiError) as exc:
            await files_mod.upload_file(b"abc", "a.pdf", "text_recognition")
        assert "DEEPSEEK" not in str(exc.value)

    @pytest.mark.asyncio
    async def test_malformed_response_raises(self, mock_httpx):
        """测试malformed响应抛出信息"""
        mock_httpx(lambda request: httpx.Response(200, json={"no_id": True}))
        with pytest.raises(FileApiError):
            await files_mod.upload_file(b"abc", "a.pdf", "text_recognition")

    @pytest.mark.asyncio
    async def test_client_error_does_not_suggest_retry(self, mock_httpx):
        """测试客户端错误doessuggestretry信息"""
        mock_httpx(lambda request: httpx.Response(422, json={"error": {"message": "unsupported"}}))
        with pytest.raises(FileApiError) as exc:
            await files_mod.upload_file(b"abc", "a.pdf", "text_recognition")
        assert "文件格式或大小不受支持" in str(exc.value)
        assert "稍后重试" not in str(exc.value)

    @pytest.mark.asyncio
    async def test_server_error_suggests_retry(self, mock_httpx):
        """测试服务端错误suggestsretry信息"""
        mock_httpx(lambda request: httpx.Response(500))
        with pytest.raises(FileApiError) as exc:
            await files_mod.upload_file(b"abc", "a.pdf", "text_recognition")
        assert "稍后重试" in str(exc.value)

    @pytest.mark.asyncio
    async def test_malformed_base_url_raises_file_api_error(self, mock_httpx, monkeypatch):
        """测试malformedbase链接抛出文件API错误信息

        Args:
            mock_httpx: 参数值
            monkeypatch: 参数值

        Returns:
            处理结果
        """
        calls = []

        def handler(request):
            """处理器信息"""
            calls.append(str(request.url))
            return httpx.Response(200, json={"id": "file-api-1"})

        mock_httpx(handler)
        # 未闭合的 IPv6 字面量让 httpx 组装请求时抛 InvalidURL，请求不会发出
        monkeypatch.setattr(files_mod, "DEEPSEEK_BASE_URL", "http://[::1")
        with pytest.raises(FileApiError):
            await files_mod.upload_file(b"abc", "a.pdf", "text_recognition")
        assert calls == []

    @pytest.mark.asyncio
    async def test_connect_error_is_readable(self, mock_httpx):
        """连接失败转成可读中文，不把底层异常类型与地址抛给调用方"""

        def handler(request):
            """处理器信息"""
            raise httpx.ConnectError("connection refused", request=request)

        mock_httpx(handler)
        with pytest.raises(FileApiError) as exc:
            await files_mod.upload_file(b"abc", "a.pdf", "text_recognition")
        assert "文件解析暂时不可用" in str(exc.value)
        assert "ConnectError" not in str(exc.value)


class TestDelete:
    @pytest.mark.asyncio
    async def test_delete_returns_true_on_success(self, mock_httpx):
        """测试删除返回真success信息

        Args:
            mock_httpx: 参数值

        Returns:
            处理结果
        """
        seen = {}

        def handler(request):
            """处理器信息"""
            seen["method"] = request.method
            seen["url"] = str(request.url)
            return httpx.Response(200, json={"id": "file-api-1", "deleted": True})

        mock_httpx(handler)
        assert await files_mod.delete_file("file-api-1") is True
        assert seen["method"] == "DELETE"
        assert seen["url"] == "https://api.deepseek.com/files/file-api-1"

    @pytest.mark.asyncio
    async def test_delete_swallows_failure(self, mock_httpx):
        """测试删除swallows失败信息"""
        mock_httpx(lambda request: httpx.Response(500))
        assert await files_mod.delete_file("file-api-1") is False

    @pytest.mark.asyncio
    async def test_delete_swallows_malformed_base_url(self, mock_httpx, monkeypatch):
        """测试删除swallowsmalformedbase链接信息"""
        mock_httpx(lambda request: httpx.Response(200, json={"deleted": True}))
        monkeypatch.setattr(files_mod, "DEEPSEEK_BASE_URL", "http://[::1")
        assert await files_mod.delete_file("file-api-1") is False

    @pytest.mark.asyncio
    async def test_delete_swallows_connect_error(self, mock_httpx):
        """连接失败只返回 False，删除是 best-effort"""

        def handler(request):
            """处理器信息"""
            raise httpx.ConnectError("connection refused", request=request)

        mock_httpx(handler)
        assert await files_mod.delete_file("file-api-1") is False
