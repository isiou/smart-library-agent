# AI Library Intelligent System (ai-library-ollama)

## Project Overview

This is an AI-powered comprehensive library intelligent platform based on local large models. It integrates intelligent Q&A, RAG (Retrieval-Augmented Generation) knowledge retrieval, Tool Calling, book search, regulation search, and knowledge base management.

**Core Architecture & Technologies:**

- **Dialogue Model:** `qwen3.5:4b` (running locally via Ollama); DeepSeek API available for document refinement
- **Vectorization Model:** `bge-m3` (BAAI multilingual embedding model)
- **Reranker Model:** `bge-reranker-v2-m3` (BAAI cross-encoder, lazy-loaded with thread-safe waiting)
- **Backend:** Python (FastAPI + Uvicorn) with asynchronous support.
- **LLM Orchestration:** LangChain + LangGraph (ReAct Agent via `create_agent`)
- **Databases:**
  - Vector DB: ChromaDB (embedded persistence, 4 collections)
  - Relational DB: SQLite + SQLAlchemy async (11 tables); PostgreSQL/MySQL ready via `DATABASE_URL`
  - Checkpoint DB: AsyncSqliteSaver (persistent); PostgreSQL reserved via `CHECKPOINT_BACKEND`
- **Frontend:** Vue 3 + Vite + Pinia + Vue Router

## Building and Running

### Prerequisites

- Python 3.12+ (or 3.14+ as mentioned in README)
- Node.js 18+
- [Ollama](https://ollama.com) installed and running locally.

### 1. Pull Required Models

```bash
ollama pull qwen3.5:4b
ollama pull bge-m3
```

_(The reranker model `bge-reranker-v2-m3` will download automatically from HuggingFace on first start.)_

### 2. Install Dependencies

**Backend:**
Use the project's virtual environment:

```bash
# Windows
.venv\Scripts\pip.exe install -r backend\requirements.txt
```

**Frontend:**

```bash
cd frontend
npm install
```

### 3. Initialize Data (Optional)

```bash
cd backend
..\.venv\Scripts\python.exe seed_data.py
```

### 4. Start Services

**Backend Server:**

```bash
cd backend
..\.venv\Scripts\python.exe run.py
```

_API runs at `http://127.0.0.1:8000` (Swagger docs at `/docs`)_

**Frontend Development Server:**

```bash
cd frontend
npm run dev
```

_App runs at `http://localhost:5173`_

## Development Conventions

- **Backend Formatting & Linting:** The backend uses `ruff` for linting and formatting. It targets Python 3.12+ with a line length of 110. Configuration is in `backend/pyproject.toml`.
- **Frontend Formatting:** The frontend uses `prettier`. You can run `npm run format` or `npm run format:check` to manage code style.
- **API Protocol:** The backend REST API uses a `/api/v1` prefix. The chat interface (`POST /api/v1/chat/messages`) uses Server-Sent Events (SSE) `text/event-stream` for token-by-token streaming, tool call updates, and metadata.
- **Project Structure:**
  - `backend/app/`: Contains all FastAPI application logic, including models, routers, services, tools, and utils.
  - `frontend/src/`: Contains Vue components, views, pinia stores, and API integration logic.
- **Agent Workflow:** The system uses LangGraph ReAct Agent. Ensure that any new tools added to the LLM are registered properly in `backend/app/tools/`.
