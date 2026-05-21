---
name: agent-tools
description: LangGraph ReAct Agent 代理指南，含 11 个工具注册表、记忆系统、提示词构建、图书数据源切换
---

## Agent Architecture

```
User → FastAPI → LangGraphReactExecutor → create_agent (11 tools) → LLM
         ├── AsyncSqliteSaver (checkpoints)
         ├── LibraryMemoryStore (long-term memory)
         └── SSE streaming (120s timeout)
```

## 11 Registered Tools

| Name                          | Type          | File                  |
| ----------------------------- | ------------- | --------------------- |
| `get_current_datetime`        | sync          | `utility_tools.py`    |
| `search_books`                | async         | `book_search.py`      |
| `get_book_detail`             | async         | `book_detail.py`      |
| `get_book_location`           | async         | `book_location.py`    |
| `recommend_books`             | async         | `book_recommend.py`   |
| `query_regulations`           | sync (thread) | `regulation_query.py` |
| `search_knowledge_base`       | sync (thread) | `knowledge_search.py` |
| `search_books_online`         | sync          | `online_search.py`    |
| `get_my_preferences`          | async         | `memory_tools.py`     |
| `remember_user_preference`    | async         | `memory_tools.py`     |
| `log_recommendation_feedback` | async         | `memory_tools.py`     |

## Adding a tool

1. Create `app/tools/my_tool.py` with `@tool` function (sync for CPU/Chroma, async for I/O)
2. Register in `ToolRegistry.initialize_defaults()` in `registry.py`
3. If memory-persisting → add to `MEMORY_TOOL_NAMES` in `routers/chat.py`

## Prompt System

- Base: `CHAT_SYSTEM_PROMPT` + `TOOL_GUIDANCE` in `app/prompts/chat_prompt.py`
- Personalization: `_build_user_context()` prepends reader profile on 18 Chinese keywords (推荐, 喜欢, etc.)

## Memory

- **Checkpoints**: `AsyncSqliteSaver` → `data/checkpoints.db`; switch via `CHECKPOINT_BACKEND=postgres`
- **Long-term**: `LibraryMemoryStore` (LangGraph `BaseStore`) → `user_memory_entries` table
- Namespaces: `("users", "{id}", "profile|preferences|borrowing|interests|context")`
- Feedback: `recommend_books` → `RecommendationRecord` → `log_recommendation_feedback` matches last 20 rows

## Book Data Source

- `BOOK_DATA_SOURCE=db` → SQLite; `BOOK_DATA_SOURCE=online` → OPAC via `CatalogService`
- All book tools check this env var
