from app.config import RAG_RERANK_TOP_K, RAG_TOP_K
from app.database.chroma import get_or_create_collection
from app.services.embedding_service import EmbeddingService
from app.services.reranker_service import RerankerService

class RAGService:
    @staticmethod
    def retrieve(query: str, collection_name: str = "knowledge_entries", top_k: int | None = None) -> str:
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
        if not documents:
            return ""

        reranked = RerankerService.rerank(query, documents, RAG_RERANK_TOP_K)

        context_parts = []
        for i, (doc, score) in enumerate(reranked, 1):
            context_parts.append(f"[参考 {i}] (相关度: {score:.2f})\n{doc}")

        return "\n\n---\n\n".join(context_parts)

    @staticmethod
    def embed_and_store(texts: list[str], metadatas: list[dict], collection_name: str = "knowledge_entries"):
        if not texts:
            return

        embedding_svc = EmbeddingService.get_instance()
        embeddings = embedding_svc.embed_batch(texts)

        collection = get_or_create_collection(collection_name)
        ids = [f"{collection_name}_{meta.get('entry_id', '')}_{i}" for i, meta in enumerate(metadatas)]
        collection.add(
            ids=ids,
            embeddings=embeddings,
            documents=texts,
            metadatas=metadatas,
        )

    @staticmethod
    def delete_from_collection(entry_id: int, collection_name: str = "knowledge_entries"):
        collection = get_or_create_collection(collection_name)
        try:
            results = collection.get(
                where={"entry_id": str(entry_id)},
                include=[],
            )
            if results.get("ids"):
                collection.delete(ids=results["ids"])
        except Exception:
            pass
