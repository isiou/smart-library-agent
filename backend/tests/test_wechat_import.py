"""公众号导入链路的回归测试。

这个能力的价值已被验证：外部的 `web_fetch` 抓同一篇公众号文章时被微信的
「环境异常」验证页挡住（HTTP 200，内容是验证页），而 `scrape_wechat_url` 能正常
取到 4,103 字正文。因此这条链路必须被测试护住，否则后续重构可能悄悄把它弄坏。

测试全部离线：拒绝路径在任何网络请求和数据库写入**之前**就返回，因此不依赖
网络、不依赖 Ollama，也不写库。正向路径（真实抓取 + 向量化）不适合放进离线测试套件。
"""

import httpx
import pytest

from app.services.document_service import DocumentService


# ============================================================
# validate_wechat_url —— SSRF 防护
# ============================================================


class TestValidateWechatUrl:
    @pytest.mark.parametrize(
        "url",
        [
            "https://mp.weixin.qq.com/s/UbjJORDvgoERuoHTN9MhmA",
            "http://mp.weixin.qq.com/s/abc123",
            "https://example.com/article",
            "https://mp.weixin.qq.com/s/x?from=timeline&isappinstalled=0",
        ],
    )
    def test_accepts_public_http_urls(self, url):
        assert DocumentService.validate_wechat_url(url) == url

    @pytest.mark.parametrize(
        "url",
        [
            "http://127.0.0.1:8000/nope",
            "http://127.0.0.1/admin",
            "http://localhost/secret",
            "http://0.0.0.0:8000/",
            "http://169.254.169.254/latest/meta-data/",  # cloud metadata
            "http://10.0.0.5/internal",
            "http://192.168.1.1/router",
            "http://172.16.0.1/",
            "http://[::1]/v6-loopback",
            "http://something.local/",
            "http://db.internal/",
        ],
    )
    def test_rejects_internal_and_loopback_targets(self, url):
        with pytest.raises(ValueError, match="不允许访问内网或本机地址"):
            DocumentService.validate_wechat_url(url)

    @pytest.mark.parametrize(
        "url",
        [
            "file:///etc/passwd",
            "ftp://example.com/x",
            "gopher://example.com/",
            "javascript:alert(1)",
            "data:text/html,<script>alert(1)</script>",
        ],
    )
    def test_rejects_non_http_schemes(self, url):
        with pytest.raises(ValueError):
            DocumentService.validate_wechat_url(url)

    @pytest.mark.parametrize("url", ["", "   ", "not a url", "https://"])
    def test_rejects_empty_or_hostless(self, url):
        with pytest.raises(ValueError):
            DocumentService.validate_wechat_url(url)

    def test_strips_surrounding_whitespace(self):
        """粘贴链接时常见的首尾空白不应导致失败。"""
        assert (
            DocumentService.validate_wechat_url("  https://mp.weixin.qq.com/s/abc  ")
            == "https://mp.weixin.qq.com/s/abc"
        )


# ============================================================
# scrape_wechat_url —— 验证页拦截
# ============================================================

# 微信对非浏览器请求返回的验证页（真实抓到的形态：HTTP 200）。
_CAPTCHA_WALL = (
    "<html><body><div id='js_content'>环境异常\n"
    "当前环境异常，完成验证后即可继续访问。\n"
    "<a href='/mp/wappoc_appmsgcaptcha?poc_token=ABC'>去验证</a>"
    "</div></body></html>"
)

_REAL_ARTICLE = (
    "<html><body><div id='js_content'>第二届 AI 应用创新大赛\n"
    "主题：设计2030年的嘉庚学院图书馆\n"
    "当下人工智能飞速发展，深刻变革知识服务模式与学术研究业态。"
    "面向2030发展愿景，高校图书馆已然突破传统藏书借阅职能，"
    "逐步转型为融合知识服务、学术交流、文化传承、技术创新于一体的"
    "智慧复合型文化空间。</div></body></html>"
)


@pytest.fixture
def mock_wechat(monkeypatch):
    """Serve a canned HTML body for any outbound ``httpx.Client`` request."""

    def install(html: str, status: int = 200):
        real_client = httpx.Client

        def factory(*args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(lambda request: httpx.Response(status, text=html))
            return real_client(*args, **kwargs)

        monkeypatch.setattr(httpx, "Client", factory)
        import app.services.document_service as ds

        monkeypatch.setattr(
            ds.socket,
            "getaddrinfo",
            lambda *args, **kwargs: [(None, None, None, None, ("93.184.216.34", 0))],
        )

    return install


class TestScrapeWechatUrl:
    def test_rejects_captcha_wall_instead_of_storing_it(self, mock_wechat):
        """回归核心：验证页必须被拒绝，而不是当作正文入库。

        旧代码没有内容校验，会把验证页正文存成知识条目并报告成功 ——
        条目看起来导入成功，实际是垃圾。
        """
        mock_wechat(_CAPTCHA_WALL)
        with pytest.raises(ValueError, match="不是文章正文"):
            DocumentService.scrape_wechat_url("https://mp.weixin.qq.com/s/whatever")

    def test_wall_error_names_the_marker_and_suggests_a_fallback(self, mock_wechat):
        mock_wechat(_CAPTCHA_WALL)
        with pytest.raises(ValueError) as exc:
            DocumentService.scrape_wechat_url("https://mp.weixin.qq.com/s/whatever")
        message = str(exc.value)
        assert "环境异常" in message, "错误信息应指出命中的特征"
        assert "手动粘贴正文" in message, "错误信息应给出可执行的替代方案"

    def test_accepts_a_real_article(self, mock_wechat):
        mock_wechat(_REAL_ARTICLE)
        text = DocumentService.scrape_wechat_url("https://mp.weixin.qq.com/s/real")
        assert "设计2030年的嘉庚学院图书馆" in text

    def test_upstream_http_error_becomes_value_error(self, mock_wechat):
        """HTTP 失败要变成 ValueError（端点据此返回 400），不能泄漏为 500。"""
        mock_wechat("<html></html>", status=404)
        with pytest.raises(ValueError, match="无法访问公众号文章"):
            DocumentService.scrape_wechat_url("https://mp.weixin.qq.com/s/missing")

    def test_rejects_private_dns_answer_before_request(self, monkeypatch):
        import app.services.document_service as ds

        monkeypatch.setattr(
            ds.socket,
            "getaddrinfo",
            lambda *args, **kwargs: [(None, None, None, None, ("10.0.0.4", 0))],
        )
        with pytest.raises(ValueError, match="不允许访问内网或本机地址"):
            DocumentService.scrape_wechat_url("https://example.com/article")

    def test_redirects_are_not_followed(self, mock_wechat):
        mock_wechat("", status=302)
        with pytest.raises(ValueError, match="不允许重定向"):
            DocumentService.scrape_wechat_url("https://mp.weixin.qq.com/s/redirect")

    def test_redirect_with_a_target_is_not_followed(self, monkeypatch):
        """**带 Location 的重定向**才是真正危险的那种，必须单独覆盖。

        上面那个用例返回的是**没有 Location 的 302** —— httpx 无法跟随一个没有目标的
        重定向，所以 `follow_redirects` 设成 True 或 False 结果都一样，
        真正拦住它的是后面的状态码判断。

        后果是：那个用例**无论 `follow_redirects=False` 在不在都会通过**，
        于是这道防线实际上没有测试覆盖。把设置改成 `True` 后，
        `http://169.254.169.254/`（云元数据）这类目标会被真实请求到，而测试抓不到。
        变异测试发现过这一点。

        这里用带 Location 的 302，确保「不跟随重定向」这一行为本身被守住。
        """
        import httpx

        seen: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(str(request.url))
            if str(request.url) == "https://mp.weixin.qq.com/s/redirect":
                return httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/"})
            return httpx.Response(200, text="<html><body><div id='js_content'>内网内容</div></body></html>")

        real_client = httpx.Client

        def factory(*args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            return real_client(*args, **kwargs)

        monkeypatch.setattr(httpx, "Client", factory)
        import app.services.document_service as ds

        monkeypatch.setattr(
            ds.socket,
            "getaddrinfo",
            lambda *args, **kwargs: [(None, None, None, None, ("93.184.216.34", 0))],
        )

        with pytest.raises(ValueError, match="不允许重定向"):
            DocumentService.scrape_wechat_url("https://mp.weixin.qq.com/s/redirect")

        # 最有力的断言：内网地址**一次都没有被请求过**。
        # 只看是否抛异常会漏掉「先跟随、再因为别的原因报错」这种情形。
        assert not any("169.254.169.254" in url for url in seen), f"重定向目标被真实请求了：{seen}"

    def test_validation_runs_before_any_request(self, mock_wechat):
        """SSRF 目标必须在发起请求之前就被拒绝。"""
        called = {"n": 0}

        def factory(*args, **kwargs):
            called["n"] += 1
            raise AssertionError("internal address must not be fetched")

        import app.services.document_service as ds

        original = ds.httpx.Client
        ds.httpx.Client = factory
        try:
            with pytest.raises(ValueError, match="不允许访问内网或本机地址"):
                DocumentService.scrape_wechat_url("http://169.254.169.254/latest/meta-data/")
        finally:
            ds.httpx.Client = original
        assert called["n"] == 0, "对 SSRF 目标不应发起任何请求"


# ============================================================
# HTTP 端点 —— 鉴权与错误码
# ============================================================


class _FakeAdmin:
    id = 1
    username = "test-admin"
    role = "admin"


@pytest.fixture
def admin_client(client):
    """``client`` with ``require_admin`` satisfied, so endpoint logic can be tested.

    No seeded credentials are needed, and the override is always removed so it
    cannot leak into other tests.
    """
    from app.main import app
    from app.utils.auth import require_admin

    app.dependency_overrides[require_admin] = lambda: _FakeAdmin()
    yield client
    app.dependency_overrides.pop(require_admin, None)


class TestImportWechatEndpoint:
    def test_requires_admin(self, client):
        """游客必须被挡在门外（未认证 401）。"""
        response = client.post(
            "/api/v1/knowledge/import-wechat",
            json={"url": "https://mp.weixin.qq.com/s/x"},
        )
        assert response.status_code == 401

    def test_rejects_ssrf_target_with_400(self, admin_client):
        response = admin_client.post(
            "/api/v1/knowledge/import-wechat",
            json={"url": "http://127.0.0.1:8000/nope"},
        )
        assert response.status_code == 400
        assert "内网" in response.json()["detail"]

    def test_rejects_captcha_wall_with_400(self, admin_client, mock_wechat):
        """端到端：验证页走到 HTTP 层必须是 400，而不是 200 + 垃圾条目。"""
        mock_wechat(_CAPTCHA_WALL)
        response = admin_client.post(
            "/api/v1/knowledge/import-wechat",
            json={"url": "https://mp.weixin.qq.com/s/walled"},
        )
        assert response.status_code == 400
        assert "不是文章正文" in response.json()["detail"]

    def test_requires_url_or_content(self, admin_client):
        response = admin_client.post("/api/v1/knowledge/import-wechat", json={})
        assert response.status_code == 400
        assert "url or content" in response.json()["detail"]


class TestSpecialCollectionImportEndpoint:
    """特藏导入复用同一条抓取链路，因此同样需要防护。"""

    def test_requires_admin(self, client):
        response = client.post(
            "/api/v1/special-collections/import",
            json={"url": "https://mp.weixin.qq.com/s/x"},
        )
        assert response.status_code == 401

    def test_rejects_ssrf_target(self, admin_client):
        response = admin_client.post(
            "/api/v1/special-collections/import",
            json={"url": "http://169.254.169.254/latest/meta-data/"},
        )
        assert response.status_code == 400

    def test_rejects_unknown_collection_type(self, admin_client):
        response = admin_client.post(
            "/api/v1/special-collections/import",
            json={"content": "正文", "collection_type": "not-a-type"},
        )
        assert response.status_code == 422
