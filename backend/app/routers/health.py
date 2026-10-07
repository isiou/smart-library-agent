"""健康检查端点。"""

from fastapi import APIRouter


router = APIRouter(tags=["health"])


@router.get("/api/v1/health")
async def health_check():
    return {
        "status": "ok",
        "service": "AI Library System",
        "version": "0.1.0",
    }
