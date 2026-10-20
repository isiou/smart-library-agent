"""兴趣图谱与学习社群匹配（Tier 1.2）。

输入是库里已有的三样东西：`UserPreferenceTag(tag, weight, source)`、每位读者的
借阅历史（可推出主题类目）与历史推荐关键词。本服务用现有的 `bge-m3` 嵌入把它们
变成每人的兴趣向量 —— 不新增模型、不新增向量库、不新增依赖。

数据访问是 async；`bge-m3` 嵌入本身是同步 API，已在 `asyncio.to_thread` 上执行。
`build_graph` 是 O(读者数²) 的纯 Python 余弦计算，调用方必须同样下放到线程，
不能压在事件循环上。

相似度是 1024 维向量上的普通余弦。语料只有几十位读者，手写循环比为这点计算引入
numpy/scipy 更划算。
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections import Counter
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Book,
    BorrowingRecord,
    RecommendationRecord,
    User,
    UserPreferenceTag,
)
from app.services.embedding_service import EmbeddingService


logger = logging.getLogger(__name__)

# 一个主题至少要有这么多位感兴趣的读者，才够格成为一个社群。
MIN_COMMUNITY_SIZE = 2
# 读者被算作社群成员所需的最小余弦相似度。
MIN_AFFINITY = 0.35
# 最多保留这么多个社群（按人数降序），以免图谱挤得看不清。
MAX_COMMUNITIES = 8
# 构建画像文本时每位读者取用的兴趣词上限。
MAX_TERMS_PER_USER = 12


@dataclass
class InterestProfile:
    user_id: int
    username: str
    full_name: str | None
    department: str | None
    major: str | None
    grade: str | None
    tags: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    vector: list[float] | None = None

    @property
    def display_name(self) -> str:
        return self.full_name or self.username

    @property
    def terms(self) -> list[str]:
        """有序、去重的兴趣词，标签排在借阅类目与关注词之前。"""
        seen: list[str] = []
        for term in [*self.tags, *self.categories, *self.keywords]:
            if term and term not in seen:
                seen.append(term)
        return seen[:MAX_TERMS_PER_USER]

    def profile_text(self) -> str:
        """真正送去嵌入的文本。

        带标签（'偏好:' / '借阅类目:'）而不是一串裸词，让嵌入把意图（喜欢什么）与行为
        （读了什么）分开。带上院系/专业是因为在高校图书馆里学科兴趣与两者高度相关。
        """
        parts: list[str] = []
        if self.department:
            parts.append(f"院系:{self.department}")
        if self.major:
            parts.append(f"专业:{self.major}")
        if self.tags:
            parts.append("偏好:" + " ".join(self.tags))
        if self.categories:
            parts.append("借阅类目:" + " ".join(self.categories))
        if self.keywords:
            parts.append("关注:" + " ".join(self.keywords))
        return "；".join(parts)

    def to_dict(self, *, include_vector: bool = False) -> dict:
        data = {
            "user_id": self.user_id,
            "username": self.username,
            "display_name": self.display_name,
            "department": self.department,
            "major": self.major,
            "grade": self.grade,
            "terms": self.terms,
            "tags": self.tags,
            "categories": self.categories,
            "keywords": self.keywords,
        }
        if include_vector:
            data["vector"] = self.vector
        return data


@dataclass
class Community:
    name: str
    theme: str
    keywords: list[str]
    members: list[tuple[int, float]]  # (user_id, affinity)

    def to_dict(self, profiles: dict[int, InterestProfile]) -> dict:
        return {
            "name": self.name,
            "theme": self.theme,
            "keywords": self.keywords,
            "member_count": len(self.members),
            "members": [
                {
                    "user_id": uid,
                    "display_name": (profiles[uid].display_name if uid in profiles else str(uid)),
                    "department": profiles[uid].department if uid in profiles else None,
                    "affinity": round(aff, 3),
                }
                for uid, aff in self.members
            ],
        }


def cosine(a: list[float], b: list[float]) -> float:
    """余弦相似度；任一向量退化时返回 0.0。"""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = na = nb = 0.0
    for x, y in zip(a, b, strict=True):
        dot += x * y
        na += x * x
        nb += y * y
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / math.sqrt(na * nb)


def _centroid(vectors: list[list[float]]) -> list[float] | None:
    vectors = [v for v in vectors if v]
    if not vectors:
        return None
    size = len(vectors[0])
    total = [0.0] * size
    for vec in vectors:
        if len(vec) != size:
            continue
        for i, value in enumerate(vec):
            total[i] += value
    return [value / len(vectors) for value in total]


# 画像构建


async def build_profiles(session: AsyncSession, *, embed: bool = True) -> list[InterestProfile]:
    """按标签、借阅历史与历史检索为每位读者构建兴趣画像。

    四个来源的读取都只取用到的列，借阅类目计数下推到 SQL —— 开放数据导入后
    `borrowing_records` 是数万行，逐行读进 Python 会让每一次社群查询都重演一遍
    全表搬运。
    """
    user_rows = (
        await session.execute(
            select(User.id, User.username, User.full_name, User.department, User.major, User.grade)
        )
    ).all()
    if not user_rows:
        return []

    tag_rows = (
        await session.execute(
            select(UserPreferenceTag.user_id, UserPreferenceTag.tag, UserPreferenceTag.weight)
        )
    ).all()
    category_rows = (
        await session.execute(
            select(BorrowingRecord.user_id, Book.category, func.count(BorrowingRecord.id))
            .join(Book, Book.id == BorrowingRecord.book_id)
            .where(Book.category.is_not(None), Book.category != "")
            .group_by(BorrowingRecord.user_id, Book.category)
        )
    ).all()
    rec_rows = (
        await session.execute(select(RecommendationRecord.user_id, RecommendationRecord.keywords_used))
    ).all()

    tags: dict[int, list[tuple[str, float]]] = {}
    for user_id, tag, weight in tag_rows:
        tags.setdefault(user_id, []).append((tag, float(weight or 1.0)))

    categories: dict[int, Counter] = {}
    for user_id, category, count in category_rows:
        categories.setdefault(user_id, Counter())[category] = count

    keywords: dict[int, list[str]] = {}
    for user_id, used in rec_rows:
        if isinstance(used, list):
            for item in used:
                if isinstance(item, str) and item.strip():
                    keywords.setdefault(user_id, []).append(item.strip())

    profiles: list[InterestProfile] = []
    for user_id, username, full_name, department, major, grade in user_rows:
        user_tags = sorted(tags.get(user_id, []), key=lambda kv: kv[1], reverse=True)
        user_cats = [c for c, _ in categories.get(user_id, Counter()).most_common(6)]
        # 关键词去重，并保持首次出现的顺序。
        seen: set[str] = set()
        user_kw: list[str] = []
        for kw in keywords.get(user_id, []):
            if kw not in seen:
                seen.add(kw)
                user_kw.append(kw)

        profiles.append(
            InterestProfile(
                user_id=user_id,
                username=username,
                full_name=full_name,
                department=department,
                major=major,
                grade=grade,
                tags=[t for t, _ in user_tags[:8]],
                categories=user_cats,
                keywords=user_kw[:8],
            )
        )

    if embed:
        texts = [p.profile_text() for p in profiles]
        try:
            # bge-m3 嵌入是同步的，一批可能耗时数秒，绝不能跑在事件循环上
            # （与访问 ChromaDB 同一条规则）。
            embedder = EmbeddingService.get_instance()

            def _embed() -> list[list[float]]:
                return embedder.embed_batch([t if t else "空" for t in texts])

            vectors = await asyncio.to_thread(_embed)
            for profile, vector in zip(profiles, vectors, strict=False):
                profile.vector = vector
        except Exception as exc:  # 嵌入后端不可用：降级为兴趣词重合度
            logger.warning("Interest embedding unavailable, falling back to term overlap: %s", exc)

    return profiles


# 匹配


def term_overlap(a: InterestProfile, b: InterestProfile) -> float:
    """嵌入不可用时的兜底相似度（类 Jaccard）。"""
    ta, tb = set(a.terms), set(b.terms)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def similarity(a: InterestProfile, b: InterestProfile) -> float:
    if a.vector and b.vector:
        return cosine(a.vector, b.vector)
    return term_overlap(a, b)


def match_peers(
    me: InterestProfile,
    others: list[InterestProfile],
    *,
    limit: int = 5,
) -> list[dict]:
    """学习伙伴撮合：返回与 `me` 最相似的读者，并给出理由。"""
    scored: list[tuple[float, InterestProfile]] = []
    for other in others:
        if other.user_id == me.user_id:
            continue
        score = similarity(me, other)
        if score > 0:
            scored.append((score, other))
    scored.sort(key=lambda item: item[0], reverse=True)

    out: list[dict] = []
    for score, other in scored[:limit]:
        shared = [t for t in other.terms if t in set(me.terms)]
        out.append(
            {
                "user_id": other.user_id,
                "display_name": other.display_name,
                "department": other.department,
                "major": other.major,
                "similarity": round(score, 3),
                "shared_interests": shared[:6],
            }
        )
    return out


def build_communities(
    profiles: list[InterestProfile],
    *,
    min_size: int = MIN_COMMUNITY_SIZE,
    min_affinity: float = MIN_AFFINITY,
    max_communities: int = MAX_COMMUNITIES,
) -> list[Community]:
    """把读者聚成兴趣社群。

    刻意做成可解释的聚类而不是黑箱：每个社群锚定在一个具体、叫得出名字的主题上
    （被至少 `min_size` 位读者共同拥有的标签或借阅类目），成员资格由与该主题质心的
    余弦相似度决定。社群要能对外说明依据，k-means 那种任意 k 的簇心做不到这一点。
    """
    counts: Counter = Counter()
    for profile in profiles:
        for term in profile.terms:
            counts[term] += 1

    themes = [term for term, n in counts.most_common() if n >= min_size][:max_communities]
    communities: list[Community] = []
    assigned: dict[int, set[str]] = {}

    for theme in themes:
        interested = [p for p in profiles if theme in p.terms]
        if len(interested) < min_size:
            continue
        centroid = _centroid([p.vector for p in interested if p.vector])

        members: list[tuple[int, float]] = []
        for profile in interested:
            affinity = cosine(profile.vector, centroid) if profile.vector and centroid else 0.0
            if not profile.vector:
                # 没有嵌入向量时只凭兴趣词证据接纳，并据此标记。
                affinity = 1.0 / max(len(profile.terms), 1)
            if affinity >= min_affinity:
                members.append((profile.user_id, affinity))
                assigned.setdefault(profile.user_id, set()).add(theme)

        if len(members) < min_size:
            continue

        members.sort(key=lambda kv: kv[1], reverse=True)
        co_terms = Counter()
        for profile in interested:
            for term in profile.terms:
                co_terms[term] += 1
        keywords = [t for t, _ in co_terms.most_common(6)]
        communities.append(
            Community(
                name=f"{theme}研读社",
                theme=theme,
                keywords=keywords,
                members=members,
            )
        )

    communities.sort(key=lambda c: len(c.members), reverse=True)
    return communities


def build_graph(profiles: list[InterestProfile], communities: list[Community]) -> dict:
    """前端力导向兴趣图谱所需的邻接数据。

    节点是读者与兴趣主题；边是「读者 → 有兴趣」与「读者 ↔ 读者」（相似度高于下限），
    于是图谱既看得出主题，也看得出真实的同伴连接。
    """
    member_of = {uid: community.theme for community in communities for uid, _ in community.members}
    theme_nodes: Counter = Counter()
    for profile in profiles:
        for term in profile.terms:
            theme_nodes[term] += 1

    nodes: list[dict] = []
    for profile in profiles:
        nodes.append(
            {
                "id": f"u{profile.user_id}",
                "kind": "reader",
                "label": profile.display_name,
                "department": profile.department,
                "community": member_of.get(profile.user_id),
                "size": len(profile.terms),
            }
        )
    for term, count in theme_nodes.most_common(24):
        nodes.append(
            {
                "id": f"t:{term}",
                "kind": "theme",
                "label": term,
                "size": count,
                "community": None,
            }
        )

    edges: list[dict] = []
    for profile in profiles:
        for term in profile.terms:
            if theme_nodes.get(term):
                edges.append(
                    {
                        "source": f"u{profile.user_id}",
                        "target": f"t:{term}",
                        "kind": "interest",
                    }
                )

    for i, a in enumerate(profiles):
        for b in profiles[i + 1 :]:
            score = similarity(a, b)
            if score >= 0.6:
                edges.append(
                    {
                        "source": f"u{a.user_id}",
                        "target": f"u{b.user_id}",
                        "kind": "peer",
                        "weight": round(score, 3),
                    }
                )

    return {
        "nodes": nodes,
        "edges": edges,
        "communities": [c.to_dict({p.user_id: p for p in profiles}) for c in communities],
    }
