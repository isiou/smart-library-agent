"""兴趣图谱与学习社群匹配（Tier 1.2）。

赛题方向「（四）1 AI 驱动的学习社群构建」要求：兴趣图谱与社群智能匹配、学术沙龙与
读书会的智能策划、协作学习的 AI 撮合。

The raw material was already in the database and completely unused for this purpose:
``UserPreferenceTag(tag, weight, source)``, each reader's borrowing history (which
yields subject categories) and their past recommendation keywords. This service turns
those into a per-reader interest vector with the *existing* ``bge-m3`` embedding model
— no new model, no new vector store, no new dependency.

Everything here is synchronous (it calls the embedding service, which is synchronous by
design); routers invoke it through ``asyncio.to_thread``.

Similarity is plain cosine over 1024-dim vectors. The corpus is tens of readers, so a
hand-written loop is faster than the import risk of pulling in numpy/scipy here.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections import Counter
from dataclasses import dataclass, field

from sqlalchemy import select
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

# A theme needs at least this many interested readers before it becomes a community.
MIN_COMMUNITY_SIZE = 2
# Minimum cosine similarity for a reader to be considered part of a community.
MIN_AFFINITY = 0.35
# Maximum communities kept (largest first) so the graph stays readable.
MAX_COMMUNITIES = 8
# Top interest terms per reader used to build the profile text.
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
        """Ordered, de-duplicated interest terms with tags weighted first."""
        seen: list[str] = []
        for term in [*self.tags, *self.categories, *self.keywords]:
            if term and term not in seen:
                seen.append(term)
        return seen[:MAX_TERMS_PER_USER]

    def profile_text(self) -> str:
        """The text that actually gets embedded.

        Labelled ('偏好:' / '借阅类目:') rather than a bare bag of words, so the
        embedding separates intent (what they like) from behaviour (what they read).
        Department/major are included because subject interest correlates strongly
        with them in a university library.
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
                    "display_name": profiles[uid].display_name if uid in profiles else str(uid),
                    "department": profiles[uid].department if uid in profiles else None,
                    "affinity": round(aff, 3),
                }
                for uid, aff in self.members
            ],
        }


def cosine(a: list[float], b: list[float]) -> float:
    """Cosine similarity; 0.0 when either vector is degenerate."""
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


# ============================================================
# Profile construction
# ============================================================


async def build_profiles(session: AsyncSession, *, embed: bool = True) -> list[InterestProfile]:
    """Build an interest profile per reader from tags, borrowing and past searches."""
    users = (await session.execute(select(User))).scalars().all()
    if not users:
        return []

    tag_rows = (await session.execute(select(UserPreferenceTag))).scalars().all()
    borrow_rows = (
        await session.execute(
            select(BorrowingRecord.user_id, Book.category).join(Book, Book.id == BorrowingRecord.book_id)
        )
    ).all()
    rec_rows = (
        await session.execute(select(RecommendationRecord.user_id, RecommendationRecord.keywords_used))
    ).all()

    tags: dict[int, list[tuple[str, float]]] = {}
    for row in tag_rows:
        tags.setdefault(row.user_id, []).append((row.tag, float(row.weight or 1.0)))

    categories: dict[int, Counter] = {}
    for user_id, category in borrow_rows:
        if category:
            categories.setdefault(user_id, Counter())[category] += 1

    keywords: dict[int, list[str]] = {}
    for user_id, used in rec_rows:
        if isinstance(used, list):
            for item in used:
                if isinstance(item, str) and item.strip():
                    keywords.setdefault(user_id, []).append(item.strip())

    profiles: list[InterestProfile] = []
    for user in users:
        user_tags = sorted(tags.get(user.id, []), key=lambda kv: kv[1], reverse=True)
        user_cats = [c for c, _ in categories.get(user.id, Counter()).most_common(6)]
        # De-duplicate keywords while keeping first-seen order.
        seen: set[str] = set()
        user_kw: list[str] = []
        for kw in keywords.get(user.id, []):
            if kw not in seen:
                seen.add(kw)
                user_kw.append(kw)

        profiles.append(
            InterestProfile(
                user_id=user.id,
                username=user.username,
                full_name=user.full_name,
                department=user.department,
                major=user.major,
                grade=user.grade,
                tags=[t for t, _ in user_tags[:8]],
                categories=user_cats,
                keywords=user_kw[:8],
            )
        )

    if embed:
        texts = [p.profile_text() for p in profiles]
        try:
            # bge-m3 embedding is synchronous and can take seconds per batch, so it
            # must not run on the event loop (same rule as ChromaDB access).
            embedder = EmbeddingService.get_instance()

            def _embed() -> list[list[float]]:
                return embedder.embed_batch([t if t else "空" for t in texts])

            vectors = await asyncio.to_thread(_embed)
            for profile, vector in zip(profiles, vectors, strict=False):
                profile.vector = vector
        except Exception as exc:  # embedding backend down: degrade to term overlap
            logger.warning("Interest embedding unavailable, falling back to term overlap: %s", exc)

    return profiles


# ============================================================
# Matching
# ============================================================


def term_overlap(a: InterestProfile, b: InterestProfile) -> float:
    """Jaccard-ish fallback similarity when embeddings are unavailable."""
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
    """学习伙伴撮合：readers most similar to ``me``, with the reasons why."""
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
    """Cluster readers into interest communities.

    Deliberately explainable rather than a black-box clustering: every community is
    anchored on a concrete, *nameable* theme (a tag or borrowing category shared by
    at least ``min_size`` readers), and membership is decided by cosine similarity to
    that theme's centroid. A competition demo needs to justify each group, which
    k-means with an arbitrary k cannot do.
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
                # No embedding: accept on term evidence alone, flagged as such.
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
    """Adjacency data for the frontend force-directed interest graph.

    Nodes are readers and interest themes; edges are 'reader → has interest' and
    'reader ↔ reader' (above a similarity floor) so the graph shows both the themes
    and the actual peer connections.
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
        nodes.append({"id": f"t:{term}", "kind": "theme", "label": term, "size": count, "community": None})

    edges: list[dict] = []
    for profile in profiles:
        for term in profile.terms:
            if theme_nodes.get(term):
                edges.append({"source": f"u{profile.user_id}", "target": f"t:{term}", "kind": "interest"})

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
