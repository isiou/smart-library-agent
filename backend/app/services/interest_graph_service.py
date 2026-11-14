"""兴趣图谱与学习社群匹配。"""

from __future__ import annotations

import asyncio
import logging
import math
import time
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
from app.utils.executors import run_rag


logger = logging.getLogger(__name__)

# 一个主题至少要有这么多位感兴趣的读者，才够格成为一个社群。
MIN_COMMUNITY_SIZE = 2
# 读者被算作社群成员所需的最小余弦相似度。
MIN_AFFINITY = 0.35
# 最多保留这么多个社群（按人数降序），以免图谱挤得看不清。
MAX_COMMUNITIES = 8
# 图谱只给出现频次最高的主题建节点；其余长尾词不画，避免读者被拉成一圈散点。
MAX_THEME_NODES = 24
# 每位读者最多保留的相近读者数，防止同好边退化成完全图。
PEER_TOP_K = 3
# 同好边的最低余弦相似度。
MIN_PEER_SIMILARITY = 0.6
# 构建画像文本时每位读者取用的兴趣词上限。
MAX_TERMS_PER_USER = 12
# 快照 TTL：过期后先返回旧快照并后台刷新，避免请求承担完整重算。
SNAPSHOT_TTL_SECONDS = 300
# 后台刷新失败后的冷却时间，避免 Ollama 挂住时每个请求都再排一次刷新。
SNAPSHOT_RETRY_SECONDS = 30.0

_snapshot_cache: dict | None = None
_graph_cache: dict | None = None
_snapshot_generation = 0
_snapshot_refreshing = False
_snapshot_refresh_failed_at = 0.0
_refresh_task: asyncio.Task | None = None


@dataclass
class InterestProfile:
    """一位读者的兴趣画像与嵌入向量。"""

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
    profile_visibility: str = "peers"
    show_affiliation: bool = False

    @property
    def display_name(self) -> str:
        """显示名，优先真实姓名。"""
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
        """拼出送去嵌入的画像文本，意图与行为带标签区分。"""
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
        """转成可序列化字典。"""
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
    """一个以主题锚定的兴趣社群。"""

    name: str
    theme: str
    keywords: list[str]
    members: list[tuple[int, float]]  # (user_id, affinity)

    def to_dict(
        self,
        profiles: dict[int, InterestProfile],
        *,
        visible_ids: set[int] | None = None,
        viewer_id: int | None = None,
        include_affiliation: bool = True,
    ) -> dict:
        """按可见性过滤成员后输出社群字典。"""
        members = []
        for uid, aff in self.members:
            if visible_ids is not None and uid not in visible_ids:
                continue
            profile = profiles.get(uid)
            show_affiliation = (
                include_affiliation or uid == viewer_id or bool(profile and profile.show_affiliation)
            )
            members.append(
                {
                    "user_id": uid,
                    "display_name": profile.display_name if profile else str(uid),
                    "department": profile.department if profile and show_affiliation else None,
                    "affinity": round(aff, 3),
                }
            )
        return {
            "name": self.name,
            "theme": self.theme,
            "keywords": self.keywords,
            "member_count": len(members),
            "members": members,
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
    """按标签、借阅历史与历史检索为每位读者构建兴趣画像。"""
    user_rows = (
        await session.execute(
            select(
                User.id,
                User.username,
                User.full_name,
                User.department,
                User.major,
                User.grade,
                User.profile_visibility,
                User.show_affiliation,
            )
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
    for (
        user_id,
        username,
        full_name,
        department,
        major,
        grade,
        profile_visibility,
        show_affiliation,
    ) in user_rows:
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
                profile_visibility=profile_visibility or "peers",
                show_affiliation=bool(show_affiliation),
            )
        )

    if embed:
        texts = [p.profile_text() for p in profiles]
        try:
            # bge-m3 嵌入是同步的，必须经 run_rag 下放，不能跑在事件循环上。
            embedder = EmbeddingService.get_instance()

            def _embed() -> list[list[float]]:
                return embedder.embed_batch([t if t else "空" for t in texts])

            vectors = await run_rag(_embed)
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
    """优先用向量余弦，无向量时退回兴趣词重合度。"""
    if a.vector and b.vector:
        return cosine(a.vector, b.vector)
    return term_overlap(a, b)


def match_peers(
    me: InterestProfile,
    others: list[InterestProfile],
    *,
    limit: int = 5,
    include_private: bool = False,
) -> list[dict]:
    """学习伙伴撮合：返回与 `me` 最相似的读者，空画像不参与。

    Args:
        me: 当前读者画像。
        others: 候选读者画像列表。
        limit: 最多返回的相近读者数。
        include_private: 管理员审查全量时包含 private 读者。
    """
    if not me.terms:
        return []
    scored: list[tuple[float, InterestProfile]] = []
    for other in others:
        if other.user_id == me.user_id or not other.terms:
            # 空画像的向量来自空文本，余弦仍可能很高；没有兴趣词就不参与撮合。
            continue
        if other.profile_visibility == "private" and not include_private:
            continue
        score = similarity(me, other)
        if score > 0:
            scored.append((score, other))
    scored.sort(key=lambda item: item[0], reverse=True)

    out: list[dict] = []
    for score, other in scored[:limit]:
        shared = [t for t in other.terms if t in set(me.terms)]
        show_affiliation = include_private or other.show_affiliation
        out.append(
            {
                "user_id": other.user_id,
                "display_name": other.display_name,
                "department": other.department if show_affiliation else None,
                "major": other.major if show_affiliation else None,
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
    """把读者聚成可解释的兴趣社群：锚定共同主题，按与质心的余弦相似度接纳成员。"""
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
    """构建前端兴趣分析的邻接数据：读者与主题节点、兴趣边与限流的同好边。"""
    member_of = {uid: community.theme for community in communities for uid, _ in community.members}
    theme_counts: Counter = Counter()
    for profile in profiles:
        for term in profile.terms:
            theme_counts[term] += 1

    theme_names = [term for term, _ in theme_counts.most_common(MAX_THEME_NODES)]
    theme_set = set(theme_names)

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
    for term in theme_names:
        nodes.append(
            {
                "id": f"t:{term}",
                "kind": "theme",
                "label": term,
                "size": theme_counts[term],
                "community": None,
            }
        )

    edges: list[dict] = []
    seen_interest: set[tuple[str, str]] = set()
    for profile in profiles:
        for term in profile.terms:
            if term not in theme_set:
                continue
            source, target = f"u{profile.user_id}", f"t:{term}"
            if (source, target) in seen_interest:
                continue
            seen_interest.add((source, target))
            edges.append({"source": source, "target": target, "kind": "interest"})

    # 按分数全局贪心连边，两端都未满 PEER_TOP_K 才保留，防止度数失控。
    scores: dict[tuple[int, int], float] = {}
    for i, a in enumerate(profiles):
        if not a.terms:
            continue
        for b in profiles[i + 1 :]:
            if not b.terms:
                continue
            score = similarity(a, b)
            if score < MIN_PEER_SIMILARITY:
                continue
            pair = (min(a.user_id, b.user_id), max(a.user_id, b.user_id))
            scores[pair] = score

    degree: Counter = Counter()
    kept: list[tuple[int, int, float]] = []
    for (a_id, b_id), score in sorted(scores.items(), key=lambda item: (-item[1], item[0])):
        if degree[a_id] >= PEER_TOP_K or degree[b_id] >= PEER_TOP_K:
            continue
        kept.append((a_id, b_id, score))
        degree[a_id] += 1
        degree[b_id] += 1
    for a_id, b_id, score in kept:
        edges.append(
            {
                "source": f"u{a_id}",
                "target": f"u{b_id}",
                "kind": "peer",
                "weight": round(score, 3),
            }
        )

    return {
        "nodes": nodes,
        "edges": edges,
        "communities": [c.to_dict({p.user_id: p for p in profiles}) for c in communities],
    }


# 缓存


def reset_cache() -> None:
    """清空画像快照与图谱缓存。显式重新聚类和测试隔离使用。"""
    global _snapshot_cache, _graph_cache, _snapshot_generation
    global _snapshot_refreshing, _snapshot_refresh_failed_at, _refresh_task
    _snapshot_generation += 1
    if _refresh_task is not None and not _refresh_task.done():
        _refresh_task.cancel()
    _refresh_task = None
    _snapshot_refreshing = False
    _snapshot_refresh_failed_at = 0.0
    _snapshot_cache = None
    _graph_cache = None


async def _refresh_snapshot(version: int) -> None:
    """后台重建快照；版本变了就丢弃结果，避免覆盖刚完成的强制重算。"""
    global _snapshot_cache, _snapshot_refreshing, _snapshot_refresh_failed_at
    try:
        # 不能复用请求的 session：请求结束后它会被关闭。
        from app.database.session import async_session

        async with async_session() as session:
            profiles = await build_profiles(session)
            communities = build_communities(profiles)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        _snapshot_refresh_failed_at = time.monotonic()
        logger.warning("Interest snapshot refresh failed; keeping stale snapshot: %s", exc)
    else:
        if version == _snapshot_generation:
            _snapshot_cache = {
                "loaded_at": time.monotonic(),
                "profiles": profiles,
                "communities": communities,
            }
            _snapshot_refresh_failed_at = 0.0
    finally:
        _snapshot_refreshing = False


def _clear_refresh_task(task: asyncio.Task) -> None:
    global _refresh_task
    if _refresh_task is task:
        _refresh_task = None


def _schedule_snapshot_refresh() -> None:
    """过期后启动一次后台刷新；不阻塞当前请求。"""
    global _snapshot_refreshing, _refresh_task
    if _snapshot_refreshing:
        return
    if time.monotonic() - _snapshot_refresh_failed_at < SNAPSHOT_RETRY_SECONDS:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    _snapshot_refreshing = True
    task = loop.create_task(_refresh_snapshot(_snapshot_generation))
    _refresh_task = task
    task.add_done_callback(_clear_refresh_task)


async def load_snapshot(
    session: AsyncSession, *, force: bool = False
) -> tuple[list[InterestProfile], list[Community]]:
    """带 TTL 的画像与社群快照，过期先返回旧值并后台刷新，force 时同步重建。"""
    global _snapshot_cache, _snapshot_generation

    now = time.monotonic()
    if not force and _snapshot_cache is not None:
        age = now - _snapshot_cache["loaded_at"]
        if age < SNAPSHOT_TTL_SECONDS:
            return _snapshot_cache["profiles"], _snapshot_cache["communities"]
        _schedule_snapshot_refresh()
        return _snapshot_cache["profiles"], _snapshot_cache["communities"]

    if force:
        # 让正在进行的后台刷新结果失效，避免它稍后覆盖这次强制重算。
        _snapshot_generation += 1
        if _refresh_task is not None and not _refresh_task.done():
            _refresh_task.cancel()
    else:
        _snapshot_generation += 1

    profiles = await build_profiles(session)
    communities = build_communities(profiles)
    _snapshot_cache = {
        "loaded_at": time.monotonic(),
        "profiles": profiles,
        "communities": communities,
    }
    return profiles, communities


async def load_graph_snapshot(
    session: AsyncSession,
) -> tuple[list[InterestProfile], list[Community], dict]:
    """图谱与画像共用同一份快照；快照变了才重算 O(n²) 的关系图。"""
    global _graph_cache
    profiles, communities = await load_snapshot(session)
    if _graph_cache is not None and _graph_cache["snapshot"] is _snapshot_cache:
        return profiles, communities, _graph_cache["graph"]
    graph = await asyncio.to_thread(build_graph, profiles, communities)
    _graph_cache = {"snapshot": _snapshot_cache, "graph": graph}
    return profiles, communities, graph
