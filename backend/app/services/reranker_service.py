import logging
import threading

from app.config import RERANKER_MODEL

logger = logging.getLogger(__name__)


class RerankerService:
    _model = None
    _loading = False
    _lock = threading.Lock()

    @classmethod
    def _ensure_model(cls):
        if cls._model is not None:
            return
        with cls._lock:
            if cls._model is not None:
                return
            if cls._loading:
                return
            cls._loading = True
        try:
            from sentence_transformers import CrossEncoder

            cls._model = CrossEncoder(RERANKER_MODEL)
            logger.info("Reranker model loaded: %s", RERANKER_MODEL)
        except Exception as e:
            logger.warning("Failed to load reranker model: %s", e)
            cls._model = None
        finally:
            cls._loading = False

    @classmethod
    def rerank(cls, query: str, documents: list[str], top_k: int = 3) -> list[tuple[str, float]]:
        cls._ensure_model()
        if cls._model is None:
            # Fallback: return in original order with descending dummy scores
            return [(doc, 1.0 - i * 0.1) for i, doc in enumerate(documents[:top_k])]
        pairs = [[query, doc] for doc in documents]
        scores = cls._model.predict(pairs)
        scored = list(zip(documents, scores.tolist() if hasattr(scores, "tolist") else scores, strict=True))
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_k]
