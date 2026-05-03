import logging

from app.config import RAG_RERANK_TOP_K, RAG_TOP_K
from app.database.chroma import get_or_create_collection
from app.services.embedding_service import EmbeddingService
from app.services.reranker_service import RerankerService

logger = logging.getLogger(__name__)


class RAGService:
    @staticmethod
    def retrieve(query: str, collection_name: str = "knowledge_entries", top_k: int | None = None) -> dict:
        """Search and return context text + source metadata.

        Returns:
            {"context": "...", "sources": [{"title": "...", "entry_id": 1, "score": 0.85}, ...]}
        """
        if top_k is None:
            top_k = RAG_TOP_K

        embedding_svc = EmbeddingService.get_instance()
        query_embedding = embedding_svc.embed(query)

        collection = get_or_create_collection(collection_name)
        results = collection.query(
            query_embeddings=[query_embedding],
            n_results=top_k,
            include=["documents", "metadatas", "distances"],
        )

        documents = results.get("documents", [[]])[0]
        metadatas = results.get("metadatas", [[]])[0]
        if not documents:
            return {"context": "", "sources": []}

        reranked = RerankerService.rerank(query, documents, RAG_RERANK_TOP_K)

        context_parts = []
        sources = []
        for i, (doc, score) in enumerate(reranked, 1):
            context_parts.append(f"[参考 {i}] (相关度: {score:.2f})\n{doc}")
            # Extract source info from metadata (find matching metadata by document text)
            meta = {}
            for j, d in enumerate(documents):
                if d == doc and j < len(metadatas):
                    meta = metadatas[j]
                    break
            sources.append(
                {
                    "index": i,
                    "score": round(score, 3),
                    "entry_id": int(meta.get("entry_id", 0)) if meta.get("entry_id") else None,
                    "source": meta.get("source", ""),
                    "category": meta.get("category", ""),
                }
            )

        return {
            "context": "\n\n---\n\n".join(context_parts),
            "sources": sources,
        }

    @staticmethod
    def embed_and_store(
        texts: list[str],
        metadatas: list[dict],
        title: str = "",
        collection_name: str = "knowledge_entries",
    ):
        if not texts:
            return

        enriched_texts = [f"[{title}]\n{t}" for t in texts] if title else texts

        embedding_svc = EmbeddingService.get_instance()
        embeddings = embedding_svc.embed_batch(enriched_texts)

        collection = get_or_create_collection(collection_name)
        ids = [f"{collection_name}_{meta.get('entry_id', '')}_{i}" for i, meta in enumerate(metadatas)]
        collection.add(
            ids=ids,
            embeddings=embeddings,
            documents=enriched_texts,
            metadatas=metadatas,
        )

    @staticmethod
    def delete_from_collection(entry_id: int, collection_name: str = "knowledge_entries"):
        collection = get_or_create_collection(collection_name)
        try:
            results = collection.get(where={"entry_id": str(entry_id)}, include=[])
            if results.get("ids"):
                collection.delete(ids=results["ids"])
        except Exception as e:
            logger.warning("Failed to delete entry %s from ChromaDB: %s", entry_id, e)
