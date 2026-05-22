# AGENTS.md

This file provides guidance to OpenCode when working with code in this repository.

## Commands

```bash
# Backend
cd backend && ../.venv/Scripts/python.exe run.py          # Start API server (127.0.0.1:8000)
cd backend && ../.venv/Scripts/python.exe seed_data.py    # Populate DB with sample data

# Frontend
cd frontend && npm run dev      # Vite dev server (localhost:5173)
cd frontend && npm run build    # Production build
cd frontend && npm run format   # Format with Prettier
cd frontend && npm run lint     # Lint check (Vue recommended + Prettier)
cd frontend && npm run lint:fix # Auto-fix lint issues (WIP: --fix has bug on Win with ESLint 10.4)

# Deployment
docker compose up -d --build    # Docker production deploy

# Prerequisites
cd backend && python pull_models.py   # Pull all models (Ollama + HuggingFace)
```

## Architecture & Entrypoints

- **Backend**: FastAPI → Service layer → LangGraph ReAct agent (`create_agent` from `langgraph.prebuilt`) → Ollama/DeepSeek LLM + 11 tools + ChromaDB RAG.
- **Frontend**: Vue 3 SPA + Pinia + Vue Router. Chat view uses raw `fetch` + `ReadableStream` for SSE streaming; other views use Axios REST.
- **Dual storage**: SQLite (relational data) + ChromaDB (vectors for `knowledge_entries`, `book_info`, `regulations`, `faq`).
- **Memory Checkpoints**: AsyncSqliteSaver persists conversational state to disk (survives server restart, cleared at end of conversation turn). Configurable via `CHECKPOINT_BACKEND=postgres`.
- **RAG flow**: Document ingest → `RecursiveCharacterTextSplitter(500/100)` → `bge-m3` embed → ChromaDB. Query → embed → ChromaDB search (top_k=10) → `bge-reranker-v2-m3` rerank → top 5 → LLM context.

## Permissions & Auth

- **Guest Mode**: Unauthenticated users can view books, regulations, and chat (messages/preferences not persisted). Endpoints supporting this use the `get_optional_user` FastAPI dependency.
- **Login Protocol**: The login endpoint uses `OAuth2PasswordRequestForm` (multipart/form-data), **not** JSON.
- **Admin**: The `require_admin` dependency ensures `user.role == "admin"`.

## Tooling & Agent Workflow

- **Tool Definitions**: Found in `backend/app/tools/`. If adding new memory-persisting tools, you must update the hardcoded `MEMORY_TOOL_NAMES` constant in `chat.py`.
- **Recommendation Loop**: User requests first trigger `recommend_books` (extracting keywords). User feedback triggers `log_recommendation_feedback`, matching `book_title` against the last 20 rows of `RecommendationRecord`.
- **Prompt Construction**: The system prompt includes `CHAT_SYSTEM_PROMPT + TOOL_GUIDANCE` and is prefixed with a reader-profile block if the user is logged in.

## Technical Gotchas

- **Config**: No `.env` file used by default; config reads from `os.getenv()`. Optional `.env` works if `python-dotenv` is installed at the project root.
- **ChromaDB**: Synchronous only. `init_chromadb()` and sync tools (`search_knowledge_base`, `query_regulations`) must run in `asyncio.to_thread()` or the LangGraph thread pool to avoid blocking the event loop. ChromaDB client closing is protected by `_client_lock`.
- **Database & ORM**:
  - SQLite foreign keys are strictly enforced via a `PRAGMA foreign_keys=ON` event listener in `sqlite.py`.
  - All SQLAlchemy `relationship()` calls use explicit `back_populates` instead of `backref` (SQLAlchemy 2.0 style).
  - Use `RAGService.delete_entry_vectors()` instead of the deprecated `delete_from_collection`.
- **Book Data Source**: `BOOK_DATA_SOURCE` env var switches between `db` (SQLite) and `online` (OPAC API). All book-related tools check this and route to `CatalogService` for `online` mode.
- **Frontend SSE**: Uses raw `fetch` with manual line-buffer parsing, not standard `EventSource`. Uses an `AbortController` per message to handle cancellations.
- **Concurrency**: Double-check locking is used in `CheckpointService.get_saver()`, `AgentService._get_executor()`, and `LangGraphReactExecutor._ensure_initialized()` to prevent init races.
- **Model Loading**: Reranker is lazy-loaded on first use (`RerankerService._ensure_model()`) using `threading.Event` for thread-safe waiting. DeepSeek client is a module-level singleton.
- **Streaming Safety**: `asyncio.timeout(120)` wraps `astream_events` to forcefully terminate streams if Ollama hangs.
