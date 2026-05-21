---
name: rag-pipeline
description: RAG 检索增强生成管线指南，含 ChromaDB 集合、文档嵌入、重排序、分块策略
---

## Pipeline

```
Document → RecursiveCharacterTextSplitter(500/100) → bge-m3 embed → ChromaDB
Query    → bge-m3 embed → ChromaDB search (top_k=10) → reranker (top 5) → LLM
```

## ChromaDB Collections

| Collection          | Contents                       |
| ------------------- | ------------------------------ |
| `knowledge_entries` | FAQ, procedures, service info  |
| `book_info`         | Book metadata                  |
| `regulations`       | Library rules, policies, fines |
| `faq`               | Frequently asked questions     |

## Conventions

- ChromaDB is **synchronous** — use `asyncio.to_thread()` or LangGraph thread pool
- Client closing protected by `_client_lock` in `app/database/chroma.py`
- Use `RAGService.delete_entry_vectors()` (not deprecated `delete_from_collection`)
- Reranker is lazy-loaded via `threading.Event` for thread safety

## Adding content

- `POST /api/v1/knowledge` → creates + auto-vectorizes
- `POST /api/v1/knowledge/upload-pdf` → PDF → text → optionally DeepSeek refine → chunk → embed
- `POST /api/v1/knowledge/import-wechat` → crawl URL → same pipeline
- `POST /api/v1/knowledge/{id}/reindex` or `reindex-all` for rebuilding vectors

## Text splitting

- Default chunk: 500 chars, 100 overlap
- `RecursiveCharacterTextSplitter` with Chinese-aware separators in `app/utils/chunker.py`
- Docs > 60000 chars use DeepSeek AI refinement

## RAG tools

| Tool                    | Description                |
| ----------------------- | -------------------------- |
| `search_knowledge_base` | RAG on `knowledge_entries` |
| `query_regulations`     | RAG on `regulations`       |
