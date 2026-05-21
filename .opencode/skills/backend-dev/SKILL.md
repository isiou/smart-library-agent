---
name: backend-dev
description: FastAPI + LangGraph 后端开发指南，含命令、工具注册、数据库约定、服务层说明
---

## Commands

```bash
python pull_models.py   # Pull Ollama + HuggingFace models
python seed_data.py     # Initialize/populate database
python run.py           # Start dev server (127.0.0.1:8000)
ruff check .            # Lint check
```

## Adding an API endpoint

1. Add SQLAlchemy model in `app/database/models.py`
2. Create Pydantic schemas in `app/schemas/`
3. Add/modify router file in `app/routers/`
4. Register router in `app/main.py`

## Adding a LangGraph tool

1. Create file in `app/tools/` with `@tool`-decorated function
2. Use `sync` for ChromaDB ops, `async` for DB/network
3. Register in `ToolRegistry.initialize_defaults()` in `registry.py`
4. If memory-persisting, add to `MEMORY_TOOL_NAMES` in `routers/chat.py`

## Database

- All models use `back_populates` (not `backref`) — SQLAlchemy 2.0
- SQLite: `PRAGMA foreign_keys=ON` via event listener in `sqlite.py`
- ChromaDB is synchronous — wrap calls in `asyncio.to_thread()`
- ChromaDB client closing protected by `_client_lock`

## Key services

- Agent: `LangGraphReactExecutor` uses `create_agent` from `langgraph.prebuilt`
- Checkpoint: `AsyncSqliteSaver` → `data/checkpoints.db`; switchable via `CHECKPOINT_BACKEND=postgres`
- Memory: `LibraryMemoryStore` implements LangGraph `BaseStore` → `user_memory_entries` table
- SSE: `asyncio.timeout(120)` wraps `astream_events`

## Config

- All config from `os.getenv()`, optional `.env` via `python-dotenv`
- Key vars: `CHAT_MODEL`, `EMBEDDING_MODEL`, `BOOK_DATA_SOURCE` (db/online), `DATABASE_URL`
- `online` mode routes to `CatalogService` (OPAC at `CATALOG_API_BASE`)
