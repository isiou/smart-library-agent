"""兴趣图谱与学习社群匹配（Tier 1.2）。

输入是库里已有的三样东西：`UserPreferenceTag(tag, weight, source)`、每位读者的
借阅历史（可推出主题类目）与历史推荐关键词。本服务用现有的 `bge-m3` 嵌入把它们
变成每人的兴趣向量 —— 不新增模型、不新增向量库、不新增依赖。

数据访问是 async；`bge-m3` 嵌入本身是同步 API，必须经 `run_rag` 的专用线程池执行。
`build_graph` 是 O(读者数²) 的纯 Python 余弦计算，调用方必须同样下放到线程，
不能压在事件循环上。

相似度是 1024 维向量上的普通余弦。语料只有几十位读者，手写循环比为这点计算引入
numpy/scipy 更划算。
"""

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
# 每位读者最多保留这么多个相近读者。63 位读者两两组合有 1953 对，
# 阈值 0.6 几乎筛不掉人 —— 不设上限就是一张完全图，任何力导向布局都会糊成一团。
PEER_TOP_K = 3
# 同好边的最低余弦相似度。
MIN_PEER_SIMILARITY = 0.6
# 构建画像文本时每位读者取用的兴趣词上限。
MAX_TERMS_PER_USER = 12
# 兴趣画像与社群是派生数据，构建一次要嵌入全部读者（实测约 0.8 秒）。
# 页面每次打开都会请求两次，没有快照缓存时等于把同一份嵌入算两遍。
# 5 分钟内复用同一份快照；过期后先返回旧快照并在后台刷新，避免每 5 分钟
# 让第一个打开页面的读者承担一次完整重算。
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

    def to_dict(
        self,
        profiles: dict[int, InterestProfile],
        *,
        visible_ids: set[int] | None = None,
        viewer_id: int | None = None,
        include_affiliation: bool = True,
    ) -> dict:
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
    """按标签、借阅历史与历史检索为每位读者构建兴趣画像。

    四个来源的读取都只取用到的列，借阅类目计数下推到 SQL —— 开放数据导入后
    `borrowing_records` 是数万行，逐行读进 Python 会让每一次社群查询都重演一遍
    全表搬运。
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
            # bge-m3 嵌入是同步的，一批可能耗时数秒，绝不能跑在事件循环上
            # （与访问 ChromaDB 同一条规则）。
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
    """学习伙伴撮合：返回与 `me` 最相似的读者，并给出理由。

    没有兴趣证据的读者不参与撮合：空画像的嵌入向量来自空文本，和其它读者的
    余弦相似度仍可能很高，直接用会给出「无共同标签却 74% 相似」的假推荐。
    `private` 用户默认不参与他人撮合；管理员可用 `include_private=True` 审查全量。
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
    """前端兴趣分析所需的邻接数据。

    节点是读者与高频兴趣主题；边是「读者 → 有兴趣」与「读者 ↔ 读者」（相似度高于
    下限，且每人最多保留 `PEER_TOP_K` 条）。同好边必须限流：读者只有几十人时，
    阈值 0.6 往往留下接近完全图的边集，力导向布局必然糊成一团。主题只给
    `MAX_THEME_NODES` 个建节点，兴趣边也只许指向这些节点，避免出现指向不存在节点的悬空边。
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

    # 先算全部达标分数，再按分数从高到低做全局贪心：只有两端都还没满 K 条时才连边。
    # 不能只让每人主动挑 K 个 —— 合并后同一个人可能被别人选中很多次，度数照样失控。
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
    """带 TTL 的画像与社群快照。

    缓存已过期时先返回旧快照并触发后台刷新；没有缓存或显式 force 时才在
    当前请求里同步构建。无锁：冷缓存下两个并发请求最多各算一次，结果一致；
    加锁会让原语绑定到首个使用它的事件循环，而测试与脚本会在不同 loop 里
    调用，反而引入 RuntimeError。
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
