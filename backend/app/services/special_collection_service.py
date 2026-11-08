"""特藏数字人文（Tier 2.5）：特藏语义检索、知识图谱抽取与 AI 辅助虚拟策展。

三条贯穿全模块的约束：

  - 特藏存在独立的表和独立的 Chroma collection（`special_collections`）里，
    检索因此被限定在特藏范围内，通用 FAQ 文本不会稀释特藏查询。
  - 知识图谱以三元组关系化存储，每条边带 `source_span` 以便溯源到原文；这也让编造
    出来的关系无处藏身。不引入图数据库：语料规模小、SQLite 已是唯一数据库、前端只
    需要邻接表，多一个运维依赖没有任何收益。
  - 刻意保持同步阻塞（嵌入 + LLM），调用方用 `run_rag` / `run_llm` 专用线程池
    下放，不能压在事件循环上。
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from dataclasses import dataclass

from sqlalchemy import Text, cast, delete, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Exhibition,
    ExhibitionStop,
    KnowledgeEntityAlias,
    KnowledgeTriple,
    SpecialCollectionItem,
)
from app.prompts.special_prompt import CURATION_SYSTEM, build_triple_system
from app.services.document_service import generate_text
from app.services.graph_alignment import EntityResolver, canonical_kind, normalize_entity_name
from app.services.rag_service import RAGService
from app.utils.executors import run_llm, run_rag
from app.utils.json_extract import extract_json_array, extract_json_object
from app.utils.sql import escape_like


logger = logging.getLogger(__name__)

SPECIAL_COLLECTION_CHROMA = "special_collections"
# 批量索引时 body 的截断长度。学人记录的 content 是完整论文列表
# （中位 7,067 字符、最长 26,387），整篇嵌入实测仅 ~1 条/秒。
# 截断后仍保留研究方向的可检索性，成本降至数分之一。
BULK_EMBED_MAX_CONTENT = 2000


# 特藏类型
TYPE_MINNAN = "minnan"  # 闽南地方文献
TYPE_HONGSHU = "hongshu"  # 红树学人档案
TYPE_LANGUAGE = "language"  # 语言文化资料
TYPE_OTHER = "other"

COLLECTION_TYPES = {
    TYPE_MINNAN: "闽南地方文献",
    TYPE_HONGSHU: "红树学人档案",
    TYPE_LANGUAGE: "语言文化资料",
    TYPE_OTHER: "其他特藏",
}

# 学人档案的导入幂等键。`hongshu` 是特藏类目，不等于「正文是论文列表」：
# 人工整理的红树人物条目也属这一类，却是一篇连贯的文章。页面与档案端点只应把
# 这个前缀的条目当作学人档案，否则文章段落会被当成论文，年份分布也随之失真。
SCHOLAR_SOURCE_PREFIX = "libdata:scholar:"


def is_scholar_source(source_url: str | None) -> bool:
    """来源是否为开放数据导入的学人档案。"""
    return (source_url or "").startswith(SCHOLAR_SOURCE_PREFIX)


def public_source_url(value: str | None) -> str | None:
    """把内部来源标记还原成可公开访问的链接。"""
    text = str(value or "").strip()
    if text.startswith("demo:wikidata:"):
        qid = text.rsplit(":", 1)[-1]
        return f"https://www.wikidata.org/wiki/{qid}" if qid else None
    if text.startswith(("http://", "https://")):
        return text
    return None


ENTITY_TYPES = ("person", "place", "org", "work", "event", "time", "concept")

# 开放数据的 `doc_types` 是文献类型，不是主题词。把它们放进关键词云，
# 前十个会有八个是 Article / Review，用户无法据此聚焦任何主题。
_GENERIC_KEYWORDS = {
    "article",
    "review",
    "proceedings paper",
    "editorial material",
    "letter",
    "meeting abstract",
    "article in press",
    "article; early access",
    "journal article (ja)",
    "conference article (ca)",
    "review article",
    "early access",
    "unknown",
    # Wikidata 的 P31 类型标签：它们是「这是什么」，不是主题词。
    "文化遺產",
    "文化遗产",
    "人類",
    "人类",
    "区（市辖区）",
    "文物保护单位",
    "地级市",
    "大城市",
    "国家5a级旅游景区",
    "教育机构",
    "教育機構",
    "島嶼",
    "岛屿",
    "大學",
    "大学",
    "博物館",
    "博物馆",
    "佛寺",
    "港口",
    "鐵路車站",
    "铁路车站",
    "高等教育机构",
    "高等教育機構",
    "音乐类型",
    "歌劇體裁",
    "歌剧体裁",
    "電影",
    "电影",
    "组织",
    "機構",
    "机构",
    "地点",
    "人物",
}


@dataclass
class Triple:
    subject: str
    predicate: str
    object: str
    subject_type: str = "concept"
    object_type: str = "concept"
    confidence: str = "medium"
    source_span: str = ""


# 索引


def build_item_text(item: SpecialCollectionItem, *, max_content_chars: int | None = None) -> str:
    """特藏条目送去嵌入的文本。

    元数据前置而不是后置，让嵌入向量由著录字段主导：查询「红树学人 手稿」应当
    命中著录数据，即使正文字面从未出现这些词。

    `max_content_chars` 截断正文。批量索引路径会用到它：导入的学人记录 `content`
    是该学者的完整论文列表，整篇嵌入实测只有 ~1 条/秒（10,417 条约需 2.8 小时）。
    截到前两千字符仍能保住主题匹配 —— 学者依然能按研究方向被检索到 —— 成本降到零头。
    """
    parts = [f"题名：{item.title}"]
    if item.creator:
        parts.append(f"责任者：{item.creator}")
    if item.era:
        parts.append(f"年代：{item.era}")
    if item.carrier:
        parts.append(f"载体：{item.carrier}")
    label = COLLECTION_TYPES.get(item.collection_type or TYPE_OTHER, "特藏")
    parts.append(f"特藏类别：{label}")
    if item.description:
        parts.append(f"提要：{item.description}")
    if item.content:
        content = item.content
        if max_content_chars is not None and len(content) > max_content_chars:
            content = content[:max_content_chars]
        parts.append(f"正文：{content}")
    return "\n".join(parts)


def index_item(item: SpecialCollectionItem, *, chunked: bool | None = None) -> int:
    """（重新）索引单个特藏条目，返回写入的向量数。

    粒度按 `collection_type` 决定（显式传 `chunked` 可覆盖）：

      - `hongshu`（学人档案）：单向量 + 正文截断。检索的对象是学者而不是单篇论文，
        逐篇查询已由知识图谱结构化承担；`content` 是完整论文列表，分块会让每条记录炸出
        几十个向量 —— 10,417 位学者变成约 667,000 个向量，既慢到无法通过 Ollama 嵌入，
        也正是它把向量库写坏的：一次大批量 upsert 打进新建集合，就让 metadata segment
        与 vector segment 失去同步，整个集合不可读。
      - 其余类型：分块 + 不截断。地方文献之类的长文需要尾部也能被检索到。
    """
    if chunked is None:
        chunked = item.collection_type != TYPE_HONGSHU
    return RAGService.replace_entry_vectors(
        entry_id=item.id,
        content=build_item_text(item, max_content_chars=None if chunked else BULK_EMBED_MAX_CONTENT),
        title=item.title,
        category=item.collection_type or TYPE_OTHER,
        source="special_collection",
        collection_name=SPECIAL_COLLECTION_CHROMA,
        chunked=chunked,
    )


async def reindex_items(
    session: AsyncSession,
    *,
    limit: int | None = None,
    force: bool = False,
    include_archived: bool = False,
    batch_size: int = 200,
    progress=None,
) -> dict:
    """批量建立特藏条目的向量索引。

    默认只处理公开可见的活跃条目。归档条目（清理后保留的行）的向量仍留在
    Chroma 供回滚使用，但重建它们只是重复计算：当前库里 10,287 条归档占全部
    10,497 条的 98%，把它们一起重做会让一次按钮操作从几十秒变成约 25 分钟。
    只有“重建全部”先清空集合时，才需要 include_archived=True 把归档向量补回。

    导入只写 SQLite 行，条目落地时 `is_vectorized=False`，索引必须由这里显式建立
    （不要靠重跑导入代替：那会重新解析 9 MB 表格，只为再生成一遍本来就正确的行）。

    `index_item` 走 `RAGService.replace_entry_vectors`，它在删除旧向量之前先算
    嵌入，所以嵌入失败不会让条目从检索里消失。

    ChromaDB 与嵌入调用都是同步的，所以每条都在工作线程里跑 —— 在这里阻塞事件循环会
    拖住所有其他请求。

    批量重建沿用 `index_item` 的类型粒度：学人取单向量 + 截断（避开把向量库写坏），
    其余类型取分块 + 不截断（长文尾部也能被检索到）。不要对所有条目一律 `chunked=False`。
    """
    from sqlalchemy import select as _select

    id_stmt = _select(SpecialCollectionItem.id).order_by(SpecialCollectionItem.id)
    if not include_archived:
        id_stmt = id_stmt.where(
            or_(
                SpecialCollectionItem.status.is_(None),
                SpecialCollectionItem.status != ARCHIVED_STATUS,
            )
        )
    if not force:
        id_stmt = id_stmt.where(SpecialCollectionItem.is_vectorized.is_not(True))
    if limit:
        id_stmt = id_stmt.limit(limit)

    # 只先取 id，再按批取整行。直接 select(SpecialCollectionItem) 会把 1 万条
    # 学人档案的正文（实测约 17 MB）与归档副本一次性读进内存；分页后峰值只与
    # batch_size 有关。
    item_ids = list((await session.execute(id_stmt)).scalars().all())
    total = len(item_ids)
    stats = {"total": total, "indexed": 0, "skipped": 0, "errors": 0, "vectors": 0}

    if not total:
        return stats

    for batch_start in range(0, total, batch_size):
        batch_ids = item_ids[batch_start : batch_start + batch_size]
        batch_items = (
            (
                await session.execute(
                    _select(SpecialCollectionItem).where(SpecialCollectionItem.id.in_(batch_ids))
                )
            )
            .scalars()
            .all()
        )
        # 结束批量读取的读事务；否则本批所有嵌入都跨在同一快照上。
        await session.commit()
        for item in batch_items:
            if session.in_transaction():
                await session.commit()
            done = stats["indexed"] + stats["skipped"] + stats["errors"] + 1
            try:
                written = await run_rag(index_item, item)
            except Exception as exc:
                # 单条出错不能中断上万行的重建。
                logger.warning("reindex failed for item %s: %s", item.id, exc)
                stats["errors"] += 1
            else:
                if written > 0:
                    item.is_vectorized = True
                    stats["indexed"] += 1
                    stats["vectors"] += written
                else:
                    item.is_vectorized = False
                    stats["skipped"] += 1

            if progress is not None:
                progress(done, total)

        await session.commit()

    return stats


def retrieve_special(
    query: str,
    *,
    top_k: int = 5,
    collection_type: str | None = None,
) -> list[dict]:
    """只在特藏范围内做语义检索。

    向量库访问经 `RAGService.query_collection`，相关度换算在那里 ——
    换算错一次的表现是界面上出现负数「相似度」，而不报错。

    这里只能看到 Chroma 的状态，看不到 SQLite 的 `status` / `is_vectorized`。
    调用方必须用 `filter_active_hits()` 再过滤一次：归档条目与内容已变更但尚未
    重建索引的条目，其旧向量仍会留在集合里。
    """
    from app.services.rag_service import RAGService

    where = {"category": collection_type} if collection_type in COLLECTION_TYPES else None
    # 分块条目可能让同一个 item 出现多次；先多取一些，再按 item 去重。
    raw_hits = RAGService.query_collection(
        SPECIAL_COLLECTION_CHROMA,
        query,
        min(max(top_k * 2, top_k), 50),
        where=where,
    )
    best: dict[str, dict] = {}
    for position, (doc, meta, score) in enumerate(raw_hits):
        raw_id = meta.get("entry_id")
        item_id = "" if raw_id is None else str(raw_id)
        # 0 是合法 id，不能用 `or ""` 把它当成缺失；缺 id 的行仍保留，
        # 但要给一个只用于本次去重的键（路由/工具会把它过滤掉）。
        dedupe_key = item_id or f"__missing_{position}"
        hit = {
            "item_id": item_id,
            "title": meta.get("title") or "",
            "collection_type": COLLECTION_TYPES.get(
                meta.get("category", TYPE_OTHER), meta.get("category", "")
            ),
            "snippet": (doc or "")[:300],
            "score": score,
        }
        previous = best.get(dedupe_key)
        if previous is None or (score or 0) > (previous.get("score") or 0):
            best[dedupe_key] = hit
    return sorted(best.values(), key=lambda hit: hit.get("score") or 0, reverse=True)[:top_k]


def _coerce_item_id(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


async def filter_active_hits(session: AsyncSession, hits: list[dict]) -> list[dict]:
    """筛掉 archived、缺失于 SQLite、以及尚未重建索引的向量命中。

    Chroma 的 `entry_id` 是字符串；SQLite 的 `id` 是整型。直接用 `in` 比较会
    全部落空 —— 这正是 `/semantic` 曾经恒返回 0 条的原因。
    """
    ids = {item_id for hit in hits if (item_id := _coerce_item_id(hit.get("item_id")))}
    if not ids:
        return []
    active = set(
        (
            await session.execute(
                select(SpecialCollectionItem.id).where(
                    SpecialCollectionItem.id.in_(ids),
                    SpecialCollectionItem.is_vectorized.is_(True),
                    or_(
                        SpecialCollectionItem.status.is_(None),
                        SpecialCollectionItem.status != ARCHIVED_STATUS,
                    ),
                )
            )
        )
        .scalars()
        .all()
    )
    return [
        hit
        for hit in hits
        if (item_id := _coerce_item_id(hit.get("item_id"))) is not None and item_id in active
    ]


# 知识图谱：抽取

# 谓词归一化表。
# 没有它，LLM 抽取会产生一堆近义谓词（发表于 15、著有 11、年代为 11、收录于 7、
# 发表期刊为 3、特藏类别为 1、发表论文于 1、发表年份 1），而确定性生成的谓词是规范的
# （发表 116,844、发表日期 116,841、刊载于 116,840、任职于 50,892）。
# 结果是图谱筛选下拉框出现 8 个其实是同一类关系的选项。
# 归一化只作用于 LLM 抽取路径（`_parse_triples`）。开放数据导入的三元组由
# `lib_data_service.build_triples()` 确定性生成，本来就是规范的，不必也不应改写 ——
# 改写会让 40 万条已入库数据与文档里的数字对不上。
PREDICATE_ALIASES = {
    # 发表 / 刊载
    "发表于": "发表",
    "发表论文于": "发表",
    "发表期刊为": "刊载于",
    "刊载": "刊载于",
    "刊登于": "刊载于",
    "发表在": "刊载于",
    # 任职
    "任职": "任职于",
    "就职于": "任职于",
    "工作于": "任职于",
    "供职于": "任职于",
    # 著作
    "著作有": "著有",
    "撰写": "著有",
    "编著": "著有",
    # 时间
    "发表年份": "发表日期",
    "年份为": "发表日期",
    "年代": "年代为",
    # 收录
    "收录": "收录于",
    "收入": "收录于",
    # 类别
    "类别为": "特藏类别为",
    "属于": "特藏类别为",
}


def normalize_predicate(predicate: str) -> str:
    """把自由填写的谓词映射到规范词表。

    只作用于 LLM 抽取路径；为什么不动确定性导入的三元组，见 `PREDICATE_ALIASES`。
    """
    text = (predicate or "").strip()
    if not text:
        return ""
    if text in PREDICATE_ALIASES:
        return PREDICATE_ALIASES[text]
    # 去掉「为」「是」等尾部衬词后再查一次：「年份为」→「年份」。
    stripped = text.rstrip("为的是")
    return PREDICATE_ALIASES.get(stripped, text)


def _parse_triples(raw: str) -> list[Triple] | None:
    """解析模型的 JSON，容忍代码围栏与多余散文。

    返回 None 表示「模型输出无法解析」，与合法的空数组严格区分：前者必须保留旧三元组，
    后者才表示本轮确实没有关系。
    """
    try:
        data = extract_json_array(raw or "")
    except ValueError:
        return None

    out: list[Triple] = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        subject = str(entry.get("subject") or "").strip()
        # 必须在空值检查之前归一化：别名可能映射成 ""，那属于畸形输入。
        predicate = normalize_predicate(str(entry.get("predicate") or ""))
        obj = str(entry.get("object") or "").strip()
        if not (subject and predicate and obj):
            continue
        if len(subject) > 200 or len(predicate) > 80 or len(obj) > 200:
            continue
        st = canonical_kind(entry.get("subject_type"))
        ot = canonical_kind(entry.get("object_type"))
        out.append(
            Triple(
                subject=subject,
                predicate=predicate,
                object=obj,
                subject_type=st,
                object_type=ot,
                confidence=str(entry.get("confidence") or "medium").strip().lower()[:10],
                source_span=str(entry.get("evidence") or "").strip()[:1000],
            )
        )
    return out


def _normalize_evidence(text: str) -> str:
    return "".join(str(text or "").split())


def _verified_triples(triples: list[Triple], body: str) -> list[Triple]:
    """只保留依据能逐字在原文中找到的边。

    这是溯源底线：模型可以编造一句看似合理的 evidence，图谱界面却会把它当成
    「原文依据」。做空白归一化是为了容忍硬换行，不放过整段臆造。
    """
    normalized_body = _normalize_evidence(body)
    verified: list[Triple] = []
    for triple in triples:
        evidence = _normalize_evidence(triple.source_span)
        if not evidence:
            logger.warning("Dropped triple without evidence: %s %s", triple.subject, triple.predicate)
            continue
        if evidence not in normalized_body:
            logger.warning("Dropped triple with non-verbatim evidence: %s", evidence[:80])
            continue
        verified.append(triple)
    return verified


def extract_triples_for_item(item: SpecialCollectionItem, *, provider: str = "") -> list[Triple] | None:
    """对单个条目做关系抽取（同步阻塞）；解析失败返回 None。"""
    body = build_item_text(item)
    if len(body.strip()) < 20:
        return []
    raw = generate_text(build_triple_system(ENTITY_TYPES), body, provider=provider, temperature=0.1)
    parsed = _parse_triples(raw)
    if parsed is None:
        return None
    return _verified_triples(parsed, body)


def _item_institutions(item: SpecialCollectionItem) -> list[str]:
    keywords = item.keywords
    if isinstance(keywords, str):
        try:
            keywords = json.loads(keywords)
        except (TypeError, ValueError):
            return []
    if not isinstance(keywords, dict):
        return []
    values = keywords.get("institutions") or []
    if not isinstance(values, list):
        return []
    return [str(value).strip() for value in values if str(value).strip()]


def build_scholar_triples_from_item(item: SpecialCollectionItem) -> list[Triple]:
    """按学人档案的结构化字段确定性重建关系，不调用模型。

    学人档案的正文是 `题名 | 期刊 | 年份`，机构在 `keywords["institutions"]` 里。
    对它调用 LLM 会把 `发表/刊载于/发表日期/任职于` 改写成 `著有/收录于`，
    并丢掉没有在正文里逐字出现的机构关系 —— 这正是重抽后学人档案变空的原因。
    """
    creator = (item.creator or item.title or "").strip()
    if not creator:
        return []
    triples: list[Triple] = []
    seen: set[tuple[str, str, str]] = set()

    def add(subject: str, predicate: str, obj: str, st: str, ot: str, evidence: str) -> None:
        key = (subject, predicate, obj)
        if not subject or not obj or key in seen:
            return
        seen.add(key)
        triples.append(
            Triple(
                subject=subject,
                predicate=predicate,
                object=obj,
                subject_type=st,
                object_type=ot,
                confidence="high",
                source_span=evidence,
            )
        )

    for institution in _item_institutions(item):
        add(creator, "任职于", institution, "person", "org", f"作者单位字段 → {institution}")
    for paper in parse_papers(item.content):
        title = paper["title"]
        if not title:
            continue
        add(creator, "发表", title, "person", "work", f"论文题名：{title}")
        if paper["venue"]:
            add(title, "刊载于", paper["venue"], "work", "work", f"期刊名称字段 → {paper['venue']}")
        if paper["year"]:
            add(title, "发表日期", paper["year"], "work", "time", f"发表日期字段 → {paper['year']}")
    return triples


async def rebuild_graph_for_item(
    session: AsyncSession,
    item: SpecialCollectionItem,
    *,
    provider: str = "",
) -> int:
    """替换某条目的三元组，返回入库条数。

    替换而不是追加：重跑抽取若只追加，会不断堆积近重复边，图谱逐渐偏离原文。
    导入的学人档案走确定性规则，不调用模型；模型解析失败时保留旧三元组。
    """
    if is_scholar_source(item.source_url):
        triples = build_scholar_triples_from_item(item)
    else:
        triples = await run_llm(extract_triples_for_item, item, provider=provider, timeout=120)
        if triples is None:
            raise ValueError("模型输出无法解析，已保留原有关系。")

    try:
        await session.execute(delete(KnowledgeTriple).where(KnowledgeTriple.item_id == item.id))
        for triple in triples:
            session.add(
                KnowledgeTriple(
                    item_id=item.id,
                    subject=triple.subject,
                    predicate=triple.predicate,
                    object=triple.object,
                    subject_type=triple.subject_type,
                    object_type=triple.object_type,
                    confidence=triple.confidence,
                    source_span=triple.source_span,
                )
            )
        await session.commit()
    except Exception:
        # 删除与写入必须一起回滚；否则模型解析成功但入库失败时旧图谱被清空。
        await session.rollback()
        raise
    logger.info("Item %s: %d triples", item.id, len(triples))
    return len(triples)


ARCHIVED_STATUS = "archived"

_KIND_RANK = {
    "person": 6,
    "org": 5,
    "work": 4,
    "event": 3,
    "place": 2,
    "time": 1,
    "keyword": 1,
    "concept": 0,
}

_CONFIDENCE_RANK = {"high": 3, "medium": 2, "low": 1}

# 策展输入是中文主题，而学人档案的论文题名/期刊是英文。没有这层对照，
# 「红树林修复」在 `content LIKE '%红树林修复%'` 上一条也命中不了。
CURATION_TERM_ALIASES = {
    "红树林": "mangrove",
    "红树": "mangrove",
    "海岸": "coastal",
    "湿地": "wetland",
    "海洋": "marine",
    "生态": "ecolog",
    "河口": "estuar",
    "潮间带": "intertidal",
    "渔业": "fisher",
    "水产": "aquacultur",
    "蓝碳": "blue carbon",
}


def flatten_keywords(value) -> list[str]:
    """把条目的两种关键词形状摊平成字符串列表。

    手工录入是 `["厦门","闽南"]`，开放数据导入是
    `{"journals": [...], "institutions": [...], "paper_count": 18}`。
    后者只取可读字符串，`paper_count` / `source` 这类元数据不是关键词。
    """
    out: list[str] = []

    def walk(node) -> None:
        if isinstance(node, str):
            word = node.strip()
            # 原生 SQL 取出的 JSON 列是字符串（SQLAlchemy 的 JSON 类型才会解码）。
            # 不先解析，关键词云会显示成 `["\\u9648\\u5609\\u5e9a"]` 这种原始载荷。
            if word.startswith(("[", "{")):
                try:
                    walk(json.loads(word))
                    return
                except (ValueError, TypeError):
                    pass
            if word and len(word) <= 80 and not word.isdigit():
                out.append(word)
        elif isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            for key, item in node.items():
                if str(key) in {"paper_count", "source"}:
                    continue
                walk(item)

    walk(value)
    # dict.fromkeys 保序去重，避免同一个词在关键词云里出现三次。
    return list(dict.fromkeys(out))


async def _load_resolver(session: AsyncSession) -> EntityResolver:
    rows = (await session.execute(select(KnowledgeEntityAlias.alias, KnowledgeEntityAlias.canonical))).all()
    return EntityResolver(dict(rows))


async def entity_suggestions(session: AsyncSession, query: str, *, limit: int = 10) -> list[dict]:
    """按关联度给出实体候选，供「聚焦某个学者 / 机构」的输入框提示。

    不能用「先读出全部实体再在 Python 里过滤」：图谱有 40 万条边、5.6 万个实体。
    这里把 `LIKE` 下推到 SQL，只取前 `limit * 3` 个候选再做别名合并。
    """
    value = (query or "").strip()
    if not value:
        return []
    pattern = f"%{escape_like(value)}%"
    active = or_(
        SpecialCollectionItem.status.is_(None),
        SpecialCollectionItem.status != ARCHIVED_STATUS,
    )
    no_self_loop = KnowledgeTriple.subject != KnowledgeTriple.object
    subject_rows = (
        await session.execute(
            select(KnowledgeTriple.subject.label("name"), func.count(KnowledgeTriple.id).label("n"))
            .join(SpecialCollectionItem, SpecialCollectionItem.id == KnowledgeTriple.item_id)
            .where(KnowledgeTriple.subject.ilike(pattern, escape="\\"), active, no_self_loop)
            .group_by(KnowledgeTriple.subject)
            .order_by(func.count(KnowledgeTriple.id).desc())
            .limit(limit * 3)
        )
    ).all()
    object_rows = (
        await session.execute(
            select(KnowledgeTriple.object.label("name"), func.count(KnowledgeTriple.id).label("n"))
            .join(SpecialCollectionItem, SpecialCollectionItem.id == KnowledgeTriple.item_id)
            .where(KnowledgeTriple.object.ilike(pattern, escape="\\"), active, no_self_loop)
            .group_by(KnowledgeTriple.object)
            .order_by(func.count(KnowledgeTriple.id).desc())
            .limit(limit * 3)
        )
    ).all()

    resolver = await _load_resolver(session)
    counts: dict[str, int] = {}
    display: dict[str, str] = {}
    for name, count in [*subject_rows, *object_rows]:
        canonical = resolver.canonical(name)
        counts[canonical] = counts.get(canonical, 0) + int(count or 0)
        display.setdefault(canonical, resolver.display(name))

    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[: limit * 3]
    return [{"name": display[name], "count": count} for name, count in ordered[:limit]]


async def _resolve_subject(session: AsyncSession, resolver: EntityResolver, subject: str) -> tuple[str, bool]:
    """把用户输入解析到库里的实体名。

    先精确匹配（含简繁/敬称变体）；精确匹配不到时退回 LIKE 候选里关联度最高的
    那个，并标记 `fuzzy=True`。用户输入「厦门大」时不应得到一张空白图 ——
    旧实现按 `==` 过滤，输入不完整就静默返回空集。
    """
    variants = resolver.variants(subject)
    if not variants:
        return subject, False
    matched = (
        await session.execute(
            select(func.count(KnowledgeTriple.id))
            .join(SpecialCollectionItem, SpecialCollectionItem.id == KnowledgeTriple.item_id)
            .where(
                or_(
                    SpecialCollectionItem.status.is_(None),
                    SpecialCollectionItem.status != ARCHIVED_STATUS,
                ),
                or_(KnowledgeTriple.subject.in_(variants), KnowledgeTriple.object.in_(variants)),
                KnowledgeTriple.subject != KnowledgeTriple.object,
            )
        )
    ).scalar() or 0
    if matched:
        return resolver.display(subject), False

    candidates = await entity_suggestions(session, subject, limit=5)
    if not candidates:
        return resolver.display(subject), False
    # 输入「厦门大」时，候选里既有厦门大学也有厦门大学嘉庚学院。取最短的前缀
    # 命中：「厦门大学」是更一般的实体，也更可能是用户想看的那个。
    value = subject.strip()
    prefix_hits = [row for row in candidates if row["name"].startswith(value)]
    if prefix_hits:
        chosen = min(prefix_hits, key=lambda row: (len(row["name"]), -row["count"]))
        return chosen["name"], True
    return candidates[0]["name"], True


async def _active_entity_exists(
    session: AsyncSession,
    resolver: EntityResolver,
    name: str,
    *,
    collection_type: str | None = None,
    item_id: int | None = None,
) -> bool:
    """判断一个名字是否在当前筛选范围内的活跃三元组里作为实体出现。

    关键词与实体同名时，关键词视图只取命中资料里的三元组，边数可能只有实体的
    十分之一。用户点的是同一个词，却得到两张规模完全不同的图 —— 这里先做一次
    精确存在性检查，命中后由 `load_graph` 改走实体自我网络。类别/条目筛选必须
    一起传进来：实体只在别的类别里存在时，切过去会得到一张空图。
    """
    variants = resolver.variants(name)
    if not variants:
        return False
    conditions = [
        or_(
            SpecialCollectionItem.status.is_(None),
            SpecialCollectionItem.status != ARCHIVED_STATUS,
        ),
        or_(KnowledgeTriple.subject.in_(variants), KnowledgeTriple.object.in_(variants)),
        KnowledgeTriple.subject != KnowledgeTriple.object,
    ]
    if collection_type:
        conditions.append(SpecialCollectionItem.collection_type == collection_type)
    if item_id is not None:
        conditions.append(KnowledgeTriple.item_id == item_id)
    row = (
        await session.execute(
            select(KnowledgeTriple.id)
            .join(SpecialCollectionItem, SpecialCollectionItem.id == KnowledgeTriple.item_id)
            .where(*conditions)
            .limit(1)
        )
    ).first()
    return row is not None


async def _items_by_keyword(
    session: AsyncSession,
    keyword: str,
    *,
    collection_type: str | None = None,
    item_id: int | None = None,
) -> list[dict]:
    """关键词命中的条目。

    先按 JSON 树的文本值精确匹配（数组与 dict 两种形状都能覆盖），
    没有精确命中时退回子串匹配 —— 条目关键词常写成「校主陈嘉庚」，
    用户从词云里点「陈嘉庚」时应当仍然能命中。
    `collection_type` / `item_id` 与图谱的其它筛选保持一致；不传时扫描全部活跃条目。
    """
    value = (keyword or "").strip()
    if not value:
        return []

    scope = ""
    scope_params: dict = {}
    if collection_type:
        scope += "\n          AND sci.collection_type = :collection_type"
        scope_params["collection_type"] = collection_type
    if item_id is not None:
        scope += "\n          AND sci.id = :item_id"
        scope_params["item_id"] = item_id

    base_sql = """
        SELECT DISTINCT sci.id, sci.title, sci.creator, sci.collection_type, sci.source_url, sci.keywords
        FROM special_collection_items sci, json_tree(sci.keywords) jt
        WHERE jt.type = 'text'
          AND COALESCE(sci.status, '') != :archived
          AND {condition}{scope}
        ORDER BY sci.id
        LIMIT 200
    """
    exact = (
        await session.execute(
            text(base_sql.format(condition="lower(trim(jt.value)) = lower(:value)", scope=scope)),
            {"value": value, "archived": ARCHIVED_STATUS, **scope_params},
        )
    ).all()
    # 精确命中之后仍然要并上子串命中：条目关键词常写成「校主陈嘉庚」，
    # 只取精确命中会让「陈嘉庚」这个词孤立在一个 Wikidata 条目里，
    # 而真正有关系的「校主陈嘉庚」资料反而进不了图。
    pattern = f"%{escape_like(value)}%"
    partial = (
        await session.execute(
            text(
                base_sql.format(
                    condition="lower(trim(jt.value)) LIKE lower(:pattern) ESCAPE '\\'",
                    scope=scope,
                )
            ),
            {"pattern": pattern, "archived": ARCHIVED_STATUS, **scope_params},
        )
    ).all()

    merged: dict[int, dict] = {}
    for row in [*exact, *partial]:
        merged.setdefault(
            row[0],
            {
                "id": row[0],
                "title": row[1],
                "creator": row[2],
                "collection_type": row[3],
                "source_url": row[4],
                "keywords": flatten_keywords(row[5]),
            },
        )
    return list(merged.values())


async def _entity_kind_overrides(
    session: AsyncSession, resolver: EntityResolver, names: list[str]
) -> dict[str, str]:
    """按实体在**全部活跃资料**里出现过的类型取最具体的一个。

    单次子图可能只抽到一条 `特藏类别为` 边，而那条边的 subject_type 是脏数据
    （Wikidata 种子把所有主体都标成 place）。只按当前子图判断，陈嘉庚会在
    「关键词聚焦」里显示成地点、在「实体聚焦」里显示成人物 —— 同一个实体
    在不同查询下换颜色。这里用全部活跃资料的类型投票稳定身份，代价只有一次 IN 查询。
    归档资料的脏类型不参与投票：它们不在任何一张图里。
    """
    canonical_names = {resolver.canonical(name) for name in names if name}
    if not canonical_names:
        return {}

    variant_to_canonical: dict[str, str] = {}
    for canonical in canonical_names:
        for variant in resolver.variants(canonical):
            variant_to_canonical[variant] = canonical
    variants = list(variant_to_canonical)
    if not variants:
        return {}

    # 一次 1000 条边可能带出 2000 个名字、4000 个简繁变体；SQLite 单条语句的
    # 变量上限是 999，必须分批查。每批 400 留出余量。
    rows: list[tuple[str, str]] = []
    active = or_(
        SpecialCollectionItem.status.is_(None),
        SpecialCollectionItem.status != ARCHIVED_STATUS,
    )
    for start in range(0, len(variants), 400):
        chunk = variants[start : start + 400]
        rows.extend(
            (
                await session.execute(
                    select(KnowledgeTriple.subject, KnowledgeTriple.subject_type)
                    .join(SpecialCollectionItem, SpecialCollectionItem.id == KnowledgeTriple.item_id)
                    .where(active, KnowledgeTriple.subject.in_(chunk))
                    .distinct()
                )
            ).all()
        )
        rows.extend(
            (
                await session.execute(
                    select(KnowledgeTriple.object, KnowledgeTriple.object_type)
                    .join(SpecialCollectionItem, SpecialCollectionItem.id == KnowledgeTriple.item_id)
                    .where(active, KnowledgeTriple.object.in_(chunk))
                    .distinct()
                )
            ).all()
        )

    best: dict[str, str] = {}
    for name, kind in rows:
        canonical = variant_to_canonical.get(name)
        if not canonical:
            continue
        kind = (kind or "concept").lower()
        if _KIND_RANK.get(kind, 0) > _KIND_RANK.get(best.get(canonical, ""), -1):
            best[canonical] = kind
    return best


async def _items_mentioning(
    session: AsyncSession,
    resolver: EntityResolver,
    name: str,
    *,
    collection_type: str | None = None,
    item_id: int | None = None,
) -> list[dict]:
    """条目标题/责任者直接写着该实体，但可能还没抽到三元组。

    这些条目必须进入 focus 摘要：否则「陈嘉庚在哪些资料里出现」只剩关系表，
    而实体恰恰可能只出现在著录字段里。`collection_type` / `item_id` 与图谱筛选一致。
    """
    variants = resolver.variants(name)
    if not variants:
        return []
    conditions = [
        or_(
            SpecialCollectionItem.title.in_(variants),
            SpecialCollectionItem.creator.in_(variants),
        ),
        or_(
            SpecialCollectionItem.status.is_(None),
            SpecialCollectionItem.status != ARCHIVED_STATUS,
        ),
    ]
    if collection_type:
        conditions.append(SpecialCollectionItem.collection_type == collection_type)
    if item_id is not None:
        conditions.append(SpecialCollectionItem.id == item_id)
    rows = (
        await session.execute(
            select(
                SpecialCollectionItem.id,
                SpecialCollectionItem.title,
                SpecialCollectionItem.creator,
                SpecialCollectionItem.collection_type,
                SpecialCollectionItem.source_url,
                SpecialCollectionItem.keywords,
            ).where(*conditions)
        )
    ).all()
    return [
        {
            "id": row[0],
            "title": row[1],
            "creator": row[2],
            "collection_type": row[3],
            "source_url": row[4],
            "keywords": flatten_keywords(row[5]),
        }
        for row in rows
    ]


def _fuse_edges(
    triples,
    resolver: EntityResolver,
    kind_overrides: dict[str, str] | None = None,
) -> tuple[list[dict], list[dict]]:
    """把三元组变成对齐后的节点与融合后的边。

    关系融合：同一 (源, 谓词, 目标) 的多条边合并成一条，保留命中的条目、
    依据与次数。全球疾病负担这类论文有数百位共同作者，`论文—刊载于→LANCET`
    会重复几百次；不融合时画布上是一叠完全重合的边，筛选计数也会误导。
    """
    best_kind: dict[str, str] = dict(kind_overrides or {})
    resolved_rows: list[tuple[str, str, str, str]] = []
    for triple in triples:
        source = resolver.canonical(triple.subject)
        target = resolver.canonical(triple.object)
        if not source or not target:
            continue
        s_kind = (triple.subject_type or "concept").lower()
        o_kind = (triple.object_type or "concept").lower()
        if _KIND_RANK.get(s_kind, 0) > _KIND_RANK.get(best_kind.get(source, ""), -1):
            best_kind[source] = s_kind
        if _KIND_RANK.get(o_kind, 0) > _KIND_RANK.get(best_kind.get(target, ""), -1):
            best_kind[target] = o_kind
        resolved_rows.append((source, target, triple.predicate, triple.source_span or ""))

    edges_by_key: dict[tuple[str, str, str], dict] = {}
    for source, target, predicate, evidence in resolved_rows:
        key = (source, target, predicate)
        edge = edges_by_key.get(key)
        if edge is None:
            edge = {
                "source": f"{best_kind.get(source, 'concept')}:{source}",
                "target": f"{best_kind.get(target, 'concept')}:{target}",
                "label": predicate,
                "item_ids": [],
                "evidences": [],
                "count": 0,
                "confidence": "low",
                "_key": key,
            }
            edges_by_key[key] = edge
        elif edge["source"].split(":", 1)[0] != best_kind.get(source, "concept"):
            edge["source"] = f"{best_kind.get(source, 'concept')}:{source}"
        if edge["target"].split(":", 1)[0] != best_kind.get(target, "concept"):
            edge["target"] = f"{best_kind.get(target, 'concept')}:{target}"
        edge["count"] += 1
        if evidence and evidence not in edge["evidences"] and len(edge["evidences"]) < 5:
            edge["evidences"].append(evidence)

    # 置信度要按原始行单独累计，不能从上面那个分支里猜。
    confidence_by_key: dict[tuple[str, str, str], int] = {}
    for triple in triples:
        source = resolver.canonical(triple.subject)
        target = resolver.canonical(triple.object)
        key = (source, target, triple.predicate)
        confidence_by_key[key] = max(
            confidence_by_key.get(key, 0),
            _CONFIDENCE_RANK.get((triple.confidence or "medium").lower(), 2),
        )

    # item_ids 也按原始行累计。
    for triple in triples:
        source = resolver.canonical(triple.subject)
        target = resolver.canonical(triple.object)
        key = (source, target, triple.predicate)
        edge = edges_by_key.get(key)
        if edge is None:
            continue
        if triple.item_id is not None and triple.item_id not in edge["item_ids"]:
            edge["item_ids"].append(triple.item_id)

    edges = list(edges_by_key.values())
    for edge in edges:
        key = edge.pop("_key")
        edge["item_ids"].sort()
        edge["item_id"] = edge["item_ids"][0] if edge["item_ids"] else None
        edge["evidence"] = "\n".join(edge["evidences"])
        edge["confidence"] = {3: "high", 2: "medium", 1: "low"}.get(confidence_by_key.get(key, 2), "medium")

    degrees: Counter = Counter()
    for edge in edges:
        degrees[edge["source"]] += 1
        degrees[edge["target"]] += 1

    nodes: dict[str, dict] = {}
    for name, kind in best_kind.items():
        node_id = f"{kind}:{name}"
        nodes[node_id] = {
            "id": node_id,
            "label": name,
            "kind": kind,
            "degree": degrees.get(node_id, 0),
            "aliases": resolver.aliases_of(name),
        }
    return (
        sorted(nodes.values(), key=lambda n: n["degree"], reverse=True),
        edges,
    )


def _edge_between(edges: list[dict], source_id: str, target_id: str, label: str) -> dict | None:
    for edge in edges:
        if edge["source"] == source_id and edge["target"] == target_id and edge["label"] == label:
            return edge
    return None


def _keyword_edges(
    keyword: str,
    items: list[dict],
    nodes: dict[str, dict],
    edges: list[dict],
    resolver: EntityResolver,
    kind_overrides: dict[str, str] | None = None,
) -> str:
    """为关键词画一个星形：关键词 → 各资料的「主体实体」。

    关键词不是三元组里的实体，所以它不会从 `_fuse_edges` 里长出来。
    但「聚焦关键词后什么都没有」正是用户报告的缺陷 —— 即使一条关系都没抽到，
    也至少要看到关键词本身，以及它命中的资料主体。
    """
    keyword_name = normalize_entity_name(keyword) or str(keyword).strip()
    node_id = f"keyword:{keyword_name}"
    nodes.setdefault(
        node_id,
        {
            "id": node_id,
            # 走到这里说明图中没有同名实体；`#` 只是关键词的视觉记号。
            # 同名实体由 `load_graph` 直接复用，不会再建这个节点。
            "label": f"#{keyword_name}",
            "kind": "keyword",
            "degree": 0,
            "aliases": [],
        },
    )
    for item in items:
        creator = (item.get("creator") or "").strip()
        title = (item.get("title") or "").strip()
        if creator:
            subject_name = resolver.canonical(creator)
            subject_kind = (kind_overrides or {}).get(subject_name) or (
                "person" if item.get("collection_type") == TYPE_HONGSHU else "org"
            )
        elif title:
            subject_name = resolver.canonical(title)
            subject_kind = (kind_overrides or {}).get(subject_name, "concept")
        else:
            continue
        subject_id = f"{subject_kind}:{subject_name}"
        nodes.setdefault(
            subject_id,
            {
                "id": subject_id,
                "label": subject_name,
                "kind": subject_kind,
                "degree": 0,
                "aliases": resolver.aliases_of(subject_name),
            },
        )
        edge = _edge_between(edges, node_id, subject_id, "关联资料")
        if edge is None:
            edges.append(
                {
                    "source": node_id,
                    "target": subject_id,
                    "label": "关联资料",
                    "item_ids": [item["id"]],
                    "item_id": item["id"],
                    "evidences": [f"关键词：{keyword_name}"],
                    "evidence": f"关键词：{keyword_name}",
                    "count": 1,
                    "confidence": "high",
                }
            )
        else:
            if item["id"] not in edge["item_ids"]:
                edge["item_ids"].append(item["id"])
                edge["count"] += 1
    nodes[node_id]["degree"] = sum(
        1 for edge in edges if edge["source"] == node_id or edge["target"] == node_id
    )
    return node_id


async def _focus_summary(
    session: AsyncSession,
    resolver: EntityResolver,
    *,
    canonical: str,
    requested: str,
    node_id: str,
    items: list[dict],
    triple_count: int,
    truncated: bool,
    fuzzy: bool = False,
) -> dict:
    keyword_counts: Counter = Counter()
    category_counts: Counter = Counter()
    for item in items:
        for word in item.get("keywords") or []:
            keyword_counts[word] += 1
        category = item.get("collection_type") or TYPE_OTHER
        category_counts[category] += 1

    keyword_rows = sorted(keyword_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:24]
    return {
        "type": "keyword" if node_id.startswith("keyword:") else "entity",
        "requested": requested,
        "resolved": canonical,
        "node_id": node_id,
        "matched": bool(items) or triple_count > 0,
        "fuzzy": fuzzy,
        "triple_count": triple_count,
        "item_count": len(items),
        "truncated": truncated,
        "keywords": [{"name": name, "count": count} for name, count in keyword_rows],
        "categories": [
            {
                "type": key,
                "label": COLLECTION_TYPES.get(key, key),
                "count": count,
            }
            for key, count in sorted(category_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
        "aliases": resolver.aliases_of(canonical),
        "items": [
            {
                "id": item["id"],
                "title": item.get("title") or "",
                "creator": item.get("creator"),
                "collection_type": item.get("collection_type") or TYPE_OTHER,
                "collection_type_label": COLLECTION_TYPES.get(
                    item.get("collection_type") or TYPE_OTHER, "特藏"
                ),
                "is_scholar": is_scholar_source(item.get("source_url")),
            }
            for item in items[:20]
        ],
    }


async def load_graph(
    session: AsyncSession,
    *,
    collection_type: str | None = None,
    item_id: int | None = None,
    predicate: str | None = None,
    subject: str | None = None,
    keyword: str | None = None,
    limit: int = 300,
    fuse: bool = True,
) -> dict:
    """知识图谱可视化所需的邻接数据。

    图谱有约 403k 条边，而单次响应上限 1000（默认 300）—— 浏览器渲染不了更多，
    「全量展示」本来也读不出来。所以筛选才是功能，不是锦上添花：`predicate` 收窄到一种
    关系（发表 / 刊载于 / 任职于 …），`subject` 聚焦到一个实体的自我网络，
    `keyword` 聚焦到一个关键词命中的资料及其主体。

    关键词恰好也是活跃实体时按 `subject` 的自我网络处理（返回 `focus.type=entity`）：
    同一个词点开后若只有命中资料里的几条边，读者会以为实体关系丢了。

    实体对齐与关系融合都在这里做：名字先按简繁/敬称/别名映射到规范名，再合并
    同一 (源, 谓词, 目标) 的重复边。`focus` 把「这个实体/关键词在哪些资料里出现、
    关联了哪些关键词与类别」一并返回 —— 前端不必再拿当前画布里的节点去猜。

    回归绊线：筛选必须下推到 SQL。先把 40 万行读进 Python 再过滤，重演的就是把
    数据库锁死的那次馆藏分析事故 —— 分析期间连登录查询都失败。
    """
    resolver = await _load_resolver(session)

    focus_items: list[dict] = []
    focus_note = ""
    requested_subject = subject or ""
    fuzzy = False
    keyword_items: list[dict] = []

    if keyword:
        canonical_keyword = resolver.canonical(keyword)
        if await _active_entity_exists(
            session,
            resolver,
            canonical_keyword,
            collection_type=collection_type,
            item_id=item_id,
        ):
            # 同名关键词按实体聚焦：关键词视图只含命中资料里的三元组，
            # 同一个词点开却比实体少一个数量级。切换后 URL 由前端改成 subject。
            subject = canonical_keyword
            requested_subject = str(keyword)
            focus_note = "关键词对应已有实体，已显示该实体的完整关系"
            keyword = None
        else:
            keyword_items = await _items_by_keyword(
                session, keyword, collection_type=collection_type, item_id=item_id
            )
            if not keyword_items:
                focus_note = "没有资料使用这个关键词"

    if subject and not keyword:
        resolved, fuzzy = await _resolve_subject(session, resolver, subject)
        subject = resolved
        focus_items = await _items_mentioning(
            session, resolver, resolved, collection_type=collection_type, item_id=item_id
        )

    conditions = [
        or_(
            SpecialCollectionItem.status.is_(None),
            SpecialCollectionItem.status != ARCHIVED_STATUS,
        ),
        # 自环是抽取噪声（论文的期刊字段等写成题名本身），画出来是一个指回自己的箭头，
        # 还会让度数翻倍；统计口径与图必须一起排除。
        KnowledgeTriple.subject != KnowledgeTriple.object,
    ]
    if item_id is not None:
        conditions.append(KnowledgeTriple.item_id == item_id)
    if collection_type:
        conditions.append(SpecialCollectionItem.collection_type == collection_type)
    if predicate:
        conditions.append(KnowledgeTriple.predicate == predicate)

    if keyword:
        matched_ids = [item["id"] for item in keyword_items]
        if matched_ids:
            conditions.append(KnowledgeTriple.item_id.in_(matched_ids))
        else:
            conditions.append(KnowledgeTriple.id == -1)
    elif subject:
        variants = resolver.variants(subject)
        if variants:
            conditions.append(
                or_(KnowledgeTriple.subject.in_(variants), KnowledgeTriple.object.in_(variants))
            )
        else:
            conditions.append(KnowledgeTriple.id == -1)

    # 无任何筛选时 conditions 只剩两条基础条件（活跃 + 非自环），total 与
    # `graph_stats` 的 triples 同口径，可以直接复用它的索引计数快路径。
    unfiltered = len(conditions) == 2
    if unfiltered:
        # 无筛选的 COUNT 是图谱 tab 首屏：JOIN 写法让 SQLite 先扫 40 万行三元组
        # 再逐行回连条目表（冷缓存实测 ~1.4s，热缓存 ~150ms）；改成
        # `item_id IN (活跃条目)` 后命中 `ix_knowledge_triples_item_id`，
        # 实测 ~33ms。带任一筛选时保持原路径（实测 ~2ms）。
        active_ids = select(SpecialCollectionItem.id).where(conditions[0])
        total = (
            await session.execute(
                select(func.count(KnowledgeTriple.id)).where(
                    KnowledgeTriple.item_id.in_(active_ids), conditions[1]
                )
            )
        ).scalar() or 0
    else:
        base = (
            select(KnowledgeTriple.id)
            .join(SpecialCollectionItem, SpecialCollectionItem.id == KnowledgeTriple.item_id)
            .where(*conditions)
        )
        total = (await session.execute(select(func.count()).select_from(base.subquery()))).scalar() or 0

    query = (
        select(KnowledgeTriple)
        .join(SpecialCollectionItem, SpecialCollectionItem.id == KnowledgeTriple.item_id)
        .where(*conditions)
        .order_by(KnowledgeTriple.id)
        .limit(limit)
    )
    triples = (await session.execute(query)).scalars().all()

    if subject:
        related_ids = {row.item_id for row in triples if row.item_id is not None}
        related_ids |= {item["id"] for item in focus_items}
        if related_ids:
            item_conditions = [SpecialCollectionItem.id.in_(related_ids)]
            if collection_type:
                item_conditions.append(SpecialCollectionItem.collection_type == collection_type)
            if item_id is not None:
                item_conditions.append(SpecialCollectionItem.id == item_id)
            rows = (
                await session.execute(
                    select(
                        SpecialCollectionItem.id,
                        SpecialCollectionItem.title,
                        SpecialCollectionItem.creator,
                        SpecialCollectionItem.collection_type,
                        SpecialCollectionItem.source_url,
                        SpecialCollectionItem.keywords,
                    ).where(*item_conditions)
                )
            ).all()
            focus_items = [
                {
                    "id": row[0],
                    "title": row[1],
                    "creator": row[2],
                    "collection_type": row[3],
                    "source_url": row[4],
                    "keywords": flatten_keywords(row[5]),
                }
                for row in rows
            ]
    elif keyword:
        focus_items = keyword_items

    kind_overrides = await _entity_kind_overrides(
        session,
        resolver,
        [
            *(row.subject for row in triples),
            *(row.object for row in triples),
            *((item.get("creator") or "") for item in keyword_items),
            *((item.get("title") or "") for item in keyword_items),
        ],
    )

    if fuse:
        nodes, edges = _fuse_edges(triples, resolver, kind_overrides)
    else:
        best_kind: dict[str, str] = dict(kind_overrides)
        resolved_rows = []
        for triple in triples:
            source = resolver.canonical(triple.subject)
            target = resolver.canonical(triple.object)
            for name, kind in (
                (source, (triple.subject_type or "concept").lower()),
                (target, (triple.object_type or "concept").lower()),
            ):
                if _KIND_RANK.get(kind, 0) > _KIND_RANK.get(best_kind.get(name, ""), -1):
                    best_kind[name] = kind
            resolved_rows.append((source, target, triple.predicate, triple))
        node_map = {
            f"{kind}:{name}": {
                "id": f"{kind}:{name}",
                "label": name,
                "kind": kind,
                "degree": 0,
                "aliases": resolver.aliases_of(name),
            }
            for name, kind in best_kind.items()
        }
        edges = []
        for source, target, label, triple in resolved_rows:
            source_id = f"{best_kind.get(source, 'concept')}:{source}"
            target_id = f"{best_kind.get(target, 'concept')}:{target}"
            node_map[source_id]["degree"] += 1
            node_map[target_id]["degree"] += 1
            edges.append(
                {
                    "source": source_id,
                    "target": target_id,
                    "label": label,
                    "item_id": triple.item_id,
                    "item_ids": [triple.item_id] if triple.item_id is not None else [],
                    "confidence": triple.confidence,
                    "evidence": triple.source_span,
                    "evidences": [triple.source_span] if triple.source_span else [],
                    "count": 1,
                }
            )
        nodes = sorted(node_map.values(), key=lambda n: n["degree"], reverse=True)

    # 走到这里的关键词都已经确认不是活跃实体；同名实体在入口处就切换成了
    # 实体自我网络，不会再出现 `#厦门大学嘉庚学院` 与实体节点并列的重复词条。
    if keyword:
        node_map = {node["id"]: node for node in nodes}
        keyword_node_id = _keyword_edges(keyword, keyword_items, node_map, edges, resolver, kind_overrides)
        nodes = sorted(node_map.values(), key=lambda n: n["degree"], reverse=True)
        focus = await _focus_summary(
            session,
            resolver,
            canonical=normalize_entity_name(keyword),
            requested=str(keyword),
            node_id=keyword_node_id,
            items=focus_items,
            triple_count=len(triples),
            truncated=total > len(triples),
        )
        focus["note"] = focus_note
        # 摘要与画布必须显示同一个关系数：关键词模式还多一条「关联资料」合成边。
        focus["edge_count"] = len(edges)
    elif subject:
        canonical = resolver.canonical(subject)
        node_id = next(
            (
                node["id"]
                for node in nodes
                if node["label"] == normalize_entity_name(canonical) and node["kind"] != "keyword"
            ),
            f"concept:{normalize_entity_name(canonical)}",
        )
        if not any(node["id"] == node_id for node in nodes):
            nodes.append(
                {
                    "id": node_id,
                    "label": normalize_entity_name(canonical),
                    "kind": "concept",
                    "degree": 0,
                    "aliases": resolver.aliases_of(canonical),
                }
            )
        focus = await _focus_summary(
            session,
            resolver,
            canonical=normalize_entity_name(canonical),
            requested=requested_subject,
            node_id=node_id,
            items=focus_items,
            triple_count=len(triples),
            truncated=total > len(triples),
            fuzzy=fuzzy,
        )
        if focus_note:
            focus["note"] = focus_note
        focus["edge_count"] = len(edges)
    else:
        focus = None

    return {
        "nodes": nodes,
        "edges": edges,
        "triple_count": len(triples),
        "edge_count": len(edges),
        "fused": fuse,
        "truncated": total > len(triples),
        "focus": focus,
    }


async def graph_stats(session: AsyncSession) -> dict:
    active = or_(
        SpecialCollectionItem.status.is_(None),
        SpecialCollectionItem.status != ARCHIVED_STATUS,
    )
    total_items = (
        await session.execute(select(func.count(SpecialCollectionItem.id)).where(active))
    ).scalar() or 0
    archived_items = (
        await session.execute(
            select(func.count(SpecialCollectionItem.id)).where(
                SpecialCollectionItem.status == ARCHIVED_STATUS
            )
        )
    ).scalar() or 0
    # 用 item_id IN (活跃条目) 而不是 JOIN + status：
    # 后者在这张 40 万行的表上会让 SQLite 先扫三元组再连接，实测 graph/stats
    # 稳定耗时约 2 秒；前者走 `ix_knowledge_triples_item_id`，约 30 毫秒。
    active_ids = select(SpecialCollectionItem.id).where(active)
    # 图谱不画自环（见 `load_graph`），页头统计不能把自环算进去。
    no_self_loop = KnowledgeTriple.subject != KnowledgeTriple.object
    total_triples = (
        await session.execute(
            select(func.count(KnowledgeTriple.id)).where(
                KnowledgeTriple.item_id.in_(active_ids), no_self_loop
            )
        )
    ).scalar() or 0

    by_type = (
        await session.execute(
            select(
                SpecialCollectionItem.collection_type,
                func.count(SpecialCollectionItem.id),
            )
            .where(active)
            .group_by(SpecialCollectionItem.collection_type)
        )
    ).all()

    # 这里只能出现人。`subject` 同时也装论文题名（来自 `刊载于` / `发表日期` 边），
    # 只按 subject 分组会把巨型合作论文顶上来而不是学者 —— 全球疾病负担研究每篇近
    # 900 位共同作者，会完全淹没榜单。
    subject_rows = (
        await session.execute(
            select(KnowledgeTriple.subject, func.count(KnowledgeTriple.id).label("n"))
            .where(
                KnowledgeTriple.subject_type == "person",
                KnowledgeTriple.item_id.in_(active_ids),
            )
            .group_by(KnowledgeTriple.subject)
            .order_by(func.count(KnowledgeTriple.id).desc())
            .limit(100)
        )
    ).all()
    resolver = await _load_resolver(session)
    subject_counts: Counter = Counter()
    subject_display: dict[str, str] = {}
    for name, count in subject_rows:
        canonical = resolver.canonical(name)
        subject_counts[canonical] += count
        subject_display.setdefault(canonical, resolver.display(name))
    top_subjects = [
        (subject_display[name], count)
        for name, count in sorted(subject_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
    ]

    # 图谱界面要靠它提供有意义的筛选项：40 万条边，用户必须先按关系类型收窄才画得出来。
    by_predicate = (
        await session.execute(
            select(KnowledgeTriple.predicate, func.count(KnowledgeTriple.id).label("n"))
            .where(KnowledgeTriple.item_id.in_(active_ids), no_self_loop)
            .group_by(KnowledgeTriple.predicate)
            .order_by(func.count(KnowledgeTriple.id).desc())
        )
    ).all()

    # 关键词云。JSON 的两种形状都用 json_tree 摊平；`source` / `paper_count`
    # 是导入元数据，不是可读关键词。
    keyword_rows = (
        await session.execute(
            text(
                """
                SELECT jt.value AS keyword, COUNT(*) AS n
                FROM special_collection_items sci, json_tree(sci.keywords) jt
                WHERE jt.type = 'text'
                  AND COALESCE(sci.status, '') != :archived
                  AND jt.key NOT IN ('source', 'paper_count')
                  AND length(trim(jt.value)) BETWEEN 2 AND 40
                  AND trim(jt.value) NOT GLOB '*[0-9]*'
                GROUP BY jt.value
                ORDER BY n DESC, jt.value
                LIMIT 5000
                """
            ),
            {"archived": ARCHIVED_STATUS},
        )
    ).all()
    titles = set((await session.execute(select(SpecialCollectionItem.title).where(active))).scalars().all())
    # 实体关联度是「这个词值不值得点」的最强信号：陈嘉庚在库里连着 7 条关系，
    # 万寿塔只有 1 条。只按关键词出现次数排序会让无关地名排在核心人物前面。
    # 关联度用 SQL 分组，不要把全部活跃三元组读进 Python。
    entity_degree: Counter = Counter()
    for name, count in (
        await session.execute(
            select(KnowledgeTriple.subject, func.count(KnowledgeTriple.id))
            .where(KnowledgeTriple.item_id.in_(active_ids), no_self_loop)
            .group_by(KnowledgeTriple.subject)
        )
    ).all():
        entity_degree[name] += count
    for name, count in (
        await session.execute(
            select(KnowledgeTriple.object, func.count(KnowledgeTriple.id))
            .where(KnowledgeTriple.item_id.in_(active_ids), no_self_loop)
            .group_by(KnowledgeTriple.object)
        )
    ).all():
        entity_degree[name] += count

    keyword_rows = [
        (name, count) for name, count in keyword_rows if str(name).strip().lower() not in _GENERIC_KEYWORDS
    ]
    # 只为可能进入关键词云前排的实体查类型；全量 distinct 也是一种扫描。
    candidate_names = [name for name, _count in keyword_rows[:200]]
    entity_kind: dict[str, str] = {}
    if candidate_names:
        for name, kind in (
            await session.execute(
                select(KnowledgeTriple.subject, KnowledgeTriple.subject_type)
                .where(
                    KnowledgeTriple.item_id.in_(active_ids),
                    no_self_loop,
                    KnowledgeTriple.subject.in_(candidate_names),
                )
                .distinct()
            )
        ).all():
            kind = (kind or "concept").lower()
            if _KIND_RANK.get(kind, 0) > _KIND_RANK.get(entity_kind.get(name, ""), -1):
                entity_kind[name] = kind
        for name, kind in (
            await session.execute(
                select(KnowledgeTriple.object, KnowledgeTriple.object_type)
                .where(
                    KnowledgeTriple.item_id.in_(active_ids),
                    no_self_loop,
                    KnowledgeTriple.object.in_(candidate_names),
                )
                .distinct()
            )
        ).all():
            kind = (kind or "concept").lower()
            if _KIND_RANK.get(kind, 0) > _KIND_RANK.get(entity_kind.get(name, ""), -1):
                entity_kind[name] = kind
    # 学人档案的关键词里混着大量英文期刊名与机构名（LANCET、Xiamen Univ）。
    # 它们适合做检索字段，但不适合作为「热门关键词」按钮：前十個全是期刊名时，
    # 读者根本不知道该点哪个。优先展示含中文的主题词；中文词太少时才退回全集。
    # 出现在条目标题里的词再加分 —— 「校主陈嘉庚」「鼓浪屿」这类词才是读者会点的。
    kind_bonus = {"person": 10, "org": 4, "work": 2, "event": 2}
    scored = [
        (
            name,
            count,
            count
            + (8 if name in titles else 0)
            + min(entity_degree.get(name, 0), 10)
            # 人物与机构才是读者会主动点开的词条；地点枢纽（厦门市、泉州市）
            # 关联度高但只是背景，不能把人物挤到后面。
            + kind_bonus.get(entity_kind.get(name, ""), 0),
        )
        for name, count in keyword_rows
    ]
    chinese_rows = [row for row in scored if any("\u4e00" <= char <= "\u9fff" for char in str(row[0]))]
    if len(chinese_rows) >= 5:
        scored = chinese_rows
    scored.sort(key=lambda row: (-row[2], -row[1], row[0]))
    keyword_rows = [(name, count) for name, count, _score in scored[:30]]

    return {
        "items": total_items,
        "archived": archived_items,
        "triples": total_triples,
        # 未索引的条数决定管理员要不要去点「建立向量索引」——
        # 导入只写 SQLite 行，索引必须显式触发，所以这个数字得让人看见。
        "indexed": (
            await session.execute(
                select(func.count())
                .select_from(SpecialCollectionItem)
                .where(SpecialCollectionItem.is_vectorized.is_(True), active)
            )
        ).scalar_one(),
        "by_type": [{"type": t, "label": COLLECTION_TYPES.get(t, t), "count": n} for t, n in by_type],
        "top_subjects": [{"name": s, "count": n} for s, n in top_subjects],
        "by_predicate": [{"predicate": p, "count": n} for p, n in by_predicate],
        "top_keywords": [{"name": name, "count": count} for name, count in keyword_rows],
    }


# 虚拟策展


@dataclass
class CurationResult:
    title: str
    subtitle: str
    period: str
    theme: str
    narrative: str
    stops: list[dict]
    sections: list[dict]
    tags: list[str]
    graph_nodes: list[dict]
    layout: dict


def _render_catalogue(
    items: list[SpecialCollectionItem], relations: dict[int, list[str]] | None = None
) -> str:
    lines = []
    for item in items:
        label = COLLECTION_TYPES.get(item.collection_type or TYPE_OTHER, "特藏")
        bits = [f"item_id={item.id}", f"题名：《{item.title}》", f"类别：{label}"]
        if item.creator:
            bits.append(f"责任者：{item.creator}")
        if item.era:
            bits.append(f"年代：{item.era}")
        if item.carrier:
            bits.append(f"载体：{item.carrier}")
        keywords = flatten_keywords(item.keywords)
        if keywords:
            bits.append("关键词：" + "、".join(keywords[:6]))
        if item.description:
            bits.append(f"提要：{item.description[:120]}")
        if relations and relations.get(item.id):
            bits.append("主要关系：" + "；".join(relations[item.id][:4]))
        lines.append("；".join(bits))
    return "\n".join(lines)


async def _curation_relations(
    session: AsyncSession, item_ids: list[int], *, per_item: int = 4
) -> dict[int, list[str]]:
    """给候选藏品补少量高价值关系，帮助模型建立跨材料的叙事。

    不把整张邻接表塞进提示词：40 万条边既超预算，也会把模型淹没在无差别的
    「发表 / 刊载于」边里。每位学者取前几条人物—机构、人物—著作关系即可。
    """
    if not item_ids:
        return {}
    rows = (
        await session.execute(
            select(KnowledgeTriple)
            .where(KnowledgeTriple.item_id.in_(item_ids))
            .order_by(KnowledgeTriple.id)
            .limit(400)
        )
    ).scalars()
    grouped: dict[int, list[str]] = {}
    for row in rows:
        bucket = grouped.setdefault(row.item_id, [])
        if len(bucket) >= per_item:
            continue
        if row.predicate in {"发表", "刊载于", "发表日期"}:
            continue
        bucket.append(f"{row.subject}—{row.predicate}→{row.object}")
    return grouped


async def _curation_candidates(
    session: AsyncSession,
    *,
    theme: str,
    description: str,
    collection_type: str | None,
    item_ids: list[int] | None,
    limit: int = 40,
) -> list[SpecialCollectionItem]:
    """为策展挑选候选藏品。

    旧实现直接取 `SELECT ... LIMIT 40` —— 无论用户输入什么主题，模型看到的都是
    数据库里最早的 40 条，生成的展线自然与意图无关。现在按「显式指定 → 语义检索
    → 关键词/题名匹配 → 补齐」的顺序取候选。

    语义检索失败不能阻断策展：向量库不可用时仍应能基于结构化检索生成草稿。
    """
    active = or_(
        SpecialCollectionItem.status.is_(None),
        SpecialCollectionItem.status != ARCHIVED_STATUS,
    )
    active_ids = set((await session.execute(select(SpecialCollectionItem.id).where(active))).scalars().all())
    ordered_ids: list[int] = []
    scores: dict[int, int] = {}

    def remember(value, score: int = 1) -> None:
        # `retrieve_special` 的 `item_id` 来自 Chroma metadata，是字符串；
        # 直接混进 IN 查询后，`{item.id: item}` 的整型键就永远匹配不上，
        # 候选列表会静默变成空。入口处统一转 int。
        try:
            item_value = int(value)
        except (TypeError, ValueError):
            return
        # 语义命中来自 Chroma，可能指向 archived/已删除条目；任何入口都先过 SQLite 活跃集。
        if item_value not in active_ids:
            return
        if item_value not in scores:
            ordered_ids.append(item_value)
        scores[item_value] = max(scores.get(item_value, 0), score)

    if item_ids:
        rows = (
            await session.execute(
                select(SpecialCollectionItem.id)
                .where(SpecialCollectionItem.id.in_(item_ids), active)
                .order_by(SpecialCollectionItem.id)
            )
        ).scalars()
        for value in rows:
            remember(value, score=1000)

    query_text = "；".join(part.strip() for part in (theme, description) if part and part.strip())
    if query_text:
        # 精确/结构化匹配优先于语义检索：学人档案是整篇论文列表，向量相似度
        # 对「红树林修复」这种主题词常常先命中一堆无关作者，分数却只差零点几。
        terms = [term for term in re.split(r"[\s，,。；;、与和及]+", query_text) if len(term) >= 2][:8]
        for chinese, english in CURATION_TERM_ALIASES.items():
            if chinese in query_text:
                terms.append(english)
        for term in list(dict.fromkeys(terms)):
            pattern = f"%{escape_like(term)}%"
            needle = term.lower()
            lowered_content = func.lower(SpecialCollectionItem.content)
            # 按命中次数排序后再截断。按 id 取前 40 会把 id 靠后的真正红树林学者
            # 直接排除在候选之外 —— 分数算得再准也没有机会被选中。
            occurrences = func.length(lowered_content) - func.length(
                func.replace(lowered_content, needle, "")
            )
            term_rows = (
                await session.execute(
                    select(
                        SpecialCollectionItem.id,
                        SpecialCollectionItem.title,
                        SpecialCollectionItem.description,
                        SpecialCollectionItem.creator,
                        SpecialCollectionItem.content,
                    )
                    .where(
                        active,
                        or_(
                            SpecialCollectionItem.title.ilike(pattern, escape="\\"),
                            SpecialCollectionItem.description.ilike(pattern, escape="\\"),
                            SpecialCollectionItem.creator.ilike(pattern, escape="\\"),
                            SpecialCollectionItem.content.ilike(pattern, escape="\\"),
                            cast(SpecialCollectionItem.keywords, Text).ilike(pattern, escape="\\"),
                        ),
                    )
                    .order_by(occurrences.desc(), SpecialCollectionItem.id)
                    .limit(80 if needle in {"mangrove", "红树", "红树林"} else 40)
                )
            ).all()
            # 主主题词的权重必须高于泛化词：`ecolog` 会在成千上万篇论文里出现，
            # 与 `mangrove` 同权时，高产但无关的作者会靠数量压过真正的红树林学者。
            weight = (
                5
                if needle in {"mangrove", "红树", "红树林"}
                else (2 if needle in {"coastal", "wetland", "marine", "estuar", "intertidal"} else 1)
            )
            for row in term_rows:
                content = str(row[4] or "").lower()
                score = 0
                if needle in str(row[1] or "").lower():
                    score += 8
                if needle in str(row[2] or "").lower():
                    score += 4
                if needle in str(row[3] or "").lower():
                    score += 4
                # 命中次数是最有区分度的信号：真正的红树林学者档案里会出现几十次
                # mangrove，而只蹭到一篇合作论文的作者只会出现一两次。
                score += min(content.count(needle), 20)
                remember(row[0], score=score * weight)

        try:
            hits = await run_rag(retrieve_special, query_text, top_k=min(20, limit))
        except Exception as exc:
            logger.warning("Curation semantic retrieval unavailable: %s", exc)
            hits = []
        # 向量命中可能是 archived 或内容已变更但未重建索引的旧向量。
        hits = await filter_active_hits(session, hits)
        for hit in hits:
            remember(hit.get("item_id"), score=1)

    if len(ordered_ids) < 3:
        query = select(SpecialCollectionItem.id).where(active)
        if collection_type:
            query = query.where(SpecialCollectionItem.collection_type == collection_type)
        rows = (await session.execute(query.order_by(SpecialCollectionItem.id).limit(limit))).scalars()
        for value in rows:
            remember(value)

    # 结构化命中次数排序；显式传入的 item_ids 得分最高，保持在前。
    ordered_ids.sort(key=lambda item_id: (-scores.get(item_id, 0), item_id))

    ordered_ids = ordered_ids[:limit]
    if not ordered_ids:
        return []

    rows = (
        (
            await session.execute(
                select(SpecialCollectionItem).where(
                    SpecialCollectionItem.id.in_(ordered_ids),
                    SpecialCollectionItem.id.in_(active_ids),
                )
            )
        )
        .scalars()
        .all()
    )
    by_id = {item.id: item for item in rows}
    return [by_id[value] for value in ordered_ids if value in by_id]


def _sections_from_stops(stops: list[dict]) -> list[dict]:
    if not stops:
        return []
    return [
        {
            "title": "展线",
            "description": "",
            # stop_orders 对外统一 1 基；内部 stop["order"] 是 0 基，不能直接透传。
            "stop_orders": list(range(1, len(stops) + 1)),
        }
    ]


def _parse_curation(
    raw: str,
    valid_ids: set[int],
    *,
    allowed_entities: set[str] | None = None,
    stop_count: int = 6,
) -> CurationResult | None:
    try:
        data = extract_json_object(raw or "")
    except ValueError:
        # 解析不出就返回 None，调用方据此放弃这次策展结果。
        return None

    # 先把章节标题映射到下标，模型可以在 stop 里用章节名而不是数字。
    raw_sections = [section for section in (data.get("sections") or []) if isinstance(section, dict)]
    section_titles: dict[str, int] = {}
    for index, section in enumerate(raw_sections):
        title = str(section.get("title") or "").strip()
        if title:
            section_titles[title] = index

    stops: list[dict] = []
    for raw_stop in data.get("stops") or []:
        if not isinstance(raw_stop, dict):
            continue
        try:
            item_id = int(raw_stop.get("item_id"))
        except (TypeError, ValueError):
            continue
        # 挡住编造的 id：提示词已禁止虚构藏品，但模型仍可能失手。
        if item_id not in valid_ids:
            continue
        section_index = raw_stop.get("section_index")
        if section_index is None:
            section_index = section_titles.get(str(raw_stop.get("section") or "").strip(), 0)
        try:
            section_index = int(section_index)
        except (TypeError, ValueError):
            section_index = 0
        stops.append(
            {
                "item_id": item_id,
                "title": str(raw_stop.get("title") or "").strip()[:200],
                "caption": str(raw_stop.get("caption") or "").strip(),
                "section_index": max(section_index, 0),
            }
        )
    stops = stops[:stop_count]
    if not stops:
        return None

    if raw_sections:
        max_allowed = len(raw_sections) - 1
        for stop in stops:
            stop["section_index"] = min(stop["section_index"], max_allowed)
    max_section = max(stop["section_index"] for stop in stops)
    sections: list[dict] = []
    if raw_sections:
        for index in range(max_section + 1):
            raw_section = raw_sections[index] if index < len(raw_sections) else {}
            sections.append(
                {
                    "title": str(raw_section.get("title") or f"第 {index + 1} 章").strip()[:80],
                    "description": str(raw_section.get("description") or "").strip(),
                    "stop_orders": [
                        order for order, stop in enumerate(stops, 1) if stop["section_index"] == index
                    ],
                }
            )
    else:
        sections = _sections_from_stops(stops)

    tags = [
        str(tag).strip()[:30] for tag in (data.get("tags") or []) if isinstance(tag, str) and str(tag).strip()
    ][:10]

    graph_nodes: list[dict] = []
    for node in data.get("graph_nodes") or []:
        if not isinstance(node, dict):
            continue
        name = str(node.get("name") or "").strip()
        if not name:
            continue
        canonical = normalize_entity_name(name)
        if allowed_entities is not None and canonical not in allowed_entities:
            continue
        graph_nodes.append(
            {
                "name": name[:200],
                "kind": canonical_kind(node.get("kind")),
                "relation": str(node.get("relation") or "").strip()[:120],
            }
        )
    # 去重并按名称稳定排序：模型常把同一实体写两遍。
    graph_nodes = list({node["name"]: node for node in graph_nodes}.values())[:20]

    layout = data.get("layout") if isinstance(data.get("layout"), dict) else {}
    layout = {
        "style": str(layout.get("style") or "线性叙事").strip()[:40],
        "columns": max(1, min(int(layout.get("columns") or 1), 4))
        if str(layout.get("columns") or "1").isdigit()
        else 1,
        "notes": str(layout.get("notes") or "").strip()[:500],
    }

    return CurationResult(
        title=str(data.get("title") or "特藏专题展").strip()[:200],
        subtitle=str(data.get("subtitle") or "").strip()[:300],
        period=str(data.get("period") or "").strip()[:100],
        theme=str(data.get("theme") or "").strip()[:200],
        narrative=str(data.get("narrative") or "").strip(),
        stops=stops,
        sections=sections or _sections_from_stops(stops),
        tags=tags,
        graph_nodes=graph_nodes,
        layout=layout,
    )


async def _allowed_curation_entities(session: AsyncSession, item_ids: list[int]) -> set[str]:
    if not item_ids:
        return set()
    rows = (
        await session.execute(
            select(KnowledgeTriple.subject, KnowledgeTriple.object).where(
                KnowledgeTriple.item_id.in_(item_ids)
            )
        )
    ).all()
    return {normalize_entity_name(value) for row in rows for value in row if value}


async def generate_exhibition(
    session: AsyncSession,
    *,
    theme: str = "",
    description: str = "",
    collection_type: str | None = None,
    item_ids: list[int] | None = None,
    stop_count: int = 6,
    provider: str = "",
    user_id: int | None = None,
) -> Exhibition | None:
    """AI 辅助策展：按主题与语义描述挑选藏品，组织章节与参观动线。

    生成的展线先入 `draft`，管理员审核后再发布 —— 模型输出直接对外可见
    等于把「未经核对的展陈叙述」当成馆方口径。
    """
    items = await _curation_candidates(
        session,
        theme=theme,
        description=description,
        collection_type=collection_type,
        item_ids=item_ids,
    )
    if not items:
        return None

    relations = await _curation_relations(session, [item.id for item in items])
    catalogue = _render_catalogue(items, relations)
    allowed_entities = await _allowed_curation_entities(session, [item.id for item in items])
    # 候选/关系/实体已取成纯数据或已加载；先把读事务收口，再等 LLM。
    await session.commit()
    brief = (
        f"策展主题：{theme.strip() or '（未指定，请从藏品中提炼）'}\n"
        f"策展说明：{description.strip() or '（未指定）'}\n"
        f"期望展项数：{max(3, min(stop_count, 12))}\n\n"
        f"藏品清单：\n{catalogue}"
    )

    raw = await run_llm(
        generate_text,
        CURATION_SYSTEM,
        brief,
        provider=provider,
        temperature=0.6,
        timeout=180,
    )
    parsed = _parse_curation(
        raw,
        {item.id for item in items},
        allowed_entities=allowed_entities,
        stop_count=max(3, min(stop_count, 12)),
    )
    if parsed is None:
        logger.warning("Curation output was not parseable")
        return None

    stops_json = [
        {
            "item_id": stop["item_id"],
            "title": stop.get("title"),
            "caption": stop.get("caption"),
            "order": order,
            "section_index": stop["section_index"],
        }
        for order, stop in enumerate(parsed.stops)
    ]
    exhibition = Exhibition(
        title=parsed.title,
        subtitle=parsed.subtitle or None,
        period=parsed.period or None,
        curator="图书馆特藏部",
        theme=parsed.theme,
        description=description.strip() or None,
        narrative=parsed.narrative,
        stops=stops_json,
        sections=parsed.sections,
        tags=parsed.tags,
        graph_nodes=parsed.graph_nodes,
        layout=parsed.layout,
        sources=[],
        status="draft",
        provider=provider or None,
        created_by=user_id,
    )
    session.add(exhibition)
    await session.flush()

    for index, stop in enumerate(parsed.stops):
        session.add(
            ExhibitionStop(
                exhibition_id=exhibition.id,
                item_id=stop["item_id"],
                order_index=index,
                section_index=stop["section_index"],
                title=stop.get("title"),
                caption=stop.get("caption"),
            )
        )

    await session.commit()
    await session.refresh(exhibition)
    return exhibition


async def update_exhibition(
    session: AsyncSession,
    exhibition: Exhibition,
    *,
    updates: dict,
    stops: list[dict] | None = None,
) -> Exhibition:
    """更新策展元数据；传入 `stops` 时整体替换展项。

    展项是「一个有序集合」，逐条增删需要额外的 id 契约；管理端保存的是整份展线，
    整体替换更不容易出现顺序错乱与孤儿行。
    """
    allowed_scalar = {
        "title",
        "subtitle",
        "period",
        "curator",
        "theme",
        "description",
        "narrative",
        "tags",
        "sections",
        "graph_nodes",
        "layout",
        "sources",
    }
    for key, value in updates.items():
        if key in allowed_scalar:
            setattr(exhibition, key, value)

    if stops is not None:
        valid_ids = set(
            (
                await session.execute(
                    select(SpecialCollectionItem.id).where(
                        SpecialCollectionItem.id.in_([stop["item_id"] for stop in stops]),
                        or_(
                            SpecialCollectionItem.status.is_(None),
                            SpecialCollectionItem.status != ARCHIVED_STATUS,
                        ),
                    )
                )
            )
            .scalars()
            .all()
        )
        missing = [stop["item_id"] for stop in stops if stop["item_id"] not in valid_ids]
        if missing:
            raise ValueError(f"展项引用了不存在或已归档的藏品：{missing}")
        if not stops and (exhibition.status or "") == "published":
            raise ValueError("已发布展线不能清空展项")

        section_count = len(exhibition.sections or [])
        max_section = max(section_count - 1, 0)
        await session.execute(delete(ExhibitionStop).where(ExhibitionStop.exhibition_id == exhibition.id))
        normalized: list[dict] = []
        for order, stop in enumerate(stops):
            # section_index 超出章节数时夹到最后一章，避免展项在页面上无处可挂。
            section_index = min(max(int(stop.get("section_index") or 0), 0), max_section)
            session.add(
                ExhibitionStop(
                    exhibition_id=exhibition.id,
                    item_id=stop["item_id"],
                    order_index=order,
                    section_index=section_index,
                    title=stop.get("title"),
                    caption=stop.get("caption"),
                )
            )
            normalized.append(
                {
                    "item_id": stop["item_id"],
                    "title": stop.get("title"),
                    "caption": stop.get("caption"),
                    "order": order,
                    "section_index": section_index,
                }
            )
        exhibition.stops = normalized
        if exhibition.sections:
            # 展项顺序变了，章节里的 stop_orders 必须一起重算，否则「第 2 章」
            # 仍指向调整前的序号，前端会少显示或多显示展项。
            for section_index, section in enumerate(exhibition.sections):
                if isinstance(section, dict):
                    section["stop_orders"] = [
                        order
                        for order, stop in enumerate(normalized, 1)
                        if stop["section_index"] == section_index
                    ]
        else:
            exhibition.sections = _sections_from_stops(normalized)

    await session.commit()
    await session.refresh(exhibition)
    return exhibition


def set_exhibition_status(exhibition: Exhibition, status: str) -> None:
    """状态流转：draft / published / archived。

    发布前必须有展项：空展线对外可见等于给读者一个空白页面。
    """
    if status not in {"draft", "published", "archived"}:
        raise ValueError("status 只能是 draft / published / archived")
    # 只读 JSON 列，不碰 `stop_rows` 关系：异步 session 里的惰性加载会抛
    # MissingGreenlet，而判断「有没有展项」用 stops 快照就够了。
    if status == "published" and not exhibition.stops:
        raise ValueError("空展线不能发布，请先补充展项")
    exhibition.status = status


# 学者档案

# 学人档案的 content 每行是一篇论文：`题名 | 期刊 | 年份`。
# 分隔符不统一（有全角竖线、有多余空格），所以两种都认。
_PAPER_SPLIT = re.compile(r"\s*[|｜]\s*")
_YEAR_RE = re.compile(r"(?:19|20)\d{2}")


def parse_papers(content: str | None) -> list[dict[str, str]]:
    """把学人档案的正文解析成论文列表。

    这一层刻意做得宽容：解析不出期刊或年份的行仍然保留题名 ——
    丢掉一行等于凭空少了一篇论文，而少一个字段比少一篇论文好得多。
    """
    papers: list[dict[str, str]] = []
    for line in (content or "").splitlines():
        text = line.strip()
        if not text:
            continue
        # 导入侧在超过 200 篇时会追加「…（另有 N 篇未列出）」；它是提示，不是论文。
        if re.fullmatch(r"…（另有 \d+ 篇未列出）", text):
            continue
        parts = [part.strip() for part in _PAPER_SPLIT.split(text)]
        title = parts[0] if parts else ""
        if not title:
            continue
        venue = parts[1] if len(parts) > 1 else ""
        year = ""
        if len(parts) > 2 and parts[2]:
            found = _YEAR_RE.search(parts[2])
            year = found.group(0) if found else parts[2]
        if not year:
            found = _YEAR_RE.search(text)
            year = found.group(0) if found else ""
        papers.append({"title": title, "venue": venue, "year": year})
    return papers


def _top_counts(values: list[str], limit: int) -> list[dict]:
    """按出现次数降序统计；同次数按名称排序，保证结果稳定可复现。"""
    counts: dict[str, int] = {}
    for value in values:
        if value:
            counts[value] = counts.get(value, 0) + 1
    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return [{"name": name, "count": count} for name, count in ordered[:limit]]


async def scholar_profile(session: AsyncSession, item_id: int, *, peer_limit: int = 12) -> dict | None:
    """学者的完整档案：论文、期刊、年份分布、机构，以及同机构的其他学人。

    找不到条目返回 None（路由层转 404），不抛异常。
    """
    item = await session.get(SpecialCollectionItem, item_id)
    if item is None or not is_scholar_source(item.source_url):
        return None

    papers = parse_papers(item.content)
    years = [p["year"] for p in papers if p["year"]]

    relations = (
        (
            await session.execute(
                select(KnowledgeTriple)
                .where(KnowledgeTriple.item_id == item_id)
                .order_by(KnowledgeTriple.predicate, KnowledgeTriple.object)
            )
        )
        .scalars()
        .all()
    )

    org_relations = [
        {
            "name": triple.object,
            "predicate": triple.predicate,
            "evidence": triple.source_span,
        }
        for triple in relations
        if (triple.object_type or "") == "org"
    ]
    org_names = [org["name"] for org in org_relations]

    # 同机构学人：与本人共享任一机构、且本身也是学人档案的其他条目。
    # 这是数据里真实存在的关系（`任职于` 三元组），不是推测出来的「合作者」。
    peers: list[dict] = []
    if org_names:
        peer_rows = (
            await session.execute(
                select(
                    SpecialCollectionItem.id,
                    SpecialCollectionItem.title,
                    func.count(func.distinct(KnowledgeTriple.object)),
                )
                .join(
                    SpecialCollectionItem,
                    SpecialCollectionItem.id == KnowledgeTriple.item_id,
                )
                .where(
                    KnowledgeTriple.predicate == "任职于",
                    KnowledgeTriple.object.in_(org_names),
                    KnowledgeTriple.item_id != item_id,
                    SpecialCollectionItem.collection_type == "hongshu",
                    # 只列有论文档案的学人：人工整理的红树人物条目没有 profile，
                    # 点进去会 404。
                    SpecialCollectionItem.source_url.like(f"{SCHOLAR_SOURCE_PREFIX}%"),
                    or_(
                        SpecialCollectionItem.status.is_(None),
                        SpecialCollectionItem.status != ARCHIVED_STATUS,
                    ),
                )
                .group_by(SpecialCollectionItem.id)
                .order_by(func.count(func.distinct(KnowledgeTriple.object)).desc())
                .limit(peer_limit)
            )
        ).all()
        peers = [{"item_id": row[0], "name": row[1], "shared_orgs": row[2]} for row in peer_rows]

    return {
        "item_id": item.id,
        "title": item.title,
        "creator": item.creator,
        "era": item.era,
        "carrier": item.carrier,
        "language": item.language,
        "description": item.description,
        "source_url": item.source_url,
        "is_vectorized": bool(item.is_vectorized),
        "paper_count": len(papers),
        "papers": papers,
        "year_min": min(years) if years else "",
        "year_max": max(years) if years else "",
        "year_distribution": _top_counts(years, 40),
        "venues": _top_counts([p["venue"] for p in papers], 12),
        "orgs": _top_counts([org["name"] for org in org_relations], 12),
        "peers": peers,
        # 字段必须与 TripleOut 完全对齐：那里 id 是必填的，
        # 少一个键就抛 ResponseValidationError（HTTP 500），而且只有带真实数据的
        # 请求才会暴露 —— 单元测试与 schema 键检查都发现不了。
        "relations": [
            {
                "id": triple.id,
                "subject": triple.subject,
                "predicate": triple.predicate,
                "object": triple.object,
                "subject_type": triple.subject_type,
                "object_type": triple.object_type,
                "confidence": triple.confidence,
                "source_span": triple.source_span,
                "item_id": triple.item_id,
            }
            for triple in relations
        ],
    }
