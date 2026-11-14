"""知识库条目的向量化规则，管理端与索引管理任务共用。"""

from __future__ import annotations

from app.config import VECTORIZATION_VERSION_CURRENT
from app.database.models import KnowledgeEntry
from app.services.rag_service import RAGService


def vectorize_entry(entry: KnowledgeEntry, *, upgrade: bool = False) -> tuple[int, int]:
    """（重新）索引一条知识库条目，不改动 `entry` 本身。

    Args:
        entry: 知识库条目，只读已加载的标量字段，版本回写由调用方在事件循环线程完成。
        upgrade: 为 True 时强制升级到当前向量格式。

    Returns:
        写入的向量数与该行应记的版本号；正文为空时向量数为 0，便于区分跳过与已索引。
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
