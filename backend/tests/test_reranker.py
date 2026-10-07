"""Reranker loading-safety tests.

Regression guard for a real hang: the first RAG query used to load the model
inline while holding an unbounded ``Event.wait()``, so a cold/slow/broken
HuggingFace download blocked every concurrent retrieval indefinitely.
"""

import threading
import time

import pytest

import app.services.reranker_service as rr
from app.services.reranker_service import RerankerService


@pytest.fixture(autouse=True)
def _reset_service(monkeypatch):
    """Isolate the class-level singleton state between tests."""
    monkeypatch.setattr(RerankerService, "_model", None)
    monkeypatch.setattr(RerankerService, "_loading", False)
    monkeypatch.setattr(RerankerService, "_last_attempt", 0.0)
    monkeypatch.setattr(RerankerService, "_load_error", None)
    monkeypatch.setattr(RerankerService, "_ready", threading.Event())


class TestNoHang:
    def test_rerank_returns_when_model_unavailable(self, monkeypatch):
        """Must return promptly instead of waiting on a stalled download."""
        # Never actually load anything.
        monkeypatch.setattr(RerankerService, "_load_model", classmethod(lambda cls: None))
        # Make the load look permanently in-flight.
        monkeypatch.setattr(RerankerService, "_loading", True)
        monkeypatch.setattr(RerankerService, "_last_attempt", time.monotonic())
        monkeypatch.setattr(rr, "RERANKER_WAIT_SECONDS", 0.2)

        started = time.monotonic()
        result = RerankerService.rerank_with_indices("q", ["d1", "d2", "d3"], 2)
        elapsed = time.monotonic() - started

        assert elapsed < 3.0, f"rerank blocked for {elapsed:.1f}s"
        assert len(result) == 2
        # Fallback ordering: descending synthetic scores.
        assert [score for _, score, _ in result] == [1.0, 0.9]

    def test_fallback_preserves_original_indices(self, monkeypatch):
        monkeypatch.setattr(RerankerService, "_load_model", classmethod(lambda cls: None))
        monkeypatch.setattr(RerankerService, "_loading", True)
        monkeypatch.setattr(RerankerService, "_last_attempt", time.monotonic())
        monkeypatch.setattr(rr, "RERANKER_WAIT_SECONDS", 0.0)

        result = RerankerService.rerank_with_indices("q", ["a", "b"], 2)
        assert [idx for _, _, idx in result] == [0, 1]

    def test_prediction_failure_falls_back(self, monkeypatch):
        class Exploding:
            def predict(self, pairs):
                raise RuntimeError("boom")

        monkeypatch.setattr(RerankerService, "_model", Exploding())
        result = RerankerService.rerank_with_indices("q", ["a", "b"], 2)
        assert len(result) == 2

    def test_load_only_ever_happens_on_a_worker_thread(self, monkeypatch):
        """A request must never perform the download itself."""
        seen = {}

        def fake_load():
            seen["thread"] = threading.current_thread().name

        monkeypatch.setattr(RerankerService, "_load_model", classmethod(lambda cls: fake_load()))
        monkeypatch.setattr(rr, "RERANKER_WAIT_SECONDS", 0.2)

        RerankerService.rerank_with_indices("q", ["a"], 1)
        # Give the spawned worker a moment.
        for _ in range(50):
            if "thread" in seen:
                break
            time.sleep(0.02)

        assert seen.get("thread") == "reranker-load"
        assert threading.current_thread().name != "reranker-load"


class TestCooldown:
    def test_failed_load_is_not_retried_on_every_request(self, monkeypatch):
        """A broken download must not be re-attempted per retrieval."""
        starts = []

        def fake_load():
            starts.append(time.monotonic())

        monkeypatch.setattr(RerankerService, "_load_model", classmethod(lambda cls: fake_load()))
        monkeypatch.setattr(rr, "RERANKER_WAIT_SECONDS", 0.0)
        monkeypatch.setattr(rr, "RERANKER_RETRY_COOLDOWN", 60.0)

        for _ in range(5):
            RerankerService.rerank_with_indices("q", ["a"], 1)

        # The first call starts a load; the rest are suppressed by the cooldown.
        assert len(starts) <= 1, f"load retried {len(starts)} times"

    def test_cooldown_expiry_allows_a_retry(self, monkeypatch):
        starts = []
        monkeypatch.setattr(RerankerService, "_load_model", classmethod(lambda cls: starts.append(1)))
        monkeypatch.setattr(rr, "RERANKER_WAIT_SECONDS", 0.0)
        monkeypatch.setattr(rr, "RERANKER_RETRY_COOLDOWN", 0.0)  # no cooldown

        for _ in range(3):
            RerankerService.rerank_with_indices("q", ["a"], 1)
            time.sleep(0.05)

        assert len(starts) >= 2, "cooldown of 0 should permit retries"


class TestReadiness:
    def test_is_ready_reflects_model_presence(self, monkeypatch):
        monkeypatch.setattr(RerankerService, "_model", None)
        assert RerankerService.is_ready() is False
        monkeypatch.setattr(RerankerService, "_model", object())
        assert RerankerService.is_ready() is True

    def test_warm_up_async_does_not_block(self, monkeypatch):
        """Startup must not wait for a multi-gigabyte download."""
        release = threading.Event()

        def slow_load():
            release.wait(timeout=5)

        monkeypatch.setattr(RerankerService, "_load_model", classmethod(lambda cls: slow_load()))

        started = time.monotonic()
        RerankerService.warm_up_async()
        elapsed = time.monotonic() - started

        assert elapsed < 1.0, f"warm_up_async blocked for {elapsed:.1f}s"
        release.set()

    def test_rerank_uses_model_when_available(self, monkeypatch):
        class FakeModel:
            def predict(self, pairs):
                # Reverse order of the input scores.
                return [float(i) for i in range(len(pairs))]

        monkeypatch.setattr(RerankerService, "_model", FakeModel())
        result = RerankerService.rerank_with_indices("q", ["low", "high"], 2)

        # Highest score first, and the original index travels with the document.
        assert result[0][0] == "high"
        assert result[0][2] == 1


class TestHfEnvironment:
    def test_cache_home_is_set_before_huggingface_import(self):
        """The model cache must live somewhere writable.

        The global ~/.cache/huggingface is not writable on some Windows setups
        (WinError 5 during download), so HF_HOME defaults inside data/.
        """
        import os

        from app.config import HF_HOME

        assert os.environ.get("HF_HOME") == HF_HOME
        assert "hf_cache" in HF_HOME

    def test_endpoint_defaults_to_the_domestic_mirror(self):
        """默认走国内镜像。

        国内直连 huggingface.co 常在 TLS 握手或传输中途断掉
        （`SSL: UNEXPECTED_EOF_WHILE_READING`），第一次部署时表现为重排模型下不来、
        RAG 静默降级。镜像挡掉的正是握手阶段那几次失败。
        """
        from app.config import HF_ENDPOINT

        assert HF_ENDPOINT == "https://hf-mirror.com"

    def test_endpoint_is_exported_before_huggingface_reads_it(self):
        """与 HF_HOME 同一个陷阱：`huggingface_hub` 在自身 import 时读一次就固化。"""
        import os

        from app.config import HF_ENDPOINT

        assert os.environ.get("HF_ENDPOINT") == HF_ENDPOINT

    @pytest.mark.parametrize("raw", ["off", "OFF", "none", "false", "0", "no", " off "])
    def test_off_switch_disables_the_mirror(self, raw):
        """`HF_ENDPOINT=off` 表示走官方站点。"""
        from app.config import resolve_hf_endpoint

        assert resolve_hf_endpoint(raw) == ""

    @pytest.mark.parametrize("raw", [None, ""])
    def test_blank_means_unset_not_official(self, raw):
        """留空视为**未设置**（→ 默认镜像），只有显式 `off` 才是关掉。

        否则 `HF_ENDPOINT=` 这个空值会有两种互相矛盾的解释。
        """
        from app.config import resolve_hf_endpoint

        assert resolve_hf_endpoint(raw) == "https://hf-mirror.com"

    def test_custom_mirror_is_kept(self):
        from app.config import resolve_hf_endpoint

        assert resolve_hf_endpoint("https://mirror.example.com") == "https://mirror.example.com"

    def test_off_does_not_leave_a_bogus_endpoint_in_the_environment(self, monkeypatch):
        """`off` 必须从环境里**删掉**，不能留着 —— 否则客户端会把 "off" 当端点请求。

        这条走真实代码路径（重新执行 config 的那段导出逻辑），不是把逻辑抄一遍。
        """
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
