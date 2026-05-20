import logging

from app.config import RAG_RERANK_TOP_K, RAG_TOP_K
from app.database.chroma import get_or_create_collection
from app.services.embedding_service import EmbeddingService
from app.services.reranker_service import RerankerService

logger = logging.getLogger(__name__)


def _safe_int(value: object) -> int | None:
    """Safely convert a value to int, returning None on failure."""
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


class RAGService:
    @staticmethod
    def retrieve(
        query: str, collection_name: str = "knowledge_entries", top_k: int | None = None
    ) -> dict:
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

        reranked = RerankerService.rerank_with_indices(
            query, documents, RAG_RERANK_TOP_K
        )

        context_parts = []
        sources = []
        for i, (doc, score, orig_idx) in enumerate(reranked, 1):
            context_parts.append(f"[参考 {i}] (相关度: {score:.2f})\n{doc}")
            meta = metadatas[orig_idx] if orig_idx < len(metadatas) else {}
            sources.append(
                {
                    "index": i,
                    "score": round(score, 3),
                    "entry_id": (_safe_int(meta.get("entry_id"))),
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
    ) -> None:
        if not texts:
            return

        enriched_texts = [f"[{title}]\n{t}" for t in texts] if title else texts

        embedding_svc = EmbeddingService.get_instance()
        embeddings = embedding_svc.embed_batch(enriched_texts)

        collection = get_or_create_collection(collection_name)
        ids = [
            f"{collection_name}_{meta.get('entry_id', '')}_{i}"
            for i, meta in enumerate(metadatas)
        ]
        collection.add(
            ids=ids,
            embeddings=embeddings,
            documents=enriched_texts,
            metadatas=metadatas,
        )

    @staticmethod
    def embed_one_entry(
        entry_id: int,
        content: str,
        title: str = "",
        category: str = "general",
        collection_name: str = "knowledge_entries",
        source: str = "",
    ) -> None:
        """Embed a single knowledge entry as ONE vector — no chunking.

        1 entry = 1 vector = 1 complete document in ChromaDB.
        """
        if not content.strip():
            return

        src = (source or "").strip() or "unknown"
        enriched = f"[{title}]\n{content}" if title else content
        embedding_svc = EmbeddingService.get_instance()
        embedding = embedding_svc.embed(enriched)

        collection = get_or_create_collection(collection_name)
        doc_id = f"{collection_name}_{entry_id}_v1"
        collection.add(
            ids=[doc_id],
            embeddings=[embedding],
            documents=[enriched],
            metadatas=[
                {
                    "entry_id": str(entry_id),
                    "source": src,
                    "category": category,
                    "vectorization_version": "1",
                    "title": title,
                }
            ],
        )

    @staticmethod
    def delete_entry_vectors(
        entry_id: int, collection_name: str = "knowledge_entries"
    ) -> int:
        """Delete all vectors for an entry (both old chunk format and new v1 format)."""
        collection = get_or_create_collection(collection_name)
        vector_ids = RAGService._find_entry_vector_ids(
            collection, entry_id, collection_name
        )
        if not vector_ids:
            return 0

        collection.delete(ids=sorted(vector_ids))
        return len(vector_ids)

    @staticmethod
    def clear_collection_vectors(collection_name: str = "knowledge_entries") -> int:
        """Delete every vector in a collection and return the number removed."""
        collection = get_or_create_collection(collection_name)
        results = collection.get(include=["metadatas"])
        vector_ids = results.get("ids") or []
        if not vector_ids:
            return 0

        collection.delete(ids=vector_ids)
        return len(vector_ids)

    @staticmethod
    def _find_entry_vector_ids(
        collection, entry_id: int, collection_name: str
    ) -> set[str]:
        """Find vectors by metadata and deterministic ID prefix.

        Older local Chroma data may have slightly different metadata typing, while
        all writers use IDs shaped like "{collection}_{entry_id}_...". Checking
        both avoids leaving stale vectors behind during deletes.
        """
        vector_ids: set[str] = set()
        entry_id_str = str(entry_id)
        lookup_succeeded = False

        for metadata_value in (entry_id_str, entry_id):
            try:
                results = collection.get(
                    where={"entry_id": metadata_value},
                    include=["metadatas"],
                )
                lookup_succeeded = True
            except Exception as e:
                logger.debug(
                    "Vector metadata lookup failed for entry %s in %s with value %r: %s",
                    entry_id,
                    collection_name,
                    metadata_value,
                    e,
                )
                continue

            vector_ids.update(results.get("ids") or [])

        id_prefix = f"{collection_name}_{entry_id}_"
        try:
            results = collection.get(include=["metadatas"])
            lookup_succeeded = True
        except Exception as e:
            logger.debug(
                "Vector prefix lookup failed for entry %s in %s: %s",
                entry_id,
                collection_name,
                e,
            )
            if not lookup_succeeded:
                raise RuntimeError(
                    f"Failed to look up vectors for entry {entry_id} in {collection_name}"
                ) from e
            return vector_ids

        ids = results.get("ids") or []
        metadatas = results.get("metadatas") or []
        for vector_id, metadata in zip(ids, metadatas, strict=False):
            meta_entry_id = (metadata or {}).get("entry_id")
            if vector_id.startswith(id_prefix) or str(meta_entry_id) == entry_id_str:
                vector_ids.add(vector_id)

        return vector_ids

    @staticmethod
    def delete_from_collection(
        entry_id: int, collection_name: str = "knowledge_entries"
    ) -> int:
        """Deprecated: use delete_entry_vectors instead."""
        return RAGService.delete_entry_vectors(entry_id, collection_name)
