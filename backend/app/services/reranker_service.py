from app.config import RERANKER_MODEL

class RerankerService:
    _model = None
    _loading = False

    @classmethod
    def _ensure_model(cls):
        if cls._model is not None:
            return
        if cls._loading:
            return
        cls._loading = True
        try:
            from sentence_transformers import CrossEncoder

            cls._model = CrossEncoder(RERANKER_MODEL)
            print(f"Reranker model loaded: {RERANKER_MODEL}")
        except Exception as e:
            print(f"Warning: Failed to load reranker model: {e}")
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
