"""兴趣图谱与学习社群的响应模型。"""

from pydantic import BaseModel, Field


class InterestProfileOut(BaseModel):
    """一位读者的兴趣画像。"""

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
    """一位兴趣相近的读者。"""

    user_id: int
    display_name: str
    department: str | None = None
    major: str | None = None
    similarity: float
    shared_interests: list[str] = Field(default_factory=list)


class CommunityMemberOut(BaseModel):
    """社群里的一位成员。"""

    user_id: int
    display_name: str
    department: str | None = None
    affinity: float


class CommunityOut(BaseModel):
    """一个学习社群。"""

    name: str
    theme: str
    keywords: list[str] = Field(default_factory=list)
    member_count: int
    members: list[CommunityMemberOut] = Field(default_factory=list)


class GraphNode(BaseModel):
    """图谱中的一个节点。"""

    id: str
    kind: str
    label: str
    size: int = 0
    community: str | None = None
    department: str | None = None
    degree: int | None = None


class GraphEdge(BaseModel):
    """图谱中的一条边。"""

    source: str
    target: str
    kind: str | None = None
    label: str | None = None
    weight: float | None = None
    item_id: int | None = None
    confidence: str | None = None
    evidence: str | None = None


class InterestGraphOut(BaseModel):
    """兴趣图谱的节点、边与社群。"""

    nodes: list[GraphNode]
    edges: list[GraphEdge]
    communities: list[CommunityOut] = Field(default_factory=list)


class PeerMatchOut(BaseModel):
    """学习伙伴撮合结果。"""

    me: InterestProfileOut
    matches: list[PeerMatch]
    communities: list[CommunityOut] = Field(default_factory=list)
    embedded: bool = Field(
        description="False when the embedding backend was unavailable and matching fell back to term overlap"
    )
