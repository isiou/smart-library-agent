"""公众号导入链路的回归测试"""

# 回归绊线：验证页会以 HTTP 200 返回，没有内容校验时会把验证页正文存成知识条目并报告成功

import httpx
import pytest

from app.services.document_service import DocumentService


# validate_wechat_url —— SSRF 防护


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
        """测试接受publicHTTP链接信息"""
        assert DocumentService.validate_wechat_url(url) == url

    @pytest.mark.parametrize(
        "url",
        [
            "http://127.0.0.1:8000/nope",
            "http://127.0.0.1/admin",
            "http://localhost/secret",
            "http://0.0.0.0:8000/",
            "http://169.254.169.254/latest/meta-data/",  # 云实例元数据
            "http://10.0.0.5/internal",
            "http://192.168.1.1/router",
            "http://172.16.0.1/",
            "http://[::1]/v6-loopback",
            "http://something.local/",
            "http://db.internal/",
        ],
    )
    def test_rejects_internal_and_loopback_targets(self, url):
        """测试拒绝internalloopbacktargets信息"""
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
        """测试拒绝nonHTTPschemes信息"""
        with pytest.raises(ValueError):
            DocumentService.validate_wechat_url(url)

    @pytest.mark.parametrize("url", ["", "   ", "not a url", "https://"])
    def test_rejects_empty_or_hostless(self, url):
        """测试拒绝空值orhostless信息"""
        with pytest.raises(ValueError):
            DocumentService.validate_wechat_url(url)

    def test_strips_surrounding_whitespace(self):
        """粘贴链接时常见的首尾空白不应导致失败"""
        assert (
            DocumentService.validate_wechat_url("  https://mp.weixin.qq.com/s/abc  ")
            == "https://mp.weixin.qq.com/s/abc"
        )


# scrape_wechat_url —— 验证页拦截

# 微信对非浏览器请求返回的验证页（真实抓到的形态：HTTP 200）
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
    """给任何外发的 `httpx.Client` 请求返回一份预先准备好的 HTML 正文"""

    def install(html: str, status: int = 200):
        """install信息

        Args:
            html: 文本结果
            status: 整数结果

        Returns:
            处理结果
        """
        real_client = httpx.Client

        def factory(*args, **kwargs):
            """factory信息"""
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
        """验证页必须被拒绝，旧代码会把验证页正文存成知识条目并报告成功"""
        mock_wechat(_CAPTCHA_WALL)
        with pytest.raises(ValueError, match="不是文章正文"):
            DocumentService.scrape_wechat_url("https://mp.weixin.qq.com/s/whatever")

    def test_wall_error_names_the_marker_and_suggests_a_fallback(self, mock_wechat):
        """测试wall错误namesmarkersuggests兜底信息"""
        mock_wechat(_CAPTCHA_WALL)
        with pytest.raises(ValueError) as exc:
            DocumentService.scrape_wechat_url("https://mp.weixin.qq.com/s/whatever")
        message = str(exc.value)
        assert "环境异常" in message, "错误信息应指出命中的特征"
        assert "手动粘贴正文" in message, "错误信息应给出可执行的替代方案"

    def test_accepts_a_real_article(self, mock_wechat):
        """测试接受real文章信息"""
        mock_wechat(_REAL_ARTICLE)
        text = DocumentService.scrape_wechat_url("https://mp.weixin.qq.com/s/real")
        assert "设计2030年的嘉庚学院图书馆" in text

    def test_upstream_http_error_becomes_value_error(self, mock_wechat):
        """HTTP 失败要变成 ValueError（端点据此返回 400），不能泄漏为 500"""
        mock_wechat("<html></html>", status=404)
        with pytest.raises(ValueError, match="无法访问公众号文章"):
            DocumentService.scrape_wechat_url("https://mp.weixin.qq.com/s/missing")

    def test_rejects_private_dns_answer_before_request(self, monkeypatch):
        """测试拒绝privatednsanswerbefore请求信息"""
        import app.services.document_service as ds

        monkeypatch.setattr(
            ds.socket,
            "getaddrinfo",
            lambda *args, **kwargs: [(None, None, None, None, ("10.0.0.4", 0))],
        )
        with pytest.raises(ValueError, match="不允许访问内网或本机地址"):
            DocumentService.scrape_wechat_url("https://example.com/article")

    def test_redirects_are_not_followed(self, mock_wechat):
        """测试redirects判断followed信息"""
        mock_wechat("", status=302)
        with pytest.raises(ValueError, match="不允许重定向"):
            DocumentService.scrape_wechat_url("https://mp.weixin.qq.com/s/redirect")

    def test_redirect_with_a_target_is_not_followed(self, monkeypatch):
        """带 `Location` 的重定向才是真正危险的那种"""
        # 回归绊线：没有 `Location` 的 302 无论 `follow_redirects` 设成什么都不影响结果，那个用例永远通过，这道防线实际没有覆盖
        import httpx

        seen: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            """处理器信息"""
            seen.append(str(request.url))
            if str(request.url) == "https://mp.weixin.qq.com/s/redirect":
                return httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/"})
            return httpx.Response(
                200,
                text="<html><body><div id='js_content'>内网内容</div></body></html>",
            )

        real_client = httpx.Client

        def factory(*args, **kwargs):
            """factory信息"""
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

        # 最有力的断言：内网地址一次都没有被请求过，只看是否抛异常会漏掉先跟随、再因为别的原因报错这种情形
        assert not any("169.254.169.254" in url for url in seen), f"重定向目标被真实请求了：{seen}"

    def test_validation_runs_before_any_request(self, mock_wechat):
        """SSRF 目标必须在发起请求之前就被拒绝"""
        called = {"n": 0}

        def factory(*args, **kwargs):
            """factory信息"""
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


# HTTP 端点 —— 鉴权与错误码


class _FakeAdmin:
    id = 1
    username = "test-admin"
    role = "admin"


@pytest.fixture
def admin_client(client):
    """在 `client` 上把 `require_admin` 满足掉，端点逻辑本身因此可测"""
    from app.main import app
    from app.utils.auth import require_admin

    app.dependency_overrides[require_admin] = lambda: _FakeAdmin()
    yield client
    app.dependency_overrides.pop(require_admin, None)


class TestImportWechatEndpoint:
    def test_requires_admin(self, client):
        """游客必须被挡在门外（未认证 401）"""
        response = client.post(
            "/api/v1/knowledge/import-wechat",
            json={"url": "https://mp.weixin.qq.com/s/x"},
        )
        assert response.status_code == 401

    def test_rejects_ssrf_target_with_400(self, admin_client):
        """测试拒绝ssrf目标400信息"""
        response = admin_client.post(
            "/api/v1/knowledge/import-wechat",
            json={"url": "http://127.0.0.1:8000/nope"},
        )
        assert response.status_code == 400
        assert "内网" in response.json()["detail"]

    def test_rejects_captcha_wall_with_400(self, admin_client, mock_wechat):
        """端到端：验证页走到 HTTP 层必须是 400，而不是 200 + 垃圾条目"""
        mock_wechat(_CAPTCHA_WALL)
        response = admin_client.post(
            "/api/v1/knowledge/import-wechat",
            json={"url": "https://mp.weixin.qq.com/s/walled"},
        )
        assert response.status_code == 400
        assert "不是文章正文" in response.json()["detail"]

    def test_requires_url_or_content(self, admin_client):
        """测试requires链接or内容"""
        response = admin_client.post("/api/v1/knowledge/import-wechat", json={})
        assert response.status_code == 400
        assert "请提供链接或正文" in response.json()["detail"]


class TestSpecialCollectionImportEndpoint:
    """特藏导入复用同一条抓取链路，因此同样需要防护"""

    def test_requires_admin(self, client):
        """测试requires管理员信息"""
        response = client.post(
            "/api/v1/special-collections/import",
            json={"url": "https://mp.weixin.qq.com/s/x"},
        )
        assert response.status_code == 401

    def test_rejects_ssrf_target(self, admin_client):
        """测试拒绝ssrf目标信息"""
        response = admin_client.post(
            "/api/v1/special-collections/import",
            json={"url": "http://169.254.169.254/latest/meta-data/"},
        )
        assert response.status_code == 400

    def test_rejects_unknown_collection_type(self, admin_client):
        """测试拒绝未知馆藏type信息"""
        response = admin_client.post(
            "/api/v1/special-collections/import",
            json={"content": "正文", "collection_type": "not-a-type"},
        )
        assert response.status_code == 422
