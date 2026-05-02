from app.config import RERANKER_MODEL

class RerankerService:
    _model = None

    @classmethod
    def load_model(cls):
        if cls._model is not None:
            return
        try:
            from sentence_transformers import CrossEncoder

            cls._model = CrossEncoder(RERANKER_MODEL)
        except Exception as e:
            print(f"Warning: Failed to load reranker model: {e}")
            cls._model = None

    @classmethod
    def rerank(cls, query: str, documents: list[str], top_k: int = 3) -> list[tuple[str, float]]:
        if cls._model is None:
            return [(doc, 0.0) for doc in documents[:top_k]]
        pairs = [[query, doc] for doc in documents]
        scores = cls._model.predict(pairs)
        scored = list(zip(documents, scores, strict=True))
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_k]
