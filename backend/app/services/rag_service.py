"""基于 ChromaDB 的检索增强服务"""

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

# 向量写操作共用进程级锁
_WRITE_LOCK = threading.RLock()


def _safe_int(value: object) -> int | None:
    """将值转换为整数"""
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


class RAGService:
    """向量库统一访问入口"""

    @staticmethod
    def _embed_query(query: str) -> list[float]:
        """查询嵌入并在瞬时失败时重试一次"""
        embedder = EmbeddingService.get_instance()
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                return embedder.embed(query)
            except Exception as exc:
                last_error = exc
                if attempt == 0:
                    logger.warning("查询嵌入失败，重试一次：%s", exc)
                    time.sleep(0.2)
        assert last_error is not None
        raise last_error

    @staticmethod
    def _query_one(
        collection_name: str, embedding: list[float], top_k: int
    ) -> tuple[list[str], list[dict]]:
        """从集合读取文档与元数据"""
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
        """将平方欧氏距离换算为余弦相似度"""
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
        """单集合语义检索

        Args:
            collection_name: 集合名
            query: 检索查询
            top_k: 最大返回条数
            where: 元数据过滤条件

        Returns:
            正文、元数据与相似度元组列表
        """
        if not (query or "").strip():
            return []

        # 集合为空时跳过嵌入调用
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
        """多集合检索并统一重排

        Args:
            query: 检索查询
            collection_names: 参与检索的集合名
            top_k: 每集合召回数
            rerank_top_k: 重排后返回条数

        Returns:
            含上下文与来源的字典
        """
        if top_k is None:
            top_k = RAG_TOP_K
        if rerank_top_k is None:
            rerank_top_k = RAG_RERANK_TOP_K

        # 复用同一次嵌入查询多个集合
        query_embedding = await run_rag(RAGService._embed_query, query)

        per_collection: list[list[tuple[str, dict]]] = []
        failed: list[str] = []
        for name in collection_names:
            try:
                docs, metas = await run_rag(
                    RAGService._query_one, name, query_embedding, top_k
                )
            except Exception as e:
                logger.warning("集合 %s 的向量检索失败：%s", name, e)
                failed.append(name)
                continue
            per_collection.append(
                [
                    (doc, {**meta, "_collection": name})
                    for doc, meta in zip(docs, metas, strict=False)
                ]
            )

        # 全部集合失败时标记服务不可用
        if collection_names and len(failed) == len(collection_names):
            return {"context": "", "sources": [], "error": "vector_search_failed"}

        if not per_collection:
            return {"context": "", "sources": []}

        # 截断前轮转交错各集合结果
        candidates: list[tuple[str, dict]] = []
        for i in range(max(len(group) for group in per_collection)):
            for group in per_collection:
                if i < len(group):
                    candidates.append(group[i])

        if len(candidates) > RAG_RERANK_MAX_CANDIDATES:
            candidates = candidates[:RAG_RERANK_MAX_CANDIDATES]

        documents = [doc for doc, _ in candidates]
        metadatas = [meta for _, meta in candidates]

        # 候选数受限且重排走独立线程池
        if RAG_RERANK_ENABLED:
            reranked = await run_rerank(
                RerankerService.rerank_with_indices, query, documents, rerank_top_k
            )
        else:
            # 降级排序留在事件循环执行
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
                    # 旧向量可能缺少标题字段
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
        """替换条目的全部向量

        Args:
            entry_id: 条目标识
            content: 条目正文
            title: 标题
            category: 分类标签
            source: 来源标签
            collection_name: 目标集合
            chunked: 是否分块写入
            chunk_size: 分块大小
            chunk_overlap: 分块重叠

        Returns:
            写入的向量数
        """
        content = (content or "").strip()
        src = (source or "").strip() or "unknown"
        collection = get_or_create_collection(collection_name)

        # 正文为空时仍需删除旧向量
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
                    # 分块向量格式的版本号
                    "vectorization_version": "0",
                }
                for i in range(len(documents))
            ]
            ids = [
                f"{collection_name}_{entry_id}_{uuid.uuid4().hex}" for _ in documents
            ]
        else:
            documents = [f"[{title}]\n{content}" if title else content]
            metadatas = [
                {
                    "entry_id": str(entry_id),
                    "source": src,
                    "category": category,
                    # 与数据库列共用当前版本号
                    "vectorization_version": str(VECTORIZATION_VERSION_CURRENT),
                    "title": title,
                }
            ]
            ids = [f"{collection_name}_{entry_id}_{uuid.uuid4().hex}"]

        # 先执行可能失败的步骤
        embeddings = EmbeddingService.get_instance().embed_batch(documents)

        # 新向量先写旧向量后删
        with _WRITE_LOCK:
            old_ids = RAGService._find_entry_vector_ids(
                collection, entry_id, collection_name
            )
            try:
                collection.add(
                    ids=ids,
                    embeddings=embeddings,
                    documents=documents,
                    metadatas=metadatas,
                )
            except Exception:
                try:
                    collection.delete(ids=ids)
                except Exception:
                    logger.warning(
                        "无法清理条目 %s 的部分写入向量",
                        entry_id,
                    )
                raise
            if old_ids:
                try:
                    collection.delete(ids=list(old_ids))
                except Exception:
                    # 清理失败仍抛出并保留可检索副本
                    logger.exception(
                        "Could not remove superseded vectors for entry %s", entry_id
                    )
                    raise
        return len(documents)

    @staticmethod
    def delete_entry_vectors(
        entry_id: int, collection_name: str = KNOWLEDGE_COLLECTION
    ) -> int:
        """删除条目的全部向量"""
        collection = get_or_create_collection(collection_name)
        with _WRITE_LOCK:
            vector_ids = RAGService._find_entry_vector_ids(
                collection, entry_id, collection_name
            )
            if not vector_ids:
                return 0
            collection.delete(ids=sorted(vector_ids))
            return len(vector_ids)

    @staticmethod
    def _find_entry_vector_ids(
        collection, entry_id: int, collection_name: str
    ) -> set[str]:
        """按元数据查询条目的向量标识"""
        vector_ids: set[str] = set()
        for metadata_value in (str(entry_id), entry_id):
            try:
                results = collection.get(
                    where={"entry_id": metadata_value}, include=["metadatas"]
                )
            except Exception as e:
                logger.debug(
                    "在 %s 中按值 %r 查询条目 %s 的向量元数据失败：%s",
                    entry_id,
                    collection_name,
                    metadata_value,
                    e,
                )
                continue
            vector_ids.update(results.get("ids") or [])
        return vector_ids
