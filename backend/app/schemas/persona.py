"""虚拟馆员与生命周期响应模型"""

from pydantic import BaseModel, Field


class PersonaOut(BaseModel):
    """虚拟馆员人格设定"""

    key: str
    name: str
    tagline: str
    scenarios: list[str] = Field(default_factory=list)
    identity: str
    tone: str
    style_rules: list[str] = Field(default_factory=list)
    avatar: str
    greeting: str
    modalities: list[str] = Field(default_factory=list)


class LifecycleOut(BaseModel):
    """服务阶段重点与工具偏好"""

    stage: str
    label: str
    focus: list[str] = Field(default_factory=list)
    preferred_tools: list[str] = Field(default_factory=list)
    cautions: list[str] = Field(default_factory=list)


class LifecycleMeOut(BaseModel):
    """读者当前阶段与推导字段"""

    stage: LifecycleOut
    grade: str | None = None
    department: str | None = None
    major: str | None = None
    inferred_from: str = Field(
        description="服务阶段的推导来源：grade_year / grade_label / role / none"
    )


class PersonaListOut(BaseModel):
    """人格列表与默认人格"""

    items: list[PersonaOut]
    default: str
