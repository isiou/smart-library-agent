from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Book, ChatSession, KnowledgeEntry, Regulation
from app.database.sqlite import get_session

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


@router.get("/stats")
async def get_stats(session: AsyncSession = Depends(get_session)):
    total_books = (await session.execute(select(func.count(Book.id)))).scalar()
    total_regulations = (await session.execute(select(func.count(Regulation.id)))).scalar()
    total_knowledge = (await session.execute(select(func.count(KnowledgeEntry.id)))).scalar()
    total_sessions = (await session.execute(select(func.count(ChatSession.id)))).scalar()

    return {
        "total_books": total_books or 0,
        "total_regulations": total_regulations or 0,
        "total_knowledge": total_knowledge or 0,
        "total_sessions": total_sessions or 0,
    }
