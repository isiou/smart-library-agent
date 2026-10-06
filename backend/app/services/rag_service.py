"""Retrieval-augmented generation over ChromaDB.

Embeddings come from Ollama (``bge-m3``) and reranking from a local
CrossEncoder. ChromaDB's client is synchronous, so callers must run these
methods in a worker thread (``asyncio.to_thread``) — see ``app/tools``.
"""

from __future__ import annotations

import logging
import uuid

from app.config import (
    RAG_RERANK_ENABLED,
    RAG_RERANK_MAX_CANDIDATES,
    RAG_RERANK_TOP_K,
    RAG_TOP_K,
)
from app.database.chroma import get_chroma_client, get_or_create_collection
from app.services.embedding_service import EmbeddingService
from app.services.reranker_service import RerankerService


logger = logging.getLogger(__name__)

KNOWLEDGE_COLLECTION = "knowledge_entries"
REGULATIONS_COLLECTION = "regulations"


def _safe_int(value: object) -> int | None:
    """Convert to int, returning None on failure."""
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


class RAGService:
    @staticmethod
    def _embed_query(query: str) -> list[float]:
        return EmbeddingService.get_instance().embed(query)

    @staticmethod
    def _query_one(collection_name: str, embedding: list[float], top_k: int) -> tuple[list[str], list[dict]]:
        """Return (documents, metadatas) from one collection."""
        results = get_or_create_collection(collection_name).query(
            query_embeddings=[embedding],
            n_results=top_k,
            include=["documents", "metadatas", "distances"],
        )
        documents = results.get("documents", [[]])[0]
        metadatas = results.get("metadatas", [[]])[0]
        return documents, metadatas

    @staticmethod
    def retrieve(
        query: str,
        collection_name: str = KNOWLEDGE_COLLECTION,
        top_k: int | None = None,
    ) -> dict:
        """Search a single collection and return context text plus source metadata.

        Returns:
            {"context": "...", "sources": [{"title", "entry_id", "score", ...}, ...]}
        """
        return RAGService.retrieve_multi(query, [collection_name], top_k=top_k)

    @staticmethod
    def retrieve_multi(
        query: str,
        collection_names: list[str],
        top_k: int | None = None,
    ) -> dict:
        """Search several collections with ONE embedding, then rerank jointly.

        This is what lets the two previously separate RAG tools collapse into one:
        asking about policy used to embed the query twice and rerank twice.
        """
        if top_k is None:
            top_k = RAG_TOP_K

        # Embed once, reuse for every collection.
        query_embedding = RAGService._embed_query(query)

        per_collection: list[list[tuple[str, dict]]] = []
        for name in collection_names:
            try:
                docs, metas = RAGService._query_one(name, query_embedding, top_k)
            except Exception as e:
                logger.warning("Vector search failed for collection %s: %s", name, e)
                continue
            per_collection.append(
                [
                    (doc, {**meta, "_collection": name})
                    for doc, meta in zip(docs, metas, strict=False)
                ]
            )

        if not per_collection:
            return {"context": "", "sources": []}

        # Interleave round-robin before capping, so a cap never starves one
        # collection (regulations alone would otherwise fill every slot).
        candidates: list[tuple[str, dict]] = []
        for i in range(max(len(group) for group in per_collection)):
            for group in per_collection:
                if i < len(group):
                    candidates.append(group[i])

        if len(candidates) > RAG_RERANK_MAX_CANDIDATES:
            candidates = candidates[:RAG_RERANK_MAX_CANDIDATES]

        documents = [doc for doc, _ in candidates]
        metadatas = [meta for _, meta in candidates]

        # The cross-encoder costs ~1.6s per candidate on CPU, so it is bounded by
        # RAG_RERANK_MAX_CANDIDATES and can be switched off entirely.
        if RAG_RERANK_ENABLED:
            reranked = RerankerService.rerank_with_indices(query, documents, RAG_RERANK_TOP_K)
        else:
            # Keep vector-search order, with descending synthetic relevance.
            reranked = [(doc, 1.0 - i * 0.1, i) for i, doc in enumerate(documents[:RAG_RERANK_TOP_K])]

        context_parts: list[str] = []
        sources: list[dict] = []
        for i, (doc, score, orig_idx) in enumerate(reranked, 1):
            context_parts.append(f"[参考 {i}] (相关度: {score:.2f})\n{doc}")
            meta = metadatas[orig_idx] if orig_idx < len(metadatas) else {}
            sources.append(
                {
                    "index": i,
                    "score": round(float(score), 3),
                    "entry_id": _safe_int(meta.get("entry_id")),
                    "collection": meta.get("_collection", ""),
                    # `title` gives the UI a meaningful citation label. Vectors
                    # embedded before it was stored simply omit it.
                    "title": (meta.get("title") or "").strip(),
                    "source": meta.get("source", ""),
                    "category": meta.get("category", ""),
                }
            )

        return {
            "context": "\n\n---\n\n".join(context_parts),
            "sources": sources,
        }

    @staticmethod
    def replace_entry_vectors(
        *,
        entry_id: int,
        content: str,
        title: str = "",
        category: str = "general",
        source: str = "",
        collection_name: str = KNOWLEDGE_COLLECTION,
        chunked: bool = False,
        chunk_size: int | None = None,
        chunk_overlap: int | None = None,
    ) -> int:
        """Replace an entry's vectors, computing embeddings *before* deleting.

        This is the single safe path for (re)indexing one entry, and it replaces
        the delete-then-embed sequence that used to be duplicated across six call
        sites. That order was a silent data-loss bug: deleting first and then
        failing to embed (Ollama down, timeout, oversized input) removed the entry
        from search while the database still said ``is_vectorized = True`` and the
        API still returned 200.

        Embedding is the step that fails, so it runs first: if it raises, the
        previously indexed vectors are untouched and the caller can report a
        genuine error with a clean index.

        Returns the number of vectors written (0 when the content is empty).
        """
        content = (content or "").strip()
        src = (source or "").strip() or "unknown"
        collection = get_or_create_collection(collection_name)

        # Empty content is a real replacement too: retaining the old vectors
        # would keep deleted/cleared text searchable after the row was edited.
        if not content:
            RAGService.delete_entry_vectors(entry_id, collection_name)
            return 0

        if chunked:
            from app.utils.chunker import chunk_text

            chunks = chunk_text(content, chunk_size, chunk_overlap)
            if not chunks:
                RAGService.delete_entry_vectors(entry_id, collection_name)
                return 0
            documents = [f"[{title}]\n{c}" if title else c for c in chunks]
            metadatas = [
                {
                    "entry_id": str(entry_id),
                    "chunk_index": i,
                    "total_chunks": len(documents),
                    "title": title,
                    "source": src,
                    "category": category,
                    "vectorization_version": "0",
                }
                for i in range(len(documents))
            ]
            ids = [f"{collection_name}_{entry_id}_{uuid.uuid4().hex}" for _ in documents]
        else:
            documents = [f"[{title}]\n{content}" if title else content]
            metadatas = [
                {
                    "entry_id": str(entry_id),
                    "source": src,
                    "category": category,
                    "vectorization_version": "1",
                    "title": title,
                }
            ]
            ids = [f"{collection_name}_{entry_id}_{uuid.uuid4().hex}"]

        # --- failure-prone step first: nothing is destroyed if this raises ---
        embeddings = EmbeddingService.get_instance().embed_batch(documents)

        # Stage the replacement under fresh IDs first. Chroma writes can fail;
        # keeping old IDs until the new batch is accepted prevents an index gap.
        old_ids = RAGService._find_entry_vector_ids(collection, entry_id, collection_name)
        try:
            collection.add(ids=ids, embeddings=embeddings, documents=documents, metadatas=metadatas)
        except Exception:
            try:
                collection.delete(ids=ids)
            except Exception:
                logger.warning("Could not clean partially written vectors for entry %s", entry_id)
            raise
        if old_ids:
            try:
                collection.delete(ids=list(old_ids))
            except Exception:
                # New vectors are already live; surface cleanup failure so the
                # caller can report it while retaining a searchable replacement.
                logger.exception("Could not remove superseded vectors for entry %s", entry_id)
                raise
        return len(documents)

    @staticmethod
    def embed_and_store(
        texts: list[str],
        metadatas: list[dict],
        title: str = "",
        collection_name: str = KNOWLEDGE_COLLECTION,
    ) -> None:
        """Embed and store several chunks without touching existing vectors.

        Kept for seeding and bulk paths; per-entry (re)indexing should use
        :meth:`replace_entry_vectors` so a failure cannot destroy the old index.
        """
        if not texts:
            return

        import uuid

        enriched_texts = [f"[{title}]\n{t}" for t in texts] if title else texts
        embeddings = EmbeddingService.get_instance().embed_batch(enriched_texts)

        ids = [f"{collection_name}_{meta.get('entry_id', '')}_{uuid.uuid4().hex[:8]}" for meta in metadatas]
        get_or_create_collection(collection_name).add(
            ids=ids,
            embeddings=embeddings,
            documents=enriched_texts,
            metadatas=metadatas,
        )

    @staticmethod
    def delete_entry_vectors(entry_id: int, collection_name: str = KNOWLEDGE_COLLECTION) -> int:
        """Delete every vector belonging to an entry (legacy chunked and v1)."""
        collection = get_or_create_collection(collection_name)
        vector_ids = RAGService._find_entry_vector_ids(collection, entry_id, collection_name)
        if not vector_ids:
            return 0
        collection.delete(ids=sorted(vector_ids))
        return len(vector_ids)

    @staticmethod
    def clear_collection_vectors(collection_name: str = KNOWLEDGE_COLLECTION) -> int:
        """Delete every vector in a collection and return how many were removed."""
        client = get_chroma_client()
        try:
            collection = client.get_collection(collection_name)
            count = collection.count()
            client.delete_collection(collection_name)
            client.get_or_create_collection(collection_name)
            return count
        except Exception:
            logger.warning("Could not clear collection %s", collection_name)
            return 0

    @staticmethod
    def _find_entry_vector_ids(collection, entry_id: int, collection_name: str) -> set[str]:
        """Find an entry's vector ids by metadata (handles str and int forms)."""
        vector_ids: set[str] = set()
        for metadata_value in (str(entry_id), entry_id):
            try:
                results = collection.get(where={"entry_id": metadata_value}, include=["metadatas"])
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
        return vector_ids
