"""基于 ChromaDB 的检索增强（RAG）。"""

from __future__ import annotations

import logging
import threading
import time
import uuid

from app.config import (
    RAG_RERANK_ENABLED,
    RAG_RERANK_MAX_CANDIDATES,
    RAG_RERANK_TOP_K,
    RAG_TOP_K,
    VECTORIZATION_VERSION_CURRENT,
)
from app.database.chroma import get_or_create_collection
from app.services.embedding_service import EmbeddingService
from app.services.reranker_service import RerankerService, degrade_by_original_order
from app.utils.executors import run_rag, run_rerank


logger = logging.getLogger(__name__)

KNOWLEDGE_COLLECTION = "knowledge_entries"
REGULATIONS_COLLECTION = "regulations"

# Chroma 写操作共用进程级可重入锁，嵌入等网络调用留在锁外。
_WRITE_LOCK = threading.RLock()


def _safe_int(value: object) -> int | None:
    """把值转成 int，失败返回 None。"""
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


class RAGService:
    """向量库访问的统一入口：检索、索引写入与删除。"""

    @staticmethod
    def _embed_query(query: str) -> list[float]:
        """查询嵌入；一次瞬时失败（常见是 Ollama 502）重试一次。"""
        embedder = EmbeddingService.get_instance()
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                return embedder.embed(query)
            except Exception as exc:
                last_error = exc
                if attempt == 0:
                    logger.warning("Query embedding failed, retrying once: %s", exc)
                    time.sleep(0.2)
        assert last_error is not None
        raise last_error

    @staticmethod
    def _query_one(collection_name: str, embedding: list[float], top_k: int) -> tuple[list[str], list[dict]]:
        """从单个 collection 返回 (documents, metadatas)。"""
        results = get_or_create_collection(collection_name).query(
            query_embeddings=[embedding],
            n_results=top_k,
            include=["documents", "metadatas", "distances"],
        )
        documents = results.get("documents", [[]])[0]
        metadatas = results.get("metadatas", [[]])[0]
        return documents, metadatas

    @staticmethod
    def l2_distance_to_cosine(distance: float | None) -> float | None:
        """把 Chroma 默认的平方欧氏距离换算成余弦相似度（单位向量下 cos = 1 - d/2）。"""
        if distance is None:
            return None
        return round(1.0 - float(distance) / 2.0, 3)

    @staticmethod
    def query_collection(
        collection_name: str,
        query: str,
        top_k: int,
        *,
        where: dict | None = None,
    ) -> list[tuple[str, dict, float | None]]:
        """单集合语义检索，调用方必须经 `run_rag` 下放线程池。

        Args:
            collection_name: 集合名。
            query: 检索查询。
            top_k: 最多返回条数。
            where: Chroma 元数据过滤条件。

        Returns:
            (正文, 元数据, 余弦相似度) 元组列表。
        """
        if not (query or "").strip():
            return []

        # 先看集合里有没有东西，再付一次嵌入：空集合（刚导入、还没建索引）不该白调 Ollama。
        collection = get_or_create_collection(collection_name)
        count = collection.count()
        if not count:
            return []

        embedding = RAGService._embed_query(query)

        query_kwargs = {
            "query_embeddings": [embedding],
            "n_results": min(top_k, count),
            "include": ["documents", "metadatas", "distances"],
        }
        if where:
            query_kwargs["where"] = where
        results = collection.query(**query_kwargs)
        documents = (results.get("documents") or [[]])[0]
        metadatas = (results.get("metadatas") or [[]])[0]
        distances = (results.get("distances") or [[]])[0]

        return [
            (doc, meta or {}, RAGService.l2_distance_to_cosine(dist))
            for doc, meta, dist in zip(documents, metadatas, distances, strict=False)
        ]

    @staticmethod
    async def retrieve_multi(
        query: str,
        collection_names: list[str],
        top_k: int | None = None,
        rerank_top_k: int | None = None,
    ) -> dict:
        """用一次嵌入检索多个 collection，再统一重排。

        Args:
            query: 检索查询。
            collection_names: 参与检索的集合名列表。
            top_k: 每集合的候选召回数，默认 `RAG_TOP_K`。
            rerank_top_k: 重排后的返回条数，默认 `RAG_RERANK_TOP_K`。

        Returns:
            含 `context` 与 `sources` 的字典；全部集合失败时另带
            `error="vector_search_failed"`，与空命中区分。
        """
        if top_k is None:
            top_k = RAG_TOP_K
        if rerank_top_k is None:
            rerank_top_k = RAG_RERANK_TOP_K

        # 先算嵌入，再复用给每个 collection。
        query_embedding = await run_rag(RAGService._embed_query, query)

        per_collection: list[list[tuple[str, dict]]] = []
        failed: list[str] = []
        for name in collection_names:
            try:
                docs, metas = await run_rag(RAGService._query_one, name, query_embedding, top_k)
            except Exception as e:
                logger.warning("Vector search failed for collection %s: %s", name, e)
                failed.append(name)
                continue
            per_collection.append(
                [(doc, {**meta, "_collection": name}) for doc, meta in zip(docs, metas, strict=False)]
            )

        # 全部集合失败是服务不可用，必须与空命中区分，不能答成「馆内没有相关规定」。
        if collection_names and len(failed) == len(collection_names):
            return {"context": "", "sources": [], "error": "vector_search_failed"}

        if not per_collection:
            return {"context": "", "sources": []}

        # 截断前先轮转交错，避免某一个 collection 独占全部名额。
        candidates: list[tuple[str, dict]] = []
        for i in range(max(len(group) for group in per_collection)):
            for group in per_collection:
                if i < len(group):
                    candidates.append(group[i])

        if len(candidates) > RAG_RERANK_MAX_CANDIDATES:
            candidates = candidates[:RAG_RERANK_MAX_CANDIDATES]

        documents = [doc for doc, _ in candidates]
        metadatas = [meta for _, meta in candidates]

        # 候选数由 RAG_RERANK_MAX_CANDIDATES 限住；重排经 run_rerank 走独立单线程池。
        if RAG_RERANK_ENABLED:
            reranked = await run_rerank(RerankerService.rerank_with_indices, query, documents, rerank_top_k)
        else:
            # 降级只是列表切片，留在事件循环上做，不值得再付一次线程切换。
            reranked = degrade_by_original_order(documents, rerank_top_k)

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
                    # `title` 供界面展示可读引用标签，旧向量没有该字段时为空串。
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
        """替换某个条目的向量：先算嵌入再删旧向量，是单条重新索引的唯一入口。

        Args:
            entry_id: 条目 id。
            content: 条目正文。
            title: 标题，会拼进向量正文。
            category: 分类标签。
            source: 来源标签。
            collection_name: 目标集合名。
            chunked: 为 True 时分块写入多个向量。
            chunk_size: 分块大小，None 用默认。
            chunk_overlap: 分块重叠，None 用默认。

        Returns:
            写入的向量数，内容为空时返回 0。
        """
        content = (content or "").strip()
        src = (source or "").strip() or "unknown"
        collection = get_or_create_collection(collection_name)

        # 内容为空也要删旧向量，避免已清空的文本仍可被检索。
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
                    # v0 = 旧的分块向量，一条内容对应多个向量。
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
                    # 与 SQLite 列的当前版本号同源，避免两处各写一个字面量。
                    "vectorization_version": str(VECTORIZATION_VERSION_CURRENT),
                    "title": title,
                }
            ]
            ids = [f"{collection_name}_{entry_id}_{uuid.uuid4().hex}"]

        # 先跑会失败的那一步：它抛错时什么都还没被破坏
        embeddings = EmbeddingService.get_instance().embed_batch(documents)

        # 新向量用全新 ID 先写入、旧 ID 最后删，避免 Chroma 写入失败留下索引空档。
        with _WRITE_LOCK:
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
                    # 新向量已生效，清理失败仍要抛出，同时保留可检索的替代。
                    logger.exception("Could not remove superseded vectors for entry %s", entry_id)
                    raise
        return len(documents)

    @staticmethod
    def delete_entry_vectors(entry_id: int, collection_name: str = KNOWLEDGE_COLLECTION) -> int:
        """删除某条目的全部向量（遗留的分块向量与当前版本向量）。"""
        collection = get_or_create_collection(collection_name)
        with _WRITE_LOCK:
            vector_ids = RAGService._find_entry_vector_ids(collection, entry_id, collection_name)
            if not vector_ids:
                return 0
            collection.delete(ids=sorted(vector_ids))
            return len(vector_ids)

    @staticmethod
    def _find_entry_vector_ids(collection, entry_id: int, collection_name: str) -> set[str]:
        """按 metadata 查条目的向量 id（字符串与整数两种写法都要试）。"""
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
