"""重排模型加载安全性的测试"""

# 回归绊线：第一次 RAG 查询曾在主线程里就地加载模型并持有无上限的 `Event.wait()`，一次坏掉的 HuggingFace 下载会把所有并发检索无限期堵死

import sys
import threading
import time
import types

import pytest

import app.services.reranker_service as rr
from app.services.reranker_service import RerankerService


@pytest.fixture(autouse=True)
def _reset_service(monkeypatch):
    """复位类级单例状态，避免用例之间互相串"""
    monkeypatch.setattr(RerankerService, "_model", None)
    monkeypatch.setattr(RerankerService, "_loading", False)
    monkeypatch.setattr(RerankerService, "_last_attempt", 0.0)
    monkeypatch.setattr(RerankerService, "_load_error", None)
    monkeypatch.setattr(RerankerService, "_ready", threading.Event())


class TestDeviceSelection:
    @pytest.mark.parametrize(
        ("configured", "cuda_available", "expected"),
        [
            ("auto", True, "cuda"),
            ("auto", False, "cpu"),
            ("cuda", True, "cuda"),
            ("cuda", False, "cpu"),
            ("cpu", True, "cpu"),
            ("cpu", False, "cpu"),
        ],
    )
    def test_resolve_reranker_device(self, configured, cuda_available, expected):
        """测试解析rerankerdevice信息"""
        assert rr.resolve_reranker_device(configured, cuda_available) == expected

    @pytest.mark.parametrize(
        ("configured", "cuda_available", "expected"),
        [("auto", True, "cuda"), ("cuda", False, "cpu")],
    )
    def test_load_model_passes_resolved_device(self, monkeypatch, configured, cuda_available, expected):
        """测试加载模型passesresolveddevice信息

        Args:
            monkeypatch: 参数值
            configured: 参数值
            cuda_available: 参数值
            expected: 参数值
        """
        seen = []

        class FakeCrossEncoder:
            def __init__(self, model_name, device=None):
                """初始化信息"""
                seen.append(device)

        monkeypatch.setitem(
            sys.modules,
            "sentence_transformers",
            types.SimpleNamespace(CrossEncoder=FakeCrossEncoder),
        )
        monkeypatch.setattr(rr, "RERANKER_DEVICE", configured)
        monkeypatch.setattr(rr, "_cuda_available", lambda: cuda_available)

        RerankerService._load_model()

        assert seen == [expected]
        assert isinstance(RerankerService._model, FakeCrossEncoder)

    def test_cuda_load_failure_retries_on_cpu(self, monkeypatch):
        """测试cuda加载失败retriescpu信息

        Args:
            monkeypatch: 参数值

        Raises:
            RuntimeError: 异常情形
        """
        seen = []

        class FakeCrossEncoder:
            def __init__(self, model_name, device=None):
                """初始化信息"""
                seen.append(device)
                if device == "cuda":
                    raise RuntimeError("CUDA out of memory")

        monkeypatch.setitem(
            sys.modules,
            "sentence_transformers",
            types.SimpleNamespace(CrossEncoder=FakeCrossEncoder),
        )
        monkeypatch.setattr(rr, "RERANKER_DEVICE", "auto")
        monkeypatch.setattr(rr, "_cuda_available", lambda: True)

        RerankerService._load_model()

        assert seen == ["cuda", "cpu"]
        assert isinstance(RerankerService._model, FakeCrossEncoder)


class TestNoHang:
    def test_rerank_returns_when_model_unavailable(self, monkeypatch):
        """模型不可用时必须立刻返回，而不是等一个卡住的下载"""
        # 真的加载一律不发生
        monkeypatch.setattr(RerankerService, "_load_model", classmethod(lambda cls: None))
        # 让加载看起来永远在进行中
        monkeypatch.setattr(RerankerService, "_loading", True)
        monkeypatch.setattr(RerankerService, "_last_attempt", time.monotonic())
        monkeypatch.setattr(rr, "RERANKER_WAIT_SECONDS", 0.2)

        started = time.monotonic()
        result = RerankerService.rerank_with_indices("q", ["d1", "d2", "d3"], 2)
        elapsed = time.monotonic() - started

        assert elapsed < 3.0, f"rerank blocked for {elapsed:.1f}s"
        assert len(result) == 2
        # 兜底排序：按合成的递减分数
        assert [score for _, score, _ in result] == [1.0, 0.9]

    def test_fallback_preserves_original_indices(self, monkeypatch):
        """测试兜底preservesoriginalindices信息"""
        monkeypatch.setattr(RerankerService, "_load_model", classmethod(lambda cls: None))
        monkeypatch.setattr(RerankerService, "_loading", True)
        monkeypatch.setattr(RerankerService, "_last_attempt", time.monotonic())
        monkeypatch.setattr(rr, "RERANKER_WAIT_SECONDS", 0.0)

        result = RerankerService.rerank_with_indices("q", ["a", "b"], 2)
        assert [idx for _, _, idx in result] == [0, 1]

    def test_prediction_failure_falls_back(self, monkeypatch):
        """测试prediction失败falls信息"""

        class Exploding:
            def predict(self, pairs):
                """predict信息"""
                raise RuntimeError("boom")

        monkeypatch.setattr(RerankerService, "_model", Exploding())
        result = RerankerService.rerank_with_indices("q", ["a", "b"], 2)
        assert len(result) == 2

    def test_load_only_ever_happens_on_a_worker_thread(self, monkeypatch):
        """请求路径自己绝不能去下载模型"""
        seen = {}

        def fake_load():
            """fake加载信息"""
            seen["thread"] = threading.current_thread().name

        monkeypatch.setattr(RerankerService, "_load_model", classmethod(lambda cls: fake_load()))
        monkeypatch.setattr(rr, "RERANKER_WAIT_SECONDS", 0.2)

        RerankerService.rerank_with_indices("q", ["a"], 1)
        # 给刚起的工作线程一点时间
        for _ in range(50):
            if "thread" in seen:
                break
            time.sleep(0.02)

        assert seen.get("thread") == "reranker-load"
        assert threading.current_thread().name != "reranker-load"


class TestCooldown:
    def test_failed_load_is_not_retried_on_every_request(self, monkeypatch):
        """坏掉的下载不能每次检索都重试一遍"""
        starts = []

        def fake_load():
            """fake加载信息"""
            starts.append(time.monotonic())

        monkeypatch.setattr(RerankerService, "_load_model", classmethod(lambda cls: fake_load()))
        monkeypatch.setattr(rr, "RERANKER_WAIT_SECONDS", 0.0)
        monkeypatch.setattr(rr, "RERANKER_RETRY_COOLDOWN_SECONDS", 60.0)

        for _ in range(5):
            RerankerService.rerank_with_indices("q", ["a"], 1)

        # 第一次调用发起加载，其余被冷却期挡住
        assert len(starts) <= 1, f"load retried {len(starts)} times"

    def test_cooldown_expiry_allows_a_retry(self, monkeypatch):
        """测试cooldownexpiryallowsretry信息"""
        starts = []
        monkeypatch.setattr(RerankerService, "_load_model", classmethod(lambda cls: starts.append(1)))
        monkeypatch.setattr(rr, "RERANKER_WAIT_SECONDS", 0.0)
        monkeypatch.setattr(rr, "RERANKER_RETRY_COOLDOWN_SECONDS", 0.0)  # 不设冷却期

        for _ in range(3):
            RerankerService.rerank_with_indices("q", ["a"], 1)
            time.sleep(0.05)

        assert len(starts) >= 2, "cooldown of 0 should permit retries"


class TestReadiness:
    def test_is_ready_reflects_model_presence(self, monkeypatch):
        """测试判断readyreflects模型presence信息"""
        monkeypatch.setattr(RerankerService, "_model", None)
        assert RerankerService.is_ready() is False
        monkeypatch.setattr(RerankerService, "_model", object())
        assert RerankerService.is_ready() is True

    def test_warm_up_async_does_not_block(self, monkeypatch):
        """启动不能等一个几 GB 的下载"""
        release = threading.Event()

        def slow_load():
            """slow加载信息"""
            release.wait(timeout=5)

        monkeypatch.setattr(RerankerService, "_load_model", classmethod(lambda cls: slow_load()))

        started = time.monotonic()
        RerankerService.warm_up_async()
        elapsed = time.monotonic() - started

        assert elapsed < 1.0, f"warm_up_async blocked for {elapsed:.1f}s"
        release.set()

    def test_rerank_uses_model_when_available(self, monkeypatch):
        """测试rerank使用模型available信息

        Args:
            monkeypatch: 参数值

        Returns:
            处理结果
        """

        class FakeModel:
            def predict(self, pairs):
                # 分数相对输入顺序取反，用来确认结果真的被重排过
                """predict信息"""
                return [float(i) for i in range(len(pairs))]

        monkeypatch.setattr(RerankerService, "_model", FakeModel())
        result = RerankerService.rerank_with_indices("q", ["low", "high"], 2)

        # 高分在前，且原始下标跟着文档一起走
        assert result[0][0] == "high"
        assert result[0][2] == 1


class TestHfEnvironment:
    def test_cache_home_is_set_before_huggingface_import(self):
        """模型缓存必须落在一个可写目录里"""
        # 回归绊线：全局 `~/.cache/huggingface` 在某些 Windows 环境不可写（`WinError 5: Access is denied`），重排因此静默降级为按向量分数排序
        import os

        from app.config import HF_HOME

        assert os.environ.get("HF_HOME") == HF_HOME
        assert "hf_cache" in HF_HOME

    def test_endpoint_defaults_to_the_domestic_mirror(self):
        """默认走国内镜像，因为直连 huggingface.co 常在握手或传输中途断开"""
        from app.config import HF_ENDPOINT

        assert HF_ENDPOINT == "https://hf-mirror.com"

    def test_endpoint_is_exported_before_huggingface_reads_it(self):
        """与 HF_HOME 同一个陷阱：`huggingface_hub` 在自身 import 时读一次就固化"""
        import os

        from app.config import HF_ENDPOINT

        assert os.environ.get("HF_ENDPOINT") == HF_ENDPOINT

    @pytest.mark.parametrize("raw", ["off", "OFF", "none", "false", "0", "no", " off "])
    def test_off_switch_disables_the_mirror(self, raw):
        """`HF_ENDPOINT=off` 表示走官方站点"""
        from app.config import resolve_hf_endpoint

        assert resolve_hf_endpoint(raw) == ""

    @pytest.mark.parametrize("raw", [None, ""])
    def test_blank_means_unset_not_official(self, raw):
        """留空视为未设置（走默认镜像），只有显式 `off` 才是关掉"""
        from app.config import resolve_hf_endpoint

        assert resolve_hf_endpoint(raw) == "https://hf-mirror.com"

    def test_custom_mirror_is_kept(self):
        """测试custommirror判断kept信息"""
        from app.config import resolve_hf_endpoint

        assert resolve_hf_endpoint("https://mirror.example.com") == "https://mirror.example.com"

    def test_off_does_not_leave_a_bogus_endpoint_in_the_environment(self, monkeypatch):
        """`off` 必须从环境里删掉，否则客户端会把 off 当端点请求"""
        import os

        from app.config import resolve_hf_endpoint

        for raw in ("off", "https://mirror.example.com"):
            monkeypatch.setenv("HF_ENDPOINT", raw)
            resolved = resolve_hf_endpoint(os.environ.get("HF_ENDPOINT"))
            if resolved:
                os.environ["HF_ENDPOINT"] = resolved
            else:
                os.environ.pop("HF_ENDPOINT", None)
            assert os.environ.get("HF_ENDPOINT") in (None, resolved)
            assert os.environ.get("HF_ENDPOINT") != "off"
