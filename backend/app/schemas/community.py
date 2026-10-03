"""兴趣图谱与社群接口模型（Tier 1.2）。"""

from pydantic import BaseModel, Field


class InterestProfileOut(BaseModel):
    user_id: int
    username: str
    display_name: str
    department: str | None = None
    major: str | None = None
    grade: str | None = None
    terms: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)


class PeerMatch(BaseModel):
    user_id: int
    display_name: str
    department: str | None = None
    major: str | None = None
    similarity: float
    shared_interests: list[str] = Field(default_factory=list)


class CommunityMemberOut(BaseModel):
    user_id: int
    display_name: str
    department: str | None = None
    affinity: float


class CommunityOut(BaseModel):
    name: str
    theme: str
    keywords: list[str] = Field(default_factory=list)
    member_count: int
    members: list[CommunityMemberOut] = Field(default_factory=list)


class GraphNode(BaseModel):
    id: str
    kind: str
    label: str
    size: int = 0
    community: str | None = None
    department: str | None = None
    degree: int | None = None


class GraphEdge(BaseModel):
    source: str
    target: str
    kind: str | None = None
    label: str | None = None
    weight: float | None = None
    item_id: int | None = None
    confidence: str | None = None
    evidence: str | None = None


class InterestGraphOut(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    communities: list[CommunityOut] = Field(default_factory=list)


class PeerMatchOut(BaseModel):
    me: InterestProfileOut
    matches: list[PeerMatch]
    communities: list[CommunityOut] = Field(default_factory=list)
    embedded: bool = Field(
        description="False when the embedding backend was unavailable and matching fell back to term overlap"
    )
