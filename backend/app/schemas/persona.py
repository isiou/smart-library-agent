"""虚拟馆员人格与全生命周期接口模型（Tier 1.3 / 1.4）。"""

from pydantic import BaseModel, Field


class PersonaOut(BaseModel):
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
    stage: str
    label: str
    focus: list[str] = Field(default_factory=list)
    preferred_tools: list[str] = Field(default_factory=list)
    cautions: list[str] = Field(default_factory=list)


class LifecycleMeOut(BaseModel):
    """The signed-in reader's own stage plus the raw fields it was derived from."""

    stage: LifecycleOut
    grade: str | None = None
    department: str | None = None
    major: str | None = None
    inferred_from: str = Field(
        description="Which input the stage was derived from: grade_year / grade_label / role / none"
    )


class PersonaListOut(BaseModel):
    items: list[PersonaOut]
    default: str
