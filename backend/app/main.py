from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.database.chroma import init_chromadb
from app.database.sqlite import close_database, init_database
from app.routers import admin, books, chat, health, knowledge, regulations

@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_database()
    init_chromadb()
    from app.services.reranker_service import RerankerService
    from app.tools.registry import ToolRegistry

    ToolRegistry.initialize_defaults()
    # Pre-load reranker model (runs in thread so startup isn't blocked)
    import threading

    threading.Thread(target=RerankerService._ensure_model, daemon=True).start()
    yield
    await close_database()


app = FastAPI(title="AI Library System", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(chat.router)
app.include_router(knowledge.router)
app.include_router(books.router)
app.include_router(regulations.router)
app.include_router(admin.router)


@app.get("/")
async def root():
    return {"service": "AI Library System", "version": "0.1.0"}
