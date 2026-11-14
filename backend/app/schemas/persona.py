"""虚拟馆员人格与全生命周期的响应模型。"""

from pydantic import BaseModel, Field


class PersonaOut(BaseModel):
    """一个虚拟馆员人格的公开设定。"""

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
    """一个服务阶段的重点与工具偏好。"""

    stage: str
    label: str
    focus: list[str] = Field(default_factory=list)
    preferred_tools: list[str] = Field(default_factory=list)
    cautions: list[str] = Field(default_factory=list)


class LifecycleMeOut(BaseModel):
    """当前登录读者自己的阶段，以及推导它所用的原始字段。"""

    stage: LifecycleOut
    grade: str | None = None
    department: str | None = None
    major: str | None = None
    inferred_from: str = Field(
        description="Which input the stage was derived from: grade_year / grade_label / role / none"
    )


class PersonaListOut(BaseModel):
    """人格列表与默认人格。"""

    items: list[PersonaOut]
    default: str
