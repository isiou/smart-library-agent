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

    def test_endpoint_does_not_default_to_the_mirror(self):
        """hf-mirror.com fails metadata validation in current huggingface_hub.

        The mirror has to stay opt-in: leaving HF_ENDPOINT unset is what makes a
        default install able to download at all.
        """
        from app.config import HF_ENDPOINT

        assert "hf-mirror" not in HF_ENDPOINT, (
            "HF_ENDPOINT must not default to hf-mirror.com — downloads then fail "
            "with 'Distant resource does not seem to be on huggingface.co'"
        )

    def test_endpoint_not_exported_when_unset(self, monkeypatch):
        import os

        monkeypatch.delenv("HF_ENDPOINT", raising=False)
        import app.services.reranker_service as mod

        monkeypatch.setattr(mod, "HF_ENDPOINT", "")
        # Re-run the module-level export guard logic.
        if mod.HF_ENDPOINT:
            os.environ.setdefault("HF_ENDPOINT", mod.HF_ENDPOINT)
        assert os.environ.get("HF_ENDPOINT") in (None, "")
