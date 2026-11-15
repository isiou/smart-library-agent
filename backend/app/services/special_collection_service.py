"""特藏语义检索、知识图谱抽取与 AI 辅助虚拟策展。

实现按领域拆到 `app.services.special_collection` 包；本模块保留原有导入路径，
外部 `import app.services.special_collection_service as scs` 无需修改。
"""

from __future__ import annotations

from app.services.rag_service import RAGService
from app.services.special_collection.common import (
    ARCHIVED_STATUS,
    BULK_EMBED_MAX_CONTENT,
    COLLECTION_TYPES,
    CURATION_TERM_ALIASES,
    ENTITY_TYPES,
    SCHOLAR_SOURCE_PREFIX,
    SPECIAL_COLLECTION_CHROMA,
    TYPE_HONGSHU,
    TYPE_LANGUAGE,
    TYPE_MINNAN,
    TYPE_OTHER,
    Triple,
    flatten_keywords,
    is_scholar_source,
    public_source_url,
)
from app.services.special_collection.curation import (
    CurationResult,
    _curation_candidates,
    _parse_curation,
    generate_exhibition,
    set_exhibition_status,
    update_exhibition,
)
from app.services.special_collection.graph import (
    _parse_triples,
    _verified_triples,
    build_scholar_triples_from_item,
    entity_suggestions,
    extract_triples_for_item,
    graph_stats,
    load_graph,
    normalize_predicate,
    rebuild_graph_for_item,
)
from app.services.special_collection.indexing import (
    build_item_text,
    filter_active_hits,
    index_item,
    reindex_items,
    retrieve_special,
)
from app.services.special_collection.scholars import parse_papers, scholar_profile


__all__ = [
    "ARCHIVED_STATUS",
    "BULK_EMBED_MAX_CONTENT",
    "COLLECTION_TYPES",
    "CURATION_TERM_ALIASES",
    "ENTITY_TYPES",
    "SCHOLAR_SOURCE_PREFIX",
    "SPECIAL_COLLECTION_CHROMA",
    "TYPE_HONGSHU",
    "TYPE_LANGUAGE",
    "TYPE_MINNAN",
    "TYPE_OTHER",
    "CurationResult",
    "RAGService",
    "Triple",
    "_curation_candidates",
    "_parse_curation",
    "_parse_triples",
    "_verified_triples",
    "build_item_text",
    "build_scholar_triples_from_item",
    "entity_suggestions",
    "extract_triples_for_item",
    "filter_active_hits",
    "flatten_keywords",
    "generate_exhibition",
    "graph_stats",
    "index_item",
    "is_scholar_source",
    "load_graph",
    "normalize_predicate",
    "parse_papers",
    "public_source_url",
    "rebuild_graph_for_item",
    "reindex_items",
    "retrieve_special",
    "scholar_profile",
    "set_exhibition_status",
    "update_exhibition",
]
