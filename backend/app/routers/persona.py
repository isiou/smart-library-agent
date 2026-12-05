"""虚拟馆员人格与全生命周期端点"""

from fastapi import APIRouter, Depends

from app.database.models import User
from app.prompts.persona import DEFAULT_PERSONA, list_personas
from app.schemas.persona import LifecycleMeOut, LifecycleOut, PersonaListOut
from app.services.lifecycle_service import stage_for_user
from app.utils.auth import get_optional_user


router = APIRouter(prefix="/api/v1/persona", tags=["persona"])


@router.get("", response_model=PersonaListOut)
async def personas():
    """列出可选的虚拟馆员人格

    Returns:
        处理结果
    """
    return PersonaListOut(items=list_personas(), default=DEFAULT_PERSONA)


def _inferred_from(grade: str | None, role: str | None) -> str:
    """判断服务阶段的推导来源"""
    if role in ("teacher", "admin"):
        return "role"
    raw = (grade or "").strip()
    if not raw:
        return "none"
    if any(label in raw for label in ("大一", "大二", "大三", "大四", "研", "硕士", "博士", "校友")):
        return "grade_label"
    return "grade_year"


@router.get("/lifecycle", response_model=LifecycleMeOut)
async def my_lifecycle(
    current_user: User | None = Depends(get_optional_user),
):
    """获取当前读者的服务阶段与服务重点

    Args:
        current_user: 参数值

    Returns:
        处理结果
    """
    stage = stage_for_user(current_user)
    grade = getattr(current_user, "grade", None)
    role = getattr(current_user, "role", None)
    return LifecycleMeOut(
        stage=LifecycleOut(**stage.to_dict()),
        grade=grade,
        department=getattr(current_user, "department", None),
        major=getattr(current_user, "major", None),
        inferred_from=_inferred_from(grade, role),
    )
