# AGENTS.md

This file provides guidance to Codex (Codex.ai/code) when working with code in this repository.

## Commands

```bash
# Backend
cd backend && ../.venv/Scripts/python.exe run.py          # Start API server (127.0.0.1:8000)
cd backend && ../.venv/Scripts/python.exe seed_data.py    # Populate DB with sample data

# Frontend
cd frontend && npm run dev      # Vite dev server (localhost:5173)
cd frontend && npm run build    # Production build
cd frontend && npm run format   # Format with Prettier

# Deployment (see DEPLOY.md for full guide)
.\deploy.ps1 -Mode prod         # Windows production deploy
bash deploy.sh prod             # Linux production deploy

# Prerequisites
ollama pull qwen3.5:4b          # Chat model
ollama pull bge-m3              # Embedding model
```

Backend loads on first import — no separate build step. Swagger UI at `http://localhost:8000/docs`.

## Architecture

**Backend**: FastAPI → Service layer → LangGraph ReAct agent (`create_agent` from `langchain.agents`) → Ollama/DeepSeek LLM + 11 tools + ChromaDB RAG

**Frontend**: Vue 3 SPA + Pinia + Vue Router — chat view uses `fetch` + `ReadableStream` for SSE streaming, other views use Axios REST

**Dual storage**: SQLite (11 tables: users, locations, books, regulations, knowledge_entries, chat_sessions, chat_messages, borrowing_records, user_preference_tags, recommendation_records, user_memory_entries) + ChromaDB (4 collections: `knowledge_entries`, `book_info`, `regulations`, `faq`)

**Database URL configurable**: Set `DATABASE_URL` env var to switch to PostgreSQL (`postgresql+asyncpg://...`) or MySQL (`mysql+aiomysql://...`). Default: `sqlite+aiosqlite:///{SQLITE_DB_PATH}`.

### Auth & Roles

- JWT (HS256) + bcrypt. Token expires in 7 days.
- `get_current_user` — FastAPI dependency, validates JWT, returns `User` ORM.
- `get_optional_user` — Like `get_current_user` but returns `None` for unauthenticated guests.
- `require_admin` — FastAPI dependency, checks `user.role == "admin"`, returns 403 otherwise.
- Frontend: token in localStorage, axios interceptor injects `Authorization` header, 401 silently skipped for guest routes.
- Guest mode: unauthenticated users can browse books, regulations, and chat (without persistence).

**Permission matrix**:
| Endpoint group | Auth required | Admin required |
|---|---|---|
| Health, Root | No | No |
| Auth login | No | No |
| Books, Regulations (GET/search) | Optional (guest OK) | No |
| Books, Regulations (POST/PUT/DELETE) | Yes | Yes |
| Chat, Memory | Optional (guest OK, no persistence) | No |
| Borrowing (GET my) | Yes | No |
| Knowledge (GET) | Yes | No |
| Knowledge (CUD + upload/import/reindex) | Yes | Yes |
| Admin (all) | Yes | Yes |

### Key flow: Chat with tool calling

```
POST /api/v1/chat/messages (SSE stream)
  → AgentService.run_stream()
    → LangGraphReactExecutor.run_stream()
      → System prompt built with CHAT_SYSTEM_PROMPT + user profile + long-term memory (LibraryMemoryStore)
      → create_agent(llm, tools, system_prompt=..., checkpointer=AsyncSqliteSaver, store=LibraryMemoryStore)
        .astream_events(version="v2"), wrapped with asyncio.timeout(120)
      → LLM decides: answer directly OR call tool(s) in sequence
      → Yields: metadata → tool_call → tool_result → token → token → ... → done
  → SSE events forwarded to frontend via text/event-stream
  → Default: keep_context=False preserves history within session
  → After stream: memory tool results persisted to SQLite (skipped for guests)
```

### Long-term Memory

```
Short-term (per-session)                    Long-term (persistent, cross-session)
┌──────────────────────────┐                ┌──────────────────────────────┐
│ AsyncSqliteSaver         │                │ LibraryMemoryStore (SQLite)  │
│ (thread_id = session_id) │                │ Namespaces:                  │
│ - Conversation state     │                │   users/{id}/preferences     │
│ - Persisted to disk      │                │   users/{id}/profile         │
│ - Survives server restart│                │   users/{id}/borrowing       │
│ - Cleared at end of each │                │   users/{id}/interests       │
│   conversation turn      │                │   users/{id}/context         │
└──────────────────────────┘                └──────────────────────────────┘
```

### Agent Executor abstraction

```
AgentExecutor (ABC)
  ├── LangGraphReactExecutor (create_agent + AsyncSqliteSaver + LibraryMemoryStore)
  └── CustomStateGraphExecutor (placeholder, NotImplemented)
```

Switch via `AgentService.set_executor_class(CustomStateGraphExecutor)`.

Checkpointer backend is configurable: set `CHECKPOINT_BACKEND=postgres` (requires `langgraph-checkpoint-postgres`). Default: `sqlite` → `AsyncSqliteSaver`.

### RAG flow

Document ingest (PDF/WeChat/manual) → `RecursiveCharacterTextSplitter(500/100)` → `bge-m3` embed → ChromaDB
Query → embed → ChromaDB search (top_k=5) → `bge-reranker-v2-m3` rerank → top 3 → LLM context

### SSE protocol

Events: `metadata` | `tool_call` | `tool_result` | `token` | `error` | `done`
Format: `event: <type>\ndata: <json>\n\n`

### Tools (11 registered)

| Tool                                                  | Description                                                 | Async |
| ----------------------------------------------------- | ----------------------------------------------------------- | ----- |
| `get_current_datetime()`                              | Get current Beijing date, time, and weekday                 | No    |
| `get_my_preferences()`                                | Read user preference tags, borrowing history, interests     | Yes   |
| `search_books(query)`                                 | Search catalog by title/author/ISBN                         | Yes   |
| `get_book_detail(title)`                              | Full book info + author's other works + same-category picks | Yes   |
| `get_book_location(title)`                            | Get physical location of a book                             | Yes   |
| `recommend_books(preferences)`                        | Recommend books by category/keyword/natural language        | Yes   |
| `search_knowledge_base(query)`                        | RAG search in knowledge base                                | No    |
| `query_regulations(query)`                            | RAG search in regulations collection                        | No    |
| `search_books_online(query)`                          | SearXNG-powered web search for books                        | No    |
| `remember_user_preference(tag, detail)`               | Record user interest in long-term memory                    | Yes   |
| `log_recommendation_feedback(book_title, interested)` | Record recommendation feedback                              | Yes   |

### Personalization flow

```
User asks "推荐本书"
  → Agent calls get_my_preferences → profile with tags + borrowing history
  → Extracts keywords → recommend_books with tailored preferences
  → User interested in a book → get_book_detail (details + author's others + similar)
  → Feedback → log_recommendation_feedback → updates preference tag weights
```

## Gotchas

- **No `.env` file** — config reads from `os.getenv()` only. Optional `.env` loading via `python-dotenv` if present at project root.
- **`create_agent`** (from `langchain.agents`) is used, not `create_react_agent`. It accepts `system_prompt=`, `checkpointer=`, `store=` kwargs.
- **`asyncio.timeout(120)`** wraps `astream_events` — if Ollama hangs, the stream is terminated after 2 minutes.
- **Double-check locking** used in `CheckpointService.get_saver()`, `AgentService._get_executor()`, and `LangGraphReactExecutor._ensure_initialized()` to prevent concurrent init races.
- **ChromaDB is synchronous** — sync tools (`search_knowledge_base`, `query_regulations`) run in LangGraph thread pool. Never call sync ChromaDB from an `async def` tool without `asyncio.to_thread()`.
- **Reranker is lazy-loaded** — `RerankerService._ensure_model()` downloads the model on first use; uses `threading.Event` for thread-safe waiting.
- **Frontend SSE parsing**: uses raw `fetch` with manual line-buffer parsing, not `EventSource`. See `api/chat.js`.
- **AsyncSqliteSaver is persistent** — checkpoint state survives server restart. `CHECKPOINT_DB_PATH` points to `data/checkpoints.db`. Cleared at end of each conversation turn.
- **Database migration ready**: set `DATABASE_URL` to switch SQLite → PostgreSQL/MySQL. Set `CHECKPOINT_BACKEND=postgres` for checkpoint migration.
- **SQLite foreign keys**: enforced via `PRAGMA foreign_keys=ON` event listener in `sqlite.py`.
- **Login endpoint**: uses `OAuth2PasswordRequestForm` (multipart/form-data), not JSON.
- **Test credentials**: only shown in dev mode (`import.meta.env.DEV`) on the login page.
- **Keep context**: schema default is `False` (fresh conversation each turn). Frontend toggle overrides this.
- **Guest mode**: unauthenticated users can browse and chat. Chat messages and preferences are not persisted for guests.
- **Login modal**: click "登录" in navbar → modal dialog → stays on current page after login.
