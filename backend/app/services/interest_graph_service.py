"""兴趣图谱构建与学习社群匹配"""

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

# 成为社群所需的最小感兴趣读者数
MIN_COMMUNITY_SIZE = 2
# 社群成员的最小余弦相似度
MIN_AFFINITY = 0.35
# 图谱保留的最大社群数
MAX_COMMUNITIES = 8
# 建节点的主题最低出现频次
MAX_THEME_NODES = 24
# 每位读者保留的最大相近读者数
PEER_TOP_K = 3
# 同好边的最小余弦相似度
MIN_PEER_SIMILARITY = 0.6
# 画像文本中每位读者的兴趣词上限
MAX_TERMS_PER_USER = 12
# 画像快照有效期秒数
SNAPSHOT_TTL_SECONDS = 300
# 刷新失败后的冷却秒数
SNAPSHOT_RETRY_SECONDS = 30.0

_snapshot_cache: dict | None = None
_graph_cache: dict | None = None
_snapshot_generation = 0
_snapshot_refreshing = False
_snapshot_refresh_failed_at = 0.0
_refresh_task: asyncio.Task | None = None


@dataclass
class InterestProfile:
    """读者兴趣画像与嵌入向量"""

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
        """取画像显示名

        Returns:
            文本结果
        """
        return self.full_name or self.username

    @property
    def terms(self) -> list[str]:
        """取有序去重的兴趣词

        Returns:
            处理结果
        """
        seen: list[str] = []
        for term in [*self.tags, *self.categories, *self.keywords]:
            if term and term not in seen:
                seen.append(term)
        return seen[:MAX_TERMS_PER_USER]

    def profile_text(self) -> str:
        """拼接用于嵌入的画像文本

        Returns:
            文本结果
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
        """转换为可序列化字典

        Args:
            include_vector: 布尔结果

        Returns:
            字典结果
        """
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
    """以主题锚定的兴趣社群"""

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
        """按可见性过滤成员并输出社群字典

        Args:
            profiles: 参数值
            visible_ids: 参数值
            viewer_id: 参数值
            include_affiliation: 布尔结果

        Returns:
            字典结果
        """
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
                    "department": (profile.department if profile and show_affiliation else None),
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
    """计算向量余弦相似度

    Args:
        a: 参数值
        b: 参数值

    Returns:
        浮点结果
    """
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
    """centroid信息

    Args:
        vectors: 参数值

    Returns:
        处理结果
    """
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
    """为每位读者构建兴趣画像

    Args:
        session: 会话参数
        embed: 布尔结果

    Returns:
        处理结果
    """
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
            select(
                UserPreferenceTag.user_id,
                UserPreferenceTag.tag,
                UserPreferenceTag.weight,
            )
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
        # 兴趣词去重并保持首次出现顺序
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
            # 经 run_rag 下放同步嵌入调用
            embedder = EmbeddingService.get_instance()

            def _embed() -> list[list[float]]:
                """embed信息"""
                return embedder.embed_batch([t if t else "空" for t in texts])

            vectors = await run_rag(_embed)
            for profile, vector in zip(profiles, vectors, strict=False):
                profile.vector = vector
        except Exception as exc:  # 嵌入不可用时降级为兴趣词重合度
            logger.warning("兴趣嵌入不可用，回退词项重合度：%s", exc)

    return profiles


# 匹配


def term_overlap(a: InterestProfile, b: InterestProfile) -> float:
    """基于兴趣词重合度的兜底相似度

    Args:
        a: 参数值
        b: 参数值

    Returns:
        浮点结果
    """
    ta, tb = set(a.terms), set(b.terms)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def similarity(a: InterestProfile, b: InterestProfile) -> float:
    """计算两位读者的相似度

    Args:
        a: 参数值
        b: 参数值

    Returns:
        浮点结果
    """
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
    """查找与指定读者最相近的读者

    Args:
        me: 当前读者画像
        others: 候选读者画像列表
        limit: 最多返回数量
        include_private: 是否包含 private 读者

    Returns:
        处理结果
    """
    if not me.terms:
        return []
    scored: list[tuple[float, InterestProfile]] = []
    for other in others:
        if other.user_id == me.user_id or not other.terms:
            # 无兴趣词的画像不参与撮合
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
    """将读者聚合成兴趣社群

    Args:
        profiles: 参数值
        min_size: 整数结果
        min_affinity: 浮点结果
        max_communities: 整数结果

    Returns:
        处理结果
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
                # 无嵌入向量时凭兴趣词证据接纳成员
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
    """构建兴趣图谱邻接数据

    Args:
        profiles: 参数值
        communities: 参数值

    Returns:
        字典结果
    """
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

    # 按分数贪心连边并限制节点度数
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
    """清空画像快照与图谱缓存"""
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
    """后台重建画像快照"""
    global _snapshot_cache, _snapshot_refreshing, _snapshot_refresh_failed_at
    try:
        # 后台任务使用独立会话
        from app.database.session import async_session

        async with async_session() as session:
            profiles = await build_profiles(session)
            communities = build_communities(profiles)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        _snapshot_refresh_failed_at = time.monotonic()
        logger.warning("兴趣快照刷新失败，保留旧快照：%s", exc)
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
    """清空刷新任务信息"""
    global _refresh_task
    if _refresh_task is task:
        _refresh_task = None


def _schedule_snapshot_refresh() -> None:
    """过期后启动后台刷新"""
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
    """带有效期与后台刷新的画像快照

    Args:
        session: 会话参数
        force: 布尔结果

    Returns:
        处理结果
    """
    global _snapshot_cache, _snapshot_generation

    now = time.monotonic()
    if not force and _snapshot_cache is not None:
        age = now - _snapshot_cache["loaded_at"]
        if age < SNAPSHOT_TTL_SECONDS:
            return _snapshot_cache["profiles"], _snapshot_cache["communities"]
        _schedule_snapshot_refresh()
        return _snapshot_cache["profiles"], _snapshot_cache["communities"]

    if force:
        # 强制重算时使在途刷新结果失效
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
    """复用快照重算图谱关系

    Args:
        session: 会话参数

    Returns:
        处理结果
    """
    global _graph_cache
    profiles, communities = await load_snapshot(session)
    if _graph_cache is not None and _graph_cache["snapshot"] is _snapshot_cache:
        return profiles, communities, _graph_cache["graph"]
    graph = await asyncio.to_thread(build_graph, profiles, communities)
    _graph_cache = {"snapshot": _snapshot_cache, "graph": graph}
    return profiles, communities, graph
