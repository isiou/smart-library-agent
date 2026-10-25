"""知识库条目的向量化规则。

知识库管理端与索引管理任务共用这一份实现。分开写会出现两种重建路径对
`vectorization_version` 的判断不一致，表现为「单独重建成功、批量重建却仍是旧格式」。
"""

from __future__ import annotations

from app.config import VECTORIZATION_VERSION_CURRENT
from app.database.models import KnowledgeEntry
from app.services.rag_service import RAGService


def vectorize_entry(entry: KnowledgeEntry, *, upgrade: bool = False) -> tuple[int, int]:
    """（重新）索引一条知识库条目，返回 (写入的向量数, 该行应记的版本号)。

    只读 `entry` 上已经加载好的标量字段，绝不改动它：调用方用 `asyncio.to_thread`
    把这里放到工作线程上，而 ORM 对象绑在会话上、不是线程安全的 —— 在工作线程里
    改一个可能已过期的对象，轻则更新丢失，重则触发又一次取数。版本回写由调用方
    在事件循环线程上完成。

    无可索引内容（正文为空）时返回 0，调用方才能把「跳过」与「已索引」分开；
    返回 None 会让每个调用方都无条件把 `is_vectorized` 置为 True。

    嵌入发生在 `RAGService.replace_entry_vectors` 内部，它先算嵌入再删除旧向量，
    因此失败时旧索引保持完整。
    """
    # 版本 0 的行存的是遗留的分块向量；版本 1 及以上是每条一个向量。
    version = entry.vectorization_version or 0
    chunked = version < VECTORIZATION_VERSION_CURRENT
    if upgrade:
        version = VECTORIZATION_VERSION_CURRENT
        chunked = False

    written = RAGService.replace_entry_vectors(
        entry_id=entry.id,
        content=entry.content,
        title=entry.title or "",
        category=entry.category or "通用资料",
        source=entry.source or "手动录入",
        collection_name="knowledge_entries",
        chunked=chunked,
    )
    return written, (version if written else entry.vectorization_version or 0)
