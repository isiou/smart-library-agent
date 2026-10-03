"""Local CrossEncoder reranker for RAG results.

Loading is deliberately **background-only**. The model is a multi-gigabyte
HuggingFace download, and an earlier revision loaded it inline inside the first
retrieval that needed it while holding an unbounded ``Event.wait()``. That meant a
cold, slow or broken download hung every concurrent RAG request indefinitely.
Now:

* a load always runs on a worker thread, so a request never performs the download;
* a request waits at most ``RERANKER_WAIT_SECONDS`` for an in-flight load;
* repeated failures are rate-limited by ``RERANKER_RETRY_COOLDOWN``;
* until the model is ready, reranking degrades to simple ordering.
"""

from __future__ import annotations

import logging
import threading
import time

from app.config import (
    HF_ENDPOINT,
    RAG_RERANK_TOP_K,
    RERANKER_MODEL,
    RERANKER_RETRY_COOLDOWN,
    RERANKER_WAIT_SECONDS,
)


logger = logging.getLogger(__name__)

# NOTE: HF_HOME / HF_ENDPOINT are published to the environment by
# `app/config.py`, not here.
#
# They must be set before `huggingface_hub` is imported, because it reads them once
# at import time and freezes the result into `constants.HF_HUB_CACHE`. Setting them
# in *this* module was too late: `import app.main` pulls `huggingface_hub` in during
# its own module-level imports, which run before the lifespan imports this module.
# The cache had therefore already frozen to the unwritable ~/.cache/huggingface, so
# the reranker failed with WinError 5 and RAG silently degraded to score ordering.
# config.py is the first module anything imports, so it is the only safe place.
# See app/config.py for the full explanation.


class RerankerService:
    _model = None
    _loading = False
    _ready = threading.Event()  # set whenever a load attempt finishes (ok or not)
    _lock = threading.Lock()
    _last_attempt = 0.0
    _load_error: str | None = None

    # ---- loading ----

    @classmethod
    def _load_model(cls) -> None:
        """Load the model. Sets ``cls._model`` or raises.

        Pure loader: lifecycle flags are handled by :meth:`_load_worker`, so this
        can be substituted in tests without breaking the service state machine.
        """
        from sentence_transformers import CrossEncoder

        cls._model = CrossEncoder(RERANKER_MODEL)

    @classmethod
    def _load_worker(cls) -> None:
        """Thread body. Always clears ``_loading`` and signals ``_ready``."""
        try:
            cls._load_model()
        except Exception as e:
            cls._load_error = str(e)
            cls._model = None
            logger.warning(
                "Failed to load reranker model %s (%s). RAG will use simple score "
                "ordering until it loads; verify access to %s or run pull_models.py.",
                RERANKER_MODEL,
                e,
                HF_ENDPOINT or "the HuggingFace endpoint",
            )
        else:
            cls._load_error = None
            logger.info("Reranker model loaded: %s", RERANKER_MODEL)
        finally:
            with cls._lock:
                cls._loading = False
            cls._ready.set()

    @classmethod
    def _start_load(cls, wait_seconds: float = 0.0) -> bool:
        """Ensure a load is under way, wait briefly, and report readiness.

        Returns True only if the model is actually usable.
        """
        if cls._model is not None:
            return True

        event = cls._ready
        with cls._lock:
            if cls._model is not None:
                return True
            due = time.monotonic() - cls._last_attempt >= RERANKER_RETRY_COOLDOWN
            if not cls._loading and due:
                cls._loading = True
                cls._last_attempt = time.monotonic()
                cls._ready.clear()
                event = cls._ready
                threading.Thread(target=cls._load_worker, name="reranker-load", daemon=True).start()

        if wait_seconds > 0 and not event.is_set():
            # Bounded: a stuck download must not pin the request.
            event.wait(timeout=wait_seconds)

        return cls._model is not None

    @classmethod
    def warm_up_async(cls) -> None:
        """Kick off a background load without blocking (called from app startup)."""
        cls._start_load(wait_seconds=0.0)

    @classmethod
    def load_blocking(cls, timeout: float | None = None) -> bool:
        """Load and wait for completion — for setup scripts, never request paths.

        A cold download is multi-gigabyte, so by default this waits as long as it
        takes (the HuggingFace client prints its own progress).
        """
        if cls._start_load(wait_seconds=0.0):
            return True
        cls._ready.wait(timeout=timeout)
        return cls._model is not None

    @classmethod
    def is_ready(cls) -> bool:
        return cls._model is not None

    # ---- inference ----

    @classmethod
    def rerank(
        cls, query: str, documents: list[str], top_k: int = RAG_RERANK_TOP_K
    ) -> list[tuple[str, float]]:
        return [(doc, score) for doc, score, _ in cls.rerank_with_indices(query, documents, top_k)]

    @classmethod
    def rerank_with_indices(
        cls, query: str, documents: list[str], top_k: int = RAG_RERANK_TOP_K
    ) -> list[tuple[str, float, int]]:
        """Rerank documents, returning ``(doc, score, original_index)`` tuples.

        ``original_index`` lets callers map a reranked document back to its
        metadata. Falls back to descending synthetic scores while the model is
        unavailable, so retrieval always returns something.
        """
        cls._start_load(wait_seconds=RERANKER_WAIT_SECONDS)

        if cls._model is None:
            return [(doc, 1.0 - i * 0.1, i) for i, doc in enumerate(documents[:top_k])]

        try:
            scores = cls._model.predict([[query, doc] for doc in documents])
        except Exception:
            logger.exception("Reranker prediction failed; falling back to score ordering")
            return [(doc, 1.0 - i * 0.1, i) for i, doc in enumerate(documents[:top_k])]

        values = scores.tolist() if hasattr(scores, "tolist") else list(scores)
        scored = list(zip(documents, values, range(len(documents)), strict=True))
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:top_k]
