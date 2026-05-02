# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Backend
cd backend && ../.venv/Scripts/python.exe run.py          # Start API server (127.0.0.1:8000)
cd backend && ../.venv/Scripts/python.exe seed_data.py    # Populate DB with sample data

# Frontend
cd frontend && npm run dev      # Vite dev server (localhost:5173)
cd frontend && npm run build    # Production build

# Prerequisites
ollama pull qwen3.5:4b          # Chat model
ollama pull bge-m3              # Embedding model
```

Backend loads on first import — no separate build step. Swagger UI at `http://localhost:8000/docs`.

## Architecture

**Backend**: FastAPI → Service layer → LangGraph ReAct agent (`create_react_agent`) → Ollama LLM + 4 tools + ChromaDB RAG

**Frontend**: Vue 3 SPA — chat view uses `fetch` + `ReadableStream` for SSE streaming, other views use Axios REST

**Dual storage**: SQLite (books, locations, regulations, knowledge entries, chat history) + ChromaDB (vector embeddings for RAG across 4 collections: `knowledge_entries`, `book_info`, `regulations`, `faq`)

### Key flow: Chat with tool calling

```
POST /api/v1/chat/messages (SSE stream)
  → AgentService.run_stream()
    → create_react_agent(llm, tools, prompt).astream_events(v2)
      → LLM decides: answer directly OR call tool(s) in sequence
      → Yields: tool_call → tool_result → token → token → ... → done
  → SSE events forwarded to frontend via text/event-stream
```

### RAG flow

Document ingest (PDF/WeChat/manual) → `RecursiveCharacterTextSplitter(500/100)` → `bge-m3` embed → ChromaDB
Query → embed → ChromaDB search (top_k=5) → `bge-reranker-v2-m3` rerank → top 3 → LLM context

### SSE protocol

Events: `metadata` | `tool_call` | `tool_result` | `token` | `error` | `done`
Format: `event: <type>\ndata: <json>\n\n`

### Tool calling

Tools registered at startup via `ToolRegistry.initialize_defaults()` in `main.py` lifespan. Each tool is a `@tool`-decorated function. Tools run sync but use `asyncio.run()` internally for async DB access.

The `graph/` directory contains an earlier hand-rolled LangGraph StateGraph — it is **not used** by the chat endpoint. The active agent is `services/agent_service.py` using `create_react_agent`.

## Gotchas

- **No `.env` file** — config reads from `os.getenv()` only. Set environment variables directly.
- **`create_react_agent` parameter**: uses `prompt=` (not `state_modifier=`) in this langgraph version. The function is deprecated in favor of `create_agent` from `langchain` but still works.
- **Role mapping**: `llm_service.stream_chat()` maps `user`/`human` → HumanMessage, `assistant`/`ai` → AIMessage, `system` → SystemMessage. Both naming conventions work.
- **ChromaDB is synchronous** — keep calls off the async event loop if latency-sensitive (currently called directly in sync context within tools and RAG service).
- **Reranker is lazy-loaded** — `RerankerService.load_model()` downloads the model on first use, not at startup.
- **Frontend SSE parsing**: uses raw `fetch` with manual line-buffer parsing, not `EventSource`. The `sendMessage` function in `api/chat.js` parses SSE events from the `ReadableStream`.
