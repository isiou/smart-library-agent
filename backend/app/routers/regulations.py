from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Regulation
from app.database.sqlite import get_session
from app.schemas.regulation import RegulationResponse, RegulationSearchResult

router = APIRouter(prefix="/api/v1/regulations", tags=["regulations"])


@router.get("/search", response_model=RegulationSearchResult)
async def search_regulations(
    q: str = Query(default=""),
    category: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
):
    query = select(Regulation)
    count_query = select(func.count(Regulation.id))

    if q:
        filter_expr = or_(
            Regulation.title.like(f"%{q}%"),
            Regulation.content.like(f"%{q}%"),
        )
        query = query.where(filter_expr)
        count_query = count_query.where(filter_expr)
    if category:
        query = query.where(Regulation.category == category)
        count_query = count_query.where(Regulation.category == category)

    total_result = await session.execute(count_query)
    total = total_result.scalar()

    query = query.order_by(Regulation.title).offset((page - 1) * size).limit(size)
    result = await session.execute(query)
    regulations = result.scalars().all()

    return RegulationSearchResult(
        items=[RegulationResponse.model_validate(r) for r in regulations],
        total=total,
    )


@router.get("/{regulation_id}", response_model=RegulationResponse)
async def get_regulation(regulation_id: int, session: AsyncSession = Depends(get_session)):
    result = await session.execute(select(Regulation).where(Regulation.id == regulation_id))
    regulation = result.scalar_one_or_none()
    if not regulation:
        raise HTTPException(status_code=404, detail="Regulation not found")
    return RegulationResponse.model_validate(regulation)
