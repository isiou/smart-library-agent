"""基于 ChromaDB 的检索增强（RAG）。

嵌入由 Ollama 的 `bge-m3` 提供，重排由本地 CrossEncoder 提供。ChromaDB 客户端是
同步的：多集合检索入口 `retrieve_multi` 是 async，内部把嵌入与 Chroma 查询经
`app.utils.executors.run_rag` 下放专用线程池、把重排经 `run_rerank` 下放独立的
单线程重排池；其余同步入口（`query_collection`、索引写入）的调用方必须经
`run_rag` 调用，否则会占住默认执行器并拖慢登录与上传。
"""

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

# Chroma 的 PersistentClient 是按单进程设计的；同一进程内多个入口（索引任务、
# 单条重建、特藏编辑、删除）仍可能同时写同一个 collection，触发 metadata segment
# 损坏。写操作共用一把进程级可重入锁；嵌入/LLM 调用留在锁外，不能把网络延迟
# 变成全局写串行。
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
        """把 Chroma 的平方欧氏距离换算成余弦相似度。

        集合是用 `get_or_create_collection(name)` 建的，没有指定 `hnsw:space`，
        所以距离是默认的 L2（平方欧氏）。bge-m3 的输出已经是单位向量（实测模长
        1.0000），于是 d = 2 - 2·cos，即 cos = 1 - d/2。
        """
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
        """单集合语义检索，返回 (正文, 元数据, 余弦相似度)。

        向量库访问统一走 `RAGService`：Chroma 是同步 API，调用方必须经
        `run_rag`（写入路径除外），否则阻塞事件循环。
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
    ) -> dict:
        """用一次嵌入检索多个 collection，再统一重排。

        多集合检索必须共用一次嵌入、联合重排：逐集合各嵌一次会让每个政策类提问
        付两遍嵌入 + 两遍重排的代价，`scope="all"` 就是为此存在的。

        参数与返回结构保持不变；只是内部改为分池执行：嵌入与 Chroma 查询经
        `run_rag`，重排经 `run_rerank`（独立单线程池）。重排是纯 CPU 密集
        （本地 CrossEncoder，8 候选约 1.4s），与多为等待 Ollama 网络的 Chroma
        查询共用 RAG 池时，并发对话会互相排队 —— 拆开后互不挤占。
        """
        if top_k is None:
            top_k = RAG_TOP_K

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

        # 全部集合失败与「检索成功但没有命中」必须区分：前者是服务不可用，
        # 不能让工具把它答成「馆内没有相关规定」。
        if collection_names and len(failed) == len(collection_names):
            return {"context": "", "sources": [], "error": "vector_search_failed"}

        if not per_collection:
            return {"context": "", "sources": []}

        # 截断之前先轮转交错，避免截断总是饿死某一个 collection
        # （否则规章制度会独自占满所有名额）。
        candidates: list[tuple[str, dict]] = []
        for i in range(max(len(group) for group in per_collection)):
            for group in per_collection:
                if i < len(group):
                    candidates.append(group[i])

        if len(candidates) > RAG_RERANK_MAX_CANDIDATES:
            candidates = candidates[:RAG_RERANK_MAX_CANDIDATES]

        documents = [doc for doc, _ in candidates]
        metadatas = [meta for _, meta in candidates]

        # 交叉编码器在 CPU 上约 180ms/候选（8 条约 1.4s），因此候选数由
        # RAG_RERANK_MAX_CANDIDATES 限住，也可以整个关掉。重排经 run_rerank
        # 落在独立的单线程重排池上，RAG 池线程在它计算期间保持空闲给 Chroma 查询。
        if RAG_RERANK_ENABLED:
            reranked = await run_rerank(
                RerankerService.rerank_with_indices, query, documents, RAG_RERANK_TOP_K
            )
        else:
            # 降级只是列表切片，留在事件循环上做，不值得再付一次线程切换。
            reranked = degrade_by_original_order(documents, RAG_RERANK_TOP_K)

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
                    # `title` 让界面能给出可读的引用标签；更早写入、还没带这个字段的
                    # 向量自然为空串。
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
        """替换某个条目的向量，先算嵌入再删旧向量。

        这是单条（重新）索引的唯一安全路径。反过来（先删后嵌）是一个静默数据丢失
        缺陷：删除成功而嵌入失败时（Ollama 挂掉、超时、输入超限），条目已从检索中
        消失，而数据库里仍然写着 `is_vectorized = True`、API 仍然返回 200。

        失败的就是嵌入这一步，所以它必须最先跑：一旦抛错，原有向量分毫未动，调用方
        能报出真实错误且索引依然干净。

        返回写入的向量数（内容为空时返回 0）。
        """
        content = (content or "").strip()
        src = (source or "").strip() or "unknown"
        collection = get_or_create_collection(collection_name)

        # 内容为空也是一次真实的替换：留着旧向量会让已删除/已清空的文本在行被编辑后
        # 依然可被检索到。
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

        # 新向量先用全新 ID 写入，旧 ID 留到最后再删：Chroma 写入可能失败，保留旧向量
        # 直到新批次被接受，才不会出现索引空档。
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
                    # 新向量已经生效，这里仍要把清理失败抛出去：调用方能据此报告问题，
                    # 同时保留一份可检索的替代。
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
        """嵌入并写入若干文本，不触碰已有向量。

        给建库播种这类「还没有索引」的路径用（`seed_data.py`）。重新索引一个
        已存在的条目必须走 `replace_entry_vectors`：这里的写法在嵌入失败时不会
        毁掉旧索引，但那正是唯一入口存在的理由。
        """
        if not texts:
            return

        enriched_texts = [f"[{title}]\n{t}" for t in texts] if title else texts
        embeddings = EmbeddingService.get_instance().embed_batch(enriched_texts)

        ids = [f"{collection_name}_{meta.get('entry_id', '')}_{uuid.uuid4().hex[:8]}" for meta in metadatas]
        with _WRITE_LOCK:
            get_or_create_collection(collection_name).add(
                ids=ids,
                embeddings=embeddings,
                documents=enriched_texts,
                metadatas=metadatas,
            )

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
