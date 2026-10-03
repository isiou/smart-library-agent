"""虚拟馆员人格与全生命周期接口（Tier 1.3 / 1.4）。

赛题方向「（二）2 智能参考咨询与智慧馆员」要求方案包含虚拟馆员形象、人格设定、
多模态交互方式与服务场景规划——本模块把这些作为**可查询的数据**暴露出来，
使前端能渲染人格选择器与服务场景说明，而不是把它们埋在提示词里。
"""

from fastapi import APIRouter, Depends

from app.database.models import User
from app.prompts.persona import DEFAULT_PERSONA, list_personas
from app.schemas.persona import LifecycleMeOut, LifecycleOut, PersonaListOut
from app.services.lifecycle_service import infer_stage, stage_for_user
from app.utils.auth import get_optional_user


router = APIRouter(prefix="/api/v1/persona", tags=["persona"])


@router.get("", response_model=PersonaListOut)
async def personas():
    """可选的虚拟馆员人格列表（含形象、场景与多模态能力声明）。

    公开接口：登录前也应能看到有哪些馆员人格。
    """
    return PersonaListOut(items=list_personas(), default=DEFAULT_PERSONA)


def _inferred_from(grade: str | None, role: str | None) -> str:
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
    """当前读者的服务阶段与服务重点。

    ``inferred_from`` 说明阶段是从哪个字段推导的——让读者和评审都能判断
    推导是否合理（例如 ``grade`` 为空时是 ``none``）。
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


@router.get("/lifecycle/stages", response_model=list[LifecycleOut])
async def all_stages():
    """全部阶段定义——用于说明「全生命周期服务」覆盖了哪些阶段。"""
    from app.services.lifecycle_service import STAGES

    return [LifecycleOut(**stage.to_dict()) for stage in STAGES.values()]


@router.get("/lifecycle/preview", response_model=LifecycleOut)
async def preview_stage(
    grade: str = "",
    role: str = "student",
):
    """按给定的 grade/role 预览阶段推导结果（便于录入数据时校验格式）。"""
    return LifecycleOut(**infer_stage(grade or None, role).to_dict())
