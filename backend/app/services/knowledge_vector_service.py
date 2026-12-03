"""知识库条目向量化规则"""

from __future__ import annotations

from app.config import VECTORIZATION_VERSION_CURRENT
from app.database.models import KnowledgeEntry
from app.services.rag_service import RAGService


def vectorize_entry(entry: KnowledgeEntry, *, upgrade: bool = False) -> tuple[int, int]:
    """重建单条知识库条目的向量

    Args:
        entry: 知识库条目
        upgrade: 是否强制升级向量格式

    Returns:
        向量数与应记录的版本号
    """
    # 版本 0 为遗留分块向量，版本 1 起每条一向量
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
