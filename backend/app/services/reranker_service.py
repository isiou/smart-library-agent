import logging
import threading

from app.config import RAG_RERANK_TOP_K, RERANKER_MODEL

logger = logging.getLogger(__name__)


class RerankerService:
    _model = None
    _loading = False
    _lock = threading.Lock()
    _ready = threading.Event()

    @classmethod
    def _ensure_model(cls):
        if cls._model is not None:
            return

        am_loader = False

        with cls._lock:
            if cls._model is not None:
                return
            if not cls._loading:
                cls._loading = True
                cls._ready.clear()
                am_loader = True

        if not am_loader:
            while cls._model is None and cls._loading:
                cls._ready.wait()
            return

        try:
            from sentence_transformers import CrossEncoder

            cls._model = CrossEncoder(RERANKER_MODEL)
            logger.info("Reranker model loaded: %s", RERANKER_MODEL)
        except Exception as e:
            logger.warning("Failed to load reranker model: %s", e)
            cls._model = None
        finally:
            cls._loading = False
            cls._ready.set()

    @classmethod
    def rerank(
        cls, query: str, documents: list[str], top_k: int = RAG_RERANK_TOP_K
    ) -> list[tuple[str, float]]:
        scored = cls.rerank_with_indices(query, documents, top_k)
        return [(doc, score) for doc, score, _ in scored]

    @classmethod
    def rerank_with_indices(
        cls, query: str, documents: list[str], top_k: int = RAG_RERANK_TOP_K
    ) -> list[tuple[str, float, int]]:
        """Rerank documents, returning (doc, score, original_index) tuples.

        The original_index allows correct metadata lookup after reranking.
        """
        cls._ensure_model()
        if cls._model is None:
            return [(doc, 1.0 - i * 0.1, i) for i, doc in enumerate(documents[:top_k])]
        pairs = [[query, doc] for doc in documents]
        scores = cls._model.predict(pairs)
        scored = list(
            zip(
                documents,
                scores.tolist() if hasattr(scores, "tolist") else scores,
                range(len(documents)),
                strict=True,
            )
        )
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_k]
