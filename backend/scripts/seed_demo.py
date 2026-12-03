"""一键把每个功能都填满演示数据。 解决的问题： 项目里长期有六张表是空的，对应三个功能根本没法演示： community_groups / community_members   兴趣图谱与学习社群 exhibitions / exhibition_stops         AI 虚拟策展 reading_promotions                     阅读推广 user_memory_entries                    助手长期记忆 另一处更明显：特藏表里全是同一份英文文献库（海洋/环境学科 SCI 论文）， `minnan`（闽南地方文献）与 `language`（语言文化资料）一条都没有 —— 而页面上就写着这两类。 数据来源： - 中文特藏：`data/seed/demo_sources.json`，由 `fetch_demo_sources.py` 从 Wikidata 抓取（CC0，可再分发）。里面的「位于」关系取自 Wikidata 的 `P131`， 是真实存在的关系，不是为了让图谱好看而编的。 - 用户、借阅、偏好标签：复用 `generate_demo_data.py` 的生成函数，不重复实现一遍。 - 两者之外的策展、推广、记忆、社区由本脚本按固定随机种子生成，可复现。 三个刻意的设计： 1) 抓取与播种分离。抓取要联网、可能失败；播种只读本地缓存， 所以离线可跑、CI 里也能跑。 2) 幂等。重复运行是更新而不是叠加。特藏与活动用 `source_url` 认人， 其余表用一个 manifest 记录自己造了哪些行。 3) `--reset` 只删自己造的。靠 manifest 与 `demo_` 前缀认人，不会误删真实数据。 用法： .venv/Scripts/python.exe scripts/seed_demo.py                # 填充 .venv/Scripts/python.exe scripts/seed_demo.py --reset        # 只删演示数据 .venv/Scripts/python.exe scripts/seed_demo.py --dry-run      # 只看会做什么 .venv/Scripts/python.exe scripts/seed_demo.py --skip-vectors # 不建向量索引"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import pathlib
import random
import re
import sqlite3
import sys
from datetime import timedelta


sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from scripts.generate_demo_data import (
    DEMO_PASSWORD,
    DEMO_PREFIX,
    derive_tags,
    load_reference,
    make_borrowings,
    make_profile,
    make_users,
)
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import sqlite_file_path
from app.database.models import (
    Activity,
    BorrowingRecord,
    ChatMessage,
    ChatSession,
    CommunityGroup,
    CommunityMember,
    Exhibition,
    ExhibitionStop,
    KnowledgeTriple,
    ReadingPromotion,
    RecommendationRecord,
    SpecialCollectionItem,
    User,
    UserMemoryEntry,
    UserPreferenceTag,
)
from app.database.session import async_session, init_database
from app.services.graph_alignment import to_simplified
from app.services.rag_service import RAGService
from app.services.special_collection_service import SPECIAL_COLLECTION_CHROMA
from app.utils.auth import get_password_hash
from app.utils.datetimes import now_local_naive
from app.utils.sql import escape_like


logger = logging.getLogger("seed_demo")

BACKEND = pathlib.Path(__file__).resolve().parent.parent
FIXTURE = BACKEND / "data" / "seed" / "demo_sources.json"
# 人工整理语料，与 FIXTURE 分开存放，避免重跑抓取时被覆盖
CURATED = BACKEND / "resources" / "demo_curated.json"
MANIFEST = BACKEND / "data" / "seed" / "demo_seed.json"
# 读写必须是同一个库，统一走 `sqlite_file_path()`
DB_PATH = pathlib.Path(sqlite_file_path())

SEED = 20260404
DEMO_URL_PREFIX = "demo:"
# 没有 source_url 可用时，用 provider 字段做标记（展线、阅读推广）
DEMO_PROVIDER = "demo"
# `_` 是 LIKE 通配符，前缀必须转义并配 `escape="\\"` 使用
DEMO_USERNAME_PATTERN = f"{escape_like(DEMO_PREFIX)}%"
ADMIN_USERNAME = "admin"

# manifest：记录本脚本造了哪些行，--reset 靠它精确删除


def load_manifest() -> dict:
    """读取播种清单，损坏时按空处理"""
    if MANIFEST.exists():
        try:
            return json.loads(MANIFEST.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            logger.warning("manifest 损坏，按空处理：%s", MANIFEST)
    return {}


def save_manifest(data: dict) -> None:
    """写入播种清单"""
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    with open(MANIFEST, "w", encoding="utf-8", newline="") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


# 一、中文特藏（来自 Wikidata）

# Wikidata 的实体分组 -> 本项目的特藏类别
GROUP_TO_TYPE = {
    "language_culture": "language",
    "places": "minnan",
    "people": "minnan",
    "related_places": "minnan",
    "cities": "minnan",
    "institutions": "minnan",
}

# 载体按类别给一个合理的默认值
CARRIER_BY_TYPE = {"minnan": "地方文献", "language": "音像资料", "hongshu": "论文"}


def load_fixture() -> dict:
    """读取 Wikidata 抓取语料，缺失时报错退出"""
    if not FIXTURE.exists():
        raise SystemExit(
            f"找不到 {FIXTURE}\n请先运行： .venv/Scripts/python.exe scripts/fetch_demo_sources.py"
        )
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


# 只收标题含中文的条目
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def load_curated() -> list[dict]:
    """读取人工整理语料。文件缺失时返回空列表而不是报错 —— 抓取语料仍可用"""
    if not CURATED.exists():
        return []
    data = json.loads(CURATED.read_text(encoding="utf-8"))
    return data.get("entries") or []


def _normalize(text: str) -> str:
    """去掉所有空白，用于依据的逐字比较"""
    return "".join(str(text or "").split())


def validate_curated(entries: list[dict]) -> list[str]:
    """自校验每条 fact 的依据逐字出现在条目正文里，返回问题清单"""
    problems: list[str] = []
    for entry in entries:
        body = _normalize("\n".join(entry.get("content") or []))
        facts = entry.get("facts") or []
        if not facts:
            problems.append(f"{entry.get('key')}: 人工语料没有 facts")
        for fact in facts:
            if not (
                fact.get("subject") and fact.get("predicate") and fact.get("object")
            ):
                problems.append(
                    f"{entry.get('key')}: fact 缺少 subject/predicate/object"
                )
                continue
            evidence = _normalize(fact.get("evidence", ""))
            if not evidence:
                problems.append(f"{entry.get('key')}: {fact.get('predicate')} 缺少依据")
            elif evidence not in body:
                problems.append(
                    f"{entry.get('key')}: 依据不在正文里 —— {str(fact.get('evidence'))[:44]}"
                )
    return problems


def build_curated_rows(entries: list[dict]) -> list[dict]:
    """把人工语料变成特藏条目，`source_url` 用 `demo:curated:<key>` 标记"""
    rows: list[dict] = []
    for entry in entries:
        key = entry.get("key")
        if not key:
            continue
        header = f"来源：{entry.get('source_title', '')}　{entry.get('source_url', '')}"
        if entry.get("retrieved_at"):
            header += f"（访问日期 {entry['retrieved_at']}）"
        rows.append(
            {
                "title": entry["title"],
                "collection_type": entry.get("collection_type", "minnan"),
                "creator": entry.get("creator"),
                "era": entry.get("era"),
                "language": entry.get("language", "中文"),
                "carrier": entry.get("carrier"),
                "description": entry.get("description"),
                "content": "\n".join([*(entry.get("content") or []), "", header]),
                "source_url": f"{DEMO_URL_PREFIX}curated:{key}",
                "keywords": [entry["title"], *(entry.get("keywords") or [])],
                "status": "completed",
            }
        )
    return rows


def build_curated_triples(
    entries: list[dict], item_id_by_key: dict[str, int]
) -> list[dict]:
    """人工语料的三元组。`source_span` 写来源页面里的原句，不是复述"""
    triples: list[dict] = []
    for entry in entries:
        item_id = item_id_by_key.get(entry.get("key"))
        if item_id is None:
            continue
        source = entry.get("source_title") or entry.get("source_url") or "人工整理"
        creator = entry.get("creator")
        for fact in entry.get("facts") or []:
            default_subject_type = (
                "person"
                if entry.get("collection_type") == "hongshu"
                and fact["subject"] == creator
                else "concept"
            )
            triples.append(
                {
                    "item_id": item_id,
                    "subject": fact["subject"],
                    "subject_type": fact.get("subject_type", default_subject_type),
                    "predicate": fact["predicate"],
                    "object": fact["object"],
                    "object_type": fact.get("object_type", "concept"),
                    "confidence": "high",
                    "source_span": f"{fact['evidence']}（{source}）",
                }
            )
    return triples


def _curated_content_overlap(entry: dict, content: str | None) -> float:
    """旧条目的正文有多少比例的段落来自这份人工语料"""
    lines = [_normalize(line) for line in entry.get("content") or []]
    lines = [line for line in lines if line]
    if not lines:
        return 0.0
    body = _normalize(content)
    return sum(1 for line in lines if line in body) / len(lines)


async def merge_legacy_curated_duplicates(
    session: AsyncSession, entries: list[dict]
) -> int:
    """合并遗留播种数据中的同源条目，题名/来源/提要/正文一致才认领"""
    merged = 0
    for entry in entries:
        key = entry.get("key")
        real_url = entry.get("source_url")
        title = entry.get("title")
        if not (key and real_url and title):
            continue
        marker = f"{DEMO_URL_PREFIX}curated:{key}"
        demo = (
            await session.execute(
                select(SpecialCollectionItem).where(
                    SpecialCollectionItem.source_url == marker
                )
            )
        ).scalar_one_or_none()
        candidates = (
            (
                await session.execute(
                    select(SpecialCollectionItem).where(
                        SpecialCollectionItem.source_url == real_url,
                        SpecialCollectionItem.title == title,
                    )
                )
            )
            .scalars()
            .all()
        )
        for legacy in candidates:
            if _normalize(legacy.description) != _normalize(entry.get("description")):
                continue
            if _curated_content_overlap(entry, legacy.content) < 0.6:
                continue
            if demo is None:
                # 没有带标记的新行时，直接把旧行认领为 demo 行，保留 id 与关系
                legacy.source_url = marker
                demo = legacy
                merged += 1
                print(f"    认领旧版语料行：{title}（id {legacy.id}）")
                continue
            await session.execute(
                delete(KnowledgeTriple).where(KnowledgeTriple.item_id == legacy.id)
            )
            try:
                await asyncio.to_thread(
                    RAGService.delete_entry_vectors,
                    legacy.id,
                    SPECIAL_COLLECTION_CHROMA,
                )
            except Exception as exc:
                logger.warning("清理重复语料条目的旧向量失败 %s: %s", legacy.id, exc)
            await session.delete(legacy)
            merged += 1
            print(f"    合并重复语料行：{title}（id {legacy.id}）")
    if merged:
        await session.flush()
    return merged


def build_special_rows(fixture: dict) -> list[dict]:
    """把 Wikidata fixture 变成特藏条目，qid 写进 `source_url` 保证幂等"""
    relations = fixture.get("relations", {})
    rows: list[dict] = []
    skipped: list[str] = []

    for group, items in fixture.get("groups", {}).items():
        ctype = GROUP_TO_TYPE.get(group)
        if ctype is None:
            continue
        for item in items:
            qid = item.get("qid")
            label = (item.get("label") or "").strip()
            if not qid or not label:
                continue
            if not _CJK_RE.search(label):
                skipped.append(label)
                continue
            info = relations.get(qid, {})
            parents = info.get("parents") or []
            types = info.get("types") or []
            desc_bits = [
                b for b in [item.get("description"), "、".join(types[:2])] if b
            ]
            location = f"位于{'、'.join(parents[:2])}。" if parents else ""
            rows.append(
                {
                    "title": label,
                    "collection_type": ctype,
                    "creator": "、".join(parents[:1]) or None,
                    "era": None,
                    "language": "中文",
                    "carrier": CARRIER_BY_TYPE.get(ctype),
                    "description": f"{location}{'；'.join(desc_bits)}"[:400] or None,
                    "content": "\n".join(
                        part
                        for part in [
                            f"名称：{label}",
                            f"类别：{'、'.join(types)}" if types else "",
                            f"所在地：{'、'.join(parents)}" if parents else "",
                            (
                                f"说明：{item.get('description')}"
                                if item.get("description")
                                else ""
                            ),
                            f"数据来源：Wikidata {qid}（CC0）",
                        ]
                        if part
                    ),
                    "source_url": f"{DEMO_URL_PREFIX}wikidata:{qid}",
                    "keywords": [label, *types[:3]],
                    "status": "completed",
                }
            )
    if skipped:
        print(f"    跳过 {len(skipped)} 条无中文标题的条目（如 {skipped[0][:34]}）")
    return rows


def _apply_special_row(existing: SpecialCollectionItem, row: dict) -> bool:
    """把语料行写进已有条目，仅内容变化时撤销索引标记"""
    changed = (
        existing.title != row.get("title")
        or existing.content != row.get("content")
        or existing.keywords != row.get("keywords")
    )
    for key, value in row.items():
        setattr(existing, key, value)
    if changed:
        existing.is_vectorized = False
    return changed


async def seed_special(
    session: AsyncSession, rows: list[dict], manifest: dict
) -> list[int]:
    """写入/更新特藏条目，返回它们的 id"""
    ids: list[int] = []
    changed_ids: list[int] = []
    created = 0
    updated = 0
    for row in rows:
        existing = (
            await session.execute(
                select(SpecialCollectionItem).where(
                    SpecialCollectionItem.source_url == row["source_url"]
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            item = SpecialCollectionItem(**row)
            session.add(item)
            await session.flush()
            ids.append(item.id)
            created += 1
        else:
            if _apply_special_row(existing, row):
                changed_ids.append(existing.id)
            ids.append(existing.id)
            updated += 1
    # 同步语义：删掉产物里没有的 demo 行，只动带 demo 标记的
    wanted = {row["source_url"] for row in rows}
    stale = (
        await session.execute(
            select(SpecialCollectionItem.id, SpecialCollectionItem.source_url).where(
                # 两个前缀都要同步：抓取语料（wikidata）与人工整理语料（curated）
                or_(
                    SpecialCollectionItem.source_url.like(
                        f"{DEMO_URL_PREFIX}wikidata:%"
                    ),
                    SpecialCollectionItem.source_url.like(
                        f"{DEMO_URL_PREFIX}curated:%"
                    ),
                )
            )
        )
    ).all()
    stale_ids = [item_id for item_id, url in stale if url not in wanted]
    if stale_ids:
        await session.execute(
            delete(KnowledgeTriple).where(KnowledgeTriple.item_id.in_(stale_ids))
        )
        await session.execute(
            delete(SpecialCollectionItem).where(SpecialCollectionItem.id.in_(stale_ids))
        )
        ids = [item_id for item_id in ids if item_id not in set(stale_ids)]

    # 内容变化或条目删除时同步清掉旧向量
    for item_id in set(changed_ids) | set(stale_ids):
        try:
            await asyncio.to_thread(
                RAGService.delete_entry_vectors, item_id, SPECIAL_COLLECTION_CHROMA
            )
        except Exception as exc:
            logger.warning("清理解除 demo 条目的旧向量失败 %s: %s", item_id, exc)

    await session.commit()
    extra = f"，清理 {len(stale_ids)} 条已不在语料中的旧条目" if stale_ids else ""
    print(f"  特藏：新增 {created} 条，更新 {updated} 条{extra}")
    manifest["special_collection_ids"] = ids
    return ids


def wikidata_subject_type(types: list[str]) -> str:
    """把 Wikidata 的 P31 类型标签映射到图谱实体类型"""
    # Wikidata 的标签可能是繁体（人類/組織）；不转写会让所有人物落成 concept
    joined = to_simplified("、".join(types or []))
    for person in ("人类", "人物", "政治人物", "教育家", "企业家"):
        if person in joined:
            return "person"
    for org in (
        "组织",
        "大学",
        "学院",
        "学校",
        "公司",
        "机构",
        "图书馆",
        "博物馆",
        "乐团",
    ):
        if org in joined:
            return "org"
    for work in ("电影", "书籍", "著作", "期刊", "论文", "数据库", "文物保护单位"):
        if work in joined:
            return "work"
    for place in (
        "城市",
        "市",
        "县",
        "区",
        "岛",
        "屿",
        "山",
        "河",
        "湖",
        "遗址",
        "建筑",
        "保护区",
        "港口",
        "铁路",
        "车站",
        "桥",
        "塔",
        "寺",
        "庙",
        "教堂",
        "村",
        "社区",
        "校区",
        "地理",
        "地区",
        "省份",
        "国家",
    ):
        if place in joined:
            return "place"
    return "concept"


def build_triples(fixture: dict, item_id_by_qid: dict[str, int]) -> list[dict]:
    """从 Wikidata 的 P131/P31 生成三元组，只转换数据里真实存在的关系"""
    relations = fixture.get("relations", {})
    label_by_qid: dict[str, str] = {}
    for items in fixture.get("groups", {}).values():
        for item in items:
            if item.get("qid"):
                label_by_qid[item["qid"]] = item.get("label") or item["qid"]

    triples: list[dict] = []
    for qid, info in relations.items():
        item_id = item_id_by_qid.get(qid)
        subject = label_by_qid.get(qid)
        if item_id is None or not subject:
            continue
        subject_type = wikidata_subject_type(info.get("types") or [])
        for parent in (info.get("parents") or [])[:2]:
            triples.append(
                {
                    "item_id": item_id,
                    "subject": subject,
                    "subject_type": subject_type,
                    "predicate": "位于",
                    "object": parent,
                    "object_type": "place",
                    "confidence": "high",
                    "source_span": f"{subject} —位于→ {parent}（Wikidata {qid} P131）",
                }
            )
        for type_label in (info.get("types") or [])[:2]:
            triples.append(
                {
                    "item_id": item_id,
                    "subject": subject,
                    "subject_type": subject_type,
                    "predicate": "特藏类别为",
                    "object": type_label,
                    "object_type": "concept",
                    "confidence": "high",
                    "source_span": f"{subject} 的性质：{type_label}（Wikidata {qid} P31）",
                }
            )
    return triples


async def seed_triples(
    session: AsyncSession, triples: list[dict], manifest: dict
) -> None:
    """替换这些条目的三元组（与重新抽取的语义一致：替换而非追加）"""
    item_ids = sorted({t["item_id"] for t in triples})
    if not item_ids:
        print("  三元组：没有可写入的关系")
        return
    await session.execute(
        delete(KnowledgeTriple).where(KnowledgeTriple.item_id.in_(item_ids))
    )
    session.add_all([KnowledgeTriple(**t) for t in triples])
    await session.commit()
    print(f"  三元组：{len(triples)} 条，覆盖 {len(item_ids)} 个条目")
    manifest["triple_item_ids"] = item_ids


# 二、活动中心

ACTIVITIES = [
    {
        "slug": "minnan-culture-lecture",
        "title": "闽南文化系列讲座：从红砖厝看闽南建筑",
        "summary": "邀请地方文史研究者讲解闽南红砖建筑的空间格局与装饰意涵。",
        "kind": "讲座",
        "location": "图书馆一楼报告厅",
        "organizer": "图书馆 · 地方文献部",
        "days_from_now": 5,
        "duration_hours": 2,
        "content": (
            "闽南红砖厝以红砖红瓦、燕尾脊与出砖入石著称，是闽南地区最具辨识度的民居形式。\n\n"
            "本次讲座将结合本馆地方文献特藏中的测绘图纸与老照片，讲解红砖厝的空间格局、"
            "装饰题材与聚族而居的社会意涵，并演示如何通过图书馆特藏数字人文平台检索相关文献。\n\n"
            "主讲人：地方文献部特聘研究员\n地点：图书馆一楼报告厅\n参与方式：免预约，座位先到先得。"
        ),
    },
    {
        "slug": "nanyin-workshop",
        "title": "南音工乂谱入门工作坊",
        "summary": "以馆藏南音音像资料为例，讲解工乂谱的读法与南音的乐器组合。",
        "kind": "培训",
        "location": "图书馆三楼多功能室",
        "organizer": "图书馆 · 阅读推广部",
        "days_from_now": 12,
        "duration_hours": 3,
        "content": (
            "南音被誉为「中国音乐史上的活化石」，2009 年列入联合国教科文组织人类非物质文化遗产名录。\n\n"
            "工作坊将以本馆收藏的南音音像资料为素材，讲解工乂谱的记谱方式、"
            "上四管与下四管的乐器组合，并安排现场试奏体验。\n\n"
            "适合零基础参加。名额 30 人，需提前报名。"
        ),
    },
    {
        "slug": "minnan-dialect-reading",
        "title": "闽南语童谣亲子共读会",
        "summary": "用闽南语念童谣、讲故事，面向 4–8 岁儿童与家长。",
        "kind": "读书会",
        "location": "图书馆二楼少儿区",
        "organizer": "图书馆 · 少儿服务部",
        "days_from_now": 20,
        "duration_hours": 1,
        "content": (
            "闽南语童谣承载着地方的生活经验与语言节奏。本次共读会选取《天乌乌》《西北雨》等"
            "耳熟能详的童谣，由志愿者带领亲子共读，并配合简单的手作活动。\n\n"
            "对象：4–8 岁儿童及家长（1 名儿童限 1 名家长陪同）。\n名额 20 组家庭。"
        ),
    },
    {
        "slug": "special-collection-exhibition",
        "title": "特藏撷英：闽南地方文献展",
        "summary": "展出本馆闽南地方文献特藏中的方志、族谱与老照片。",
        "kind": "展览",
        "location": "图书馆四楼特藏阅览室",
        "organizer": "图书馆 · 特藏部",
        "days_from_now": -3,
        "duration_hours": 24 * 30,
        "content": (
            "本次展览从本馆闽南地方文献特藏中遴选方志、族谱、契约文书与老照片共六十余件，"
            "按「山川」「宗族」「生计」「信仰」四个单元陈列。\n\n"
            "展期一个月，免费参观。特藏阅览室开放时间：周一至周五 9:00–17:00。"
        ),
    },
    {
        "slug": "library-orientation",
        "title": "新生入馆教育：如何用好图书馆",
        "summary": "面向新生的图书馆资源与检索技能入门。",
        "kind": "培训",
        "location": "图书馆一楼培训教室",
        "organizer": "图书馆 · 信息素养教研室",
        "days_from_now": 2,
        "duration_hours": 1,
        "content": (
            "介绍图书馆的空间布局、借阅规则、电子资源与检索技巧，"
            "并演示如何用智能馆员助手快速找到一本书的架位。\n\n"
            "每场 50 人，按院系分批进行。"
        ),
    },
    {
        "slug": "reading-marathon",
        "title": "周末阅读马拉松",
        "summary": "连续四小时的沉浸式阅读，图书馆提供场地与茶点。",
        "kind": "竞赛",
        "location": "图书馆二楼中庭",
        "organizer": "图书馆 · 阅读推广部",
        "days_from_now": 9,
        "duration_hours": 4,
        "content": (
            "放下手机，带一本想读很久却没时间读的书，和一群人一起安静读完它。\n\n"
            "现场提供茶点与便签，读完可自愿留下 200 字以内的短评，"
            "优秀短评将发布在图书馆活动中心。\n\n"
            "名额 60 人，需提前报名。"
        ),
    },
]


async def seed_activities(session: AsyncSession, manifest: dict) -> list[int]:
    """写入/更新演示活动"""
    now = now_local_naive()
    ids: list[int] = []
    for spec in ACTIVITIES:
        start = (now + timedelta(days=spec["days_from_now"])).replace(
            hour=9 if spec["duration_hours"] < 5 else 8,
            minute=30,
            second=0,
            microsecond=0,
        )
        end = start + timedelta(hours=spec["duration_hours"])
        source_url = f"{DEMO_URL_PREFIX}activity:{spec['slug']}"
        row = {
            "title": spec["title"],
            "summary": spec["summary"],
            "content": spec["content"],
            "content_raw": spec["content"],
            "start_at": start,
            "end_at": end,
            "all_day": spec["duration_hours"] >= 24,
            "location": spec["location"],
            "organizer": spec["organizer"],
            "kind": spec["kind"],
            "source": "manual",
            "source_url": source_url,
            "status": "published",
            "refine_status": "done",
            "refine_provider": "demo",
            "refine_notes": "演示活动数据，字段由脚本生成",
        }
        existing = (
            await session.execute(
                select(Activity).where(Activity.source_url == source_url)
            )
        ).scalar_one_or_none()
        if existing is None:
            activity = Activity(**row)
            session.add(activity)
            await session.flush()
            ids.append(activity.id)
        else:
            for key, value in row.items():
                setattr(existing, key, value)
            ids.append(existing.id)
    await session.commit()
    print(f"  活动：{len(ids)} 条（已发布）")
    manifest["activity_ids"] = ids
    return ids


# 三、社区 / 兴趣图谱

# 关键词 -> 社群。关键词要能命中演示用户的偏好标签或特藏标题
COMMUNITY_THEMES = [
    (
        "闽南文化研习社",
        "闽南地方文献与民俗",
        ["闽南", "闽南语", "南音", "梨园戏", "鼓浪屿", "土楼", "泉州", "厦门", "漳州"],
    ),
    (
        "海洋与环境读书会",
        "海洋科学、环境与生态",
        ["海洋", "环境", "生态", "水产", "气候"],
    ),
    (
        "医学与生命科学小组",
        "医学、免疫与生命科学",
        ["医学", "免疫", "疫苗", "生物", "临床"],
    ),
    (
        "工程技术研读会",
        "工程、材料与信息技术",
        ["工程", "材料", "计算机", "算法", "网络", "电子"],
    ),
    ("经济与管理沙龙", "经济、管理与金融", ["经济", "管理", "金融", "会计", "市场"]),
    ("文史哲经典共读", "文学、历史与哲学", ["文学", "历史", "哲学", "小说", "诗"]),
]


async def seed_theme_interests(
    session: AsyncSession, demo_user_ids: list[int], manifest: dict
) -> None:
    """给演示用户写社群主题兴趣标签，使轻量档用户也能匹配社群"""
    if not demo_user_ids:
        return

    rng = random.Random(SEED + 2)
    rows: list[UserPreferenceTag] = []
    assigned: dict[int, list[str]] = {}

    for user_id in demo_user_ids:
        # 挑 1-2 个主题，保证每个主题都会有人（前两个主题先各分一轮）
        themes = rng.sample(COMMUNITY_THEMES, k=rng.choice([1, 1, 2]))
        tags: list[str] = []
        for _name, _theme, keywords in themes:
            tags.extend(rng.sample(keywords, k=min(2, len(keywords))))
        tags = list(dict.fromkeys(tags))  # 去重且保序
        assigned[user_id] = tags
        for tag in tags:
            rows.append(
                UserPreferenceTag(
                    user_id=user_id,
                    tag=tag,
                    weight=rng.randint(2, 5),
                    source="explicit",
                )
            )

    if not rows:
        return

    # 唯一约束是 (user_id, tag)：先删掉同样的组合，避免第二次运行时冲突
    existing = {
        (row.user_id, row.tag)
        for row in (
            await session.execute(
                select(UserPreferenceTag.user_id, UserPreferenceTag.tag).where(
                    UserPreferenceTag.user_id.in_(demo_user_ids),
                    UserPreferenceTag.source == "explicit",
                )
            )
        ).all()
    }
    fresh = [r for r in rows if (r.user_id, r.tag) not in existing]
    session.add_all(fresh)
    await session.flush()

    manifest["theme_interest_tags"] = len(fresh)
    print(f"    主题兴趣标签 {len(fresh)} 条（覆盖 {len(assigned)} 个演示用户）")


async def seed_communities(
    session: AsyncSession, demo_user_ids: list[int], manifest: dict
) -> None:
    """按偏好标签把演示用户分进社群，亲和度按关键词命中率计算"""
    # 只读已写好的偏好标签，不读之后才会写的表，保证幂等
    tags_by_user: dict[int, list[str]] = {}
    if demo_user_ids:
        pref_rows = (
            await session.execute(
                select(UserPreferenceTag.user_id, UserPreferenceTag.tag).where(
                    UserPreferenceTag.user_id.in_(demo_user_ids)
                )
            )
        ).all()
        for user_id, tag in pref_rows:
            tags_by_user.setdefault(user_id, []).append(tag or "")

    group_ids: list[int] = []
    member_ids: list[int] = []
    for name, theme, keywords in COMMUNITY_THEMES:
        group = (
            await session.execute(
                select(CommunityGroup).where(CommunityGroup.name == name)
            )
        ).scalar_one_or_none()
        if group is None:
            group = CommunityGroup(
                name=name, theme=theme, keywords=keywords, member_count=0
            )
            session.add(group)
            await session.flush()
        else:
            group.theme = theme
            group.keywords = keywords
        group_ids.append(group.id)

        matched: list[tuple[int, float]] = []
        for user_id, tags in tags_by_user.items():
            blob = " ".join(tags)
            hits = sum(1 for kw in keywords if kw in blob)
            if hits:
                # 命中越多亲和度越高，并压到 [0.35, 0.95] 这个像样的区间
                affinity = min(0.35 + hits * 0.12, 0.95)
                matched.append((user_id, affinity))
        for user_id, affinity in matched[:40]:
            exists = (
                await session.execute(
                    select(CommunityMember.id).where(
                        CommunityMember.group_id == group.id,
                        CommunityMember.user_id == user_id,
                    )
                )
            ).scalar_one_or_none()
            if exists is None:
                member = CommunityMember(
                    group_id=group.id, user_id=user_id, affinity=f"{affinity:.3f}"
                )
                session.add(member)
                await session.flush()
                member_ids.append(member.id)
        group.member_count = (
            await session.execute(
                select(func.count())
                .select_from(CommunityMember)
                .where(CommunityMember.group_id == group.id)
            )
        ).scalar_one()

    await session.commit()
    total_members = (
        await session.execute(select(func.count()).select_from(CommunityMember))
    ).scalar_one()
    print(f"  社区：{len(group_ids)} 个社群，{total_members} 条成员关系")
    manifest["community_group_ids"] = group_ids
    manifest["community_member_ids"] = member_ids


# 四、虚拟策展

CURATED_EXHIBITIONS = BACKEND / "resources" / "curated_exhibitions.json"


def _load_exhibition_blueprints() -> list[dict]:
    """读取人工策展语料，缺失时返回空列表"""
    if not CURATED_EXHIBITIONS.exists():
        return []
    return json.loads(CURATED_EXHIBITIONS.read_text(encoding="utf-8"))


EXHIBITION_BLUEPRINTS = _load_exhibition_blueprints()


async def seed_exhibitions(session: AsyncSession, manifest: dict) -> None:
    """按人工策展语料重建 demo 展线，不调用模型"""
    all_items = (
        (
            await session.execute(
                select(SpecialCollectionItem)
                .where(
                    or_(
                        SpecialCollectionItem.status.is_(None),
                        SpecialCollectionItem.status != "archived",
                    )
                )
                .order_by(SpecialCollectionItem.id)
            )
        )
        .scalars()
        .all()
    )
    if not all_items or not EXHIBITION_BLUEPRINTS:
        print("  策展：特藏或策展语料为空，跳过")
        return

    by_title: dict[str, list[SpecialCollectionItem]] = {}
    for item in all_items:
        by_title.setdefault(item.title or "", []).append(item)

    exhibition_ids: list[int] = []
    stop_ids: list[int] = []

    for blueprint in EXHIBITION_BLUEPRINTS:
        used_item_ids: set[int] = set()
        stops_payload: list[dict] = []
        sections: list[dict] = []
        for section_index, section in enumerate(blueprint.get("sections") or []):
            stop_orders: list[int] = []
            for spec in section.get("items") or []:
                title = str(spec.get("title") or "").strip()
                candidates = by_title.get(title, [])
                needle = str(spec.get("description_contains") or "").strip()
                if needle:
                    candidates = [
                        item
                        for item in candidates
                        if needle in (item.description or "")
                    ]
                item = next(
                    (row for row in candidates if row.id not in used_item_ids), None
                )
                if item is None:
                    continue
                used_item_ids.add(item.id)
                stops_payload.append(
                    {
                        "item_id": item.id,
                        "title": title,
                        "caption": str(spec.get("caption") or "").strip(),
                        "order": len(stops_payload),
                        "section_index": section_index,
                    }
                )
                stop_orders.append(len(stops_payload))
            if stop_orders:
                sections.append(
                    {
                        "title": str(
                            section.get("title") or f"第 {section_index + 1} 章"
                        ).strip(),
                        "description": str(section.get("description") or "").strip(),
                        "stop_orders": stop_orders,
                    }
                )

        if len(stops_payload) < 3:
            continue

        payload = {
            "title": blueprint["title"],
            "subtitle": blueprint.get("subtitle"),
            "period": blueprint.get("period"),
            "curator": blueprint.get("curator") or "图书馆特藏部",
            "theme": blueprint.get("theme"),
            "description": blueprint.get("description"),
            "narrative": blueprint.get("narrative"),
            "stops": stops_payload,
            "sections": sections,
            "tags": blueprint.get("tags") or [],
            "graph_nodes": blueprint.get("graph_nodes") or [],
            "layout": blueprint.get("layout") or {},
            "sources": blueprint.get("sources") or [],
            "provider": DEMO_PROVIDER,
            "status": "published",
        }
        existing = (
            await session.execute(
                select(Exhibition).where(
                    Exhibition.title == blueprint["title"],
                    Exhibition.provider == DEMO_PROVIDER,
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            exhibition = Exhibition(**payload)
            session.add(exhibition)
            await session.flush()
        else:
            exhibition = existing
            for key, value in payload.items():
                setattr(exhibition, key, value)
            await session.execute(
                delete(ExhibitionStop).where(
                    ExhibitionStop.exhibition_id == exhibition.id
                )
            )
        exhibition_ids.append(exhibition.id)

        for index, stop in enumerate(stops_payload):
            row = ExhibitionStop(
                exhibition_id=exhibition.id,
                item_id=stop["item_id"],
                order_index=index,
                section_index=stop["section_index"],
                title=stop["title"],
                caption=stop["caption"],
            )
            session.add(row)
            await session.flush()
            stop_ids.append(row.id)

    await session.commit()

    # 清理不在当前语料里的旧 demo 展线，只动 provider=demo 的行
    stale = (
        (
            await session.execute(
                select(Exhibition.id).where(
                    Exhibition.provider == DEMO_PROVIDER,
                    Exhibition.id.notin_(exhibition_ids or [0]),
                )
            )
        )
        .scalars()
        .all()
    )
    if stale:
        await session.execute(
            delete(ExhibitionStop).where(ExhibitionStop.exhibition_id.in_(stale))
        )
        await session.execute(delete(Exhibition).where(Exhibition.id.in_(stale)))
        await session.commit()

    all_exhibition_ids = list(
        (
            await session.execute(
                select(Exhibition.id).where(Exhibition.provider == DEMO_PROVIDER)
            )
        )
        .scalars()
        .all()
    )
    all_stop_ids = (
        (
            await session.execute(
                select(ExhibitionStop.id).where(
                    ExhibitionStop.exhibition_id.in_(all_exhibition_ids or [0])
                )
            )
        )
        .scalars()
        .all()
        if all_exhibition_ids
        else []
    )
    print(f"  策展：{len(all_exhibition_ids)} 条展线，{len(all_stop_ids)} 个停靠点")
    manifest["exhibition_ids"] = list(all_exhibition_ids)
    manifest["exhibition_stop_ids"] = list(all_stop_ids)


# 五、阅读推广

PROMOTION_BLUEPRINTS = [
    {
        "kind": "review",
        "title": "馆藏推介：《闽南红砖厝》",
        "book_title": "闽南红砖厝",
        "content": (
            "闽南红砖厝的红，不只是颜色。燕尾脊的两端翘起，是为了排走雨水，"
            "也是一种向天空伸展的姿态；出砖入石的墙面，则是把地震留下的碎砖重新砌回墙里。\n\n"
            "这本书把建筑放回它所在的聚落与宗族关系里讲，配了大量实测图与老照片。"
            "如果你对闽南的民居、聚落或宗族有兴趣，它会是一个很好的起点。\n\n"
            "索书号可在一楼检索区查询；也可在图书馆特藏数字人文平台检索相关地方文献。"
        ),
    },
    {
        "kind": "recommendation",
        "title": "本周书单：从海洋看闽南",
        "book_title": None,
        "content": (
            "闽南的Many面都与海洋有关：生计、信仰、迁徙、方言。本周推荐三本从海洋切入的书。\n\n"
            "第一本讲海洋生物与渔业资源，适合想了解闽南沿海自然环境的读者；"
            "第二本讲海上贸易与华侨网络，把闽南放进更大的区域史里看；"
            "第三本是一本海洋主题的科普读物，读起来最轻松。\n\n"
            "三本均可在图书馆借阅，馆藏位置见图书检索页。"
        ),
    },
    {
        "kind": "activity",
        "title": "阅读活动策划：闽南语童谣共读",
        "book_title": None,
        "content": (
            "活动目标：让 4–8 岁儿童在游戏中接触闽南语的声音与节奏。\n\n"
            "流程建议：\n"
            "1. 暖场（10 分钟）：用《天乌乌》的音频让孩子先听一遍；\n"
            "2. 共读（20 分钟）：逐句带读，配合手势；\n"
            "3. 手作（20 分钟）：画出童谣里的动物；\n"
            "4. 借阅（10 分钟）：引导家长借阅闽南语童谣绘本。\n\n"
            "所需材料：音响、绘本 20 册、画纸与蜡笔。建议由 2 名志愿者协助。"
        ),
    },
]


async def seed_promotions(session: AsyncSession, manifest: dict) -> None:
    """写入演示阅读推广"""
    existing_titles = set(
        (
            await session.execute(
                select(ReadingPromotion.title).where(
                    ReadingPromotion.provider == DEMO_PROVIDER
                )
            )
        )
        .scalars()
        .all()
    )
    ids: list[int] = []
    for blueprint in PROMOTION_BLUEPRINTS:
        if blueprint["title"] in existing_titles:
            continue
        promo = ReadingPromotion(
            kind=blueprint["kind"],
            title=blueprint["title"],
            book_title=blueprint["book_title"],
            content=blueprint["content"],
            provider=DEMO_PROVIDER,
        )
        session.add(promo)
        await session.flush()
        ids.append(promo.id)
    await session.commit()
    # 记录全部 demo 推广的 id，避免 manifest 被覆盖成空列表
    manifest["promotion_ids"] = list(
        (
            await session.execute(
                select(ReadingPromotion.id).where(
                    ReadingPromotion.provider == DEMO_PROVIDER
                )
            )
        )
        .scalars()
        .all()
    )
    print(f"  阅读推广：新增 {len(ids)} 条，当前共 {len(manifest['promotion_ids'])} 条")


# 六、助手长期记忆

MEMORY_TEMPLATES = [
    (
        "preference",
        "favorite_subject",
        {"value": "闽南地方文献与海洋科学", "source": "seed_demo"},
    ),
    (
        "persistent",
        "reading_habit",
        {"value": "偏好纸质书，通常在晚上阅读", "source": "seed_demo"},
    ),
    (
        "short_term",
        "recent_query",
        {"value": "在找关于闽南红砖厝的资料", "source": "seed_demo"},
    ),
]


async def seed_memory(
    session: AsyncSession, demo_user_ids: list[int], manifest: dict
) -> None:
    """给演示用户写入记忆与偏好，namespace 遵循 `memory_store` 约定"""
    if not demo_user_ids:
        print("  助手记忆：没有演示用户，跳过")
        return
    rng = random.Random(SEED + 1)
    ids: list[int] = []
    entries: list[UserMemoryEntry] = []
    # 只给一部分用户写，更接近真实使用情况
    for user_id in rng.sample(demo_user_ids, k=min(len(demo_user_ids), 25)):
        for context_type, key, value in MEMORY_TEMPLATES:
            namespace = (
                f"users/{user_id}/preferences"
                if context_type == "preference"
                else f"users/{user_id}/context/{context_type}"
            )
            existing = (
                await session.execute(
                    select(UserMemoryEntry).where(
                        UserMemoryEntry.user_id == user_id,
                        UserMemoryEntry.namespace == namespace,
                        UserMemoryEntry.key == key,
                    )
                )
            ).scalar_one_or_none()
            if existing is None:
                entry = UserMemoryEntry(
                    user_id=user_id, namespace=namespace, key=key, value=value
                )
                session.add(entry)
                await session.flush()
                ids.append(entry.id)
                entries.append(entry)
    await session.commit()
    covered = (
        len({entry.namespace.split("/")[1] for entry in entries}) if entries else 0
    )
    print(f"  助手记忆：新增 {len(ids)} 条，覆盖 {covered} 个用户")
    manifest["memory_ids"] = ids


# 七、演示用户 / 图书 / 借阅（复用 generate_demo_data）


async def seed_users_and_books(
    session: AsyncSession, students: int, borrowings: int, manifest: dict
) -> list[int]:
    """造演示用户、借阅、偏好标签与推荐记录，复用 `generate_demo_data`

    Args:
        students: 学生列表
        borrowings: 借阅记录集合
        manifest: 数据清单"""
    rng = random.Random(SEED)
    try:
        db = sqlite3.connect(str(DB_PATH))
        db.execute("PRAGMA temp_store=MEMORY")
        departments, pools = load_reference(db)
        db.close()
    except sqlite3.Error as exc:
        print(f"  ** 读取参考数据失败（{exc}）—— 跳过用户与借阅")
        return []

    if not pools:
        print("  ** 参考书池为空 —— 借阅记录需要真实馆藏，跳过")
        return []

    user_specs = make_profile(rng, make_users(rng, students, departments), pools)
    existing = set(
        (
            await session.execute(
                select(User.username).where(
                    User.username.like(DEMO_USERNAME_PATTERN, escape="\\")
                )
            )
        )
        .scalars()
        .all()
    )
    created = 0
    for spec in user_specs:
        if spec["username"] in existing:
            continue
        # 关键字参数必须与 User 模型逐一对应，不传模型没有的键
        session.add(
            User(
                username=spec["username"],
                password_hash=get_password_hash(DEMO_PASSWORD),
                full_name=spec.get("full_name"),
                department=spec.get("department"),
                major=spec.get("major"),
                grade=spec.get("grade"),
                role="student",
            )
        )
        created += 1
    await session.commit()
    print(f"  用户：新增 {created} 个（前缀 {DEMO_PREFIX}，密码 {DEMO_PASSWORD}）")

    rows = (
        await session.execute(
            select(User.id, User.username).where(
                User.username.like(DEMO_USERNAME_PATTERN, escape="\\")
            )
        )
    ).all()
    id_by_name = {name: uid for uid, name in rows}
    demo_user_ids = [uid for uid, _ in rows]

    # 已经有借阅就不重复叠加 —— 幂等
    already = (
        (
            await session.execute(
                select(func.count())
                .select_from(BorrowingRecord)
                .where(BorrowingRecord.user_id.in_(demo_user_ids))
            )
        ).scalar_one()
        if demo_user_ids
        else 0
    )
    if already:
        print(f"  借阅：已存在 {already:,} 条，跳过")
        manifest["demo_user_ids"] = demo_user_ids
        return demo_user_ids

    today = now_local_naive().date()
    total_loans = 0
    total_tags = 0
    total_recs = 0
    for spec in user_specs:
        user_id = id_by_name.get(spec["username"])
        if user_id is None:
            continue
        spec["id"] = user_id

        loan_rows = make_borrowings(rng, spec, borrowings, today, pools)
        if loan_rows:
            await session.execute(
                BorrowingRecord.__table__.insert(),
                [
                    {
                        k: v
                        for k, v in row.items()
                        if k not in ("book_title", "category")
                    }
                    for row in loan_rows
                ],
            )
            total_loans += len(loan_rows)

        tag_rows = derive_tags(loan_rows, rng)
        if tag_rows:
            await session.execute(
                UserPreferenceTag.__table__.insert(),
                [
                    {
                        "user_id": user_id,
                        "tag": tag["tag"],
                        "weight": tag["weight"],
                        "source": tag["source"],
                    }
                    for tag in tag_rows
                ],
            )
            total_tags += len(tag_rows)

        primary = (spec.get("persona") or {}).get("primary") or []
        recs = []
        for _ in range(rng.randint(2, 5)):
            picked = [
                b["title"]
                for category in primary[:2]
                for b in rng.sample(pools[category], k=min(3, len(pools[category])))
            ]
            recs.append(
                {
                    "user_id": user_id,
                    "query_context": rng.choice(
                        [
                            "找几本专业相关的书",
                            "想看点轻松的",
                            "准备考研",
                            "毕业论文选题",
                        ]
                    ),
                    "keywords_used": json.dumps(primary[:2], ensure_ascii=False),
                    "recommended_books": json.dumps(picked, ensure_ascii=False),
                    "accepted": rng.random() < 0.55,
                }
            )
        if recs:
            await session.execute(RecommendationRecord.__table__.insert(), recs)
            total_recs += len(recs)

    await session.commit()
    print(f"  借阅：{total_loans:,} 条")
    print(f"  偏好标签：{total_tags:,} 条")
    print(f"  推荐记录：{total_recs:,} 条")
    manifest["demo_user_ids"] = demo_user_ids
    return demo_user_ids


# 八、重置


async def reset(session: AsyncSession, manifest: dict) -> None:
    """只删本脚本造的数据，按标记或归属认人，绝不用宽条件"""
    removed = {}

    async def drop(label: str, stmt):
        result = await session.execute(stmt)
        removed[label] = result.rowcount or 0

    # 优先按标记删除，manifest 只作补充
    await drop(
        "阅读推广",
        delete(ReadingPromotion).where(ReadingPromotion.provider == DEMO_PROVIDER),
    )

    demo_exhibition_ids = (
        (
            await session.execute(
                select(Exhibition.id).where(Exhibition.provider == DEMO_PROVIDER)
            )
        )
        .scalars()
        .all()
    )
    if demo_exhibition_ids:
        await drop(
            "展线停靠点",
            delete(ExhibitionStop).where(
                ExhibitionStop.exhibition_id.in_(demo_exhibition_ids)
            ),
        )
        await drop(
            "展线", delete(Exhibition).where(Exhibition.id.in_(demo_exhibition_ids))
        )
    if ids := manifest.get("exhibition_stop_ids"):
        await drop(
            "展线停靠点(manifest)",
            delete(ExhibitionStop).where(ExhibitionStop.id.in_(ids)),
        )
    if ids := manifest.get("exhibition_ids"):
        await drop("展线(manifest)", delete(Exhibition).where(Exhibition.id.in_(ids)))

    demo_group_ids = (
        (
            await session.execute(
                select(CommunityGroup.id).where(
                    CommunityGroup.name.in_([name for name, _, _ in COMMUNITY_THEMES])
                )
            )
        )
        .scalars()
        .all()
    )
    if demo_group_ids:
        await drop(
            "社群成员",
            delete(CommunityMember).where(CommunityMember.group_id.in_(demo_group_ids)),
        )
        await drop(
            "社群", delete(CommunityGroup).where(CommunityGroup.id.in_(demo_group_ids))
        )

    # 特藏与活动按 `source_url` 前缀认人，因此即使 manifest 丢了也能删干净
    await drop(
        "活动",
        delete(Activity).where(
            Activity.source_url.like(f"{DEMO_URL_PREFIX}activity:%")
        ),
    )
    # 三元组按 item_id 归属删除，必须先于特藏条目删除
    demo_item_ids = select(SpecialCollectionItem.id).where(
        SpecialCollectionItem.source_url.like(f"{DEMO_URL_PREFIX}%")
    )
    vector_ids = (await session.execute(demo_item_ids)).scalars().all()
    for item_id in vector_ids:
        try:
            await asyncio.to_thread(
                RAGService.delete_entry_vectors, item_id, SPECIAL_COLLECTION_CHROMA
            )
        except Exception as exc:
            logger.warning("清理解除 demo 条目的向量失败 %s: %s", item_id, exc)
    await drop(
        "demo 三元组",
        delete(KnowledgeTriple).where(KnowledgeTriple.item_id.in_(demo_item_ids)),
    )
    # 特藏覆盖整个 demo: 家族（wikidata 与 curated）
    await drop(
        "特藏",
        delete(SpecialCollectionItem).where(
            SpecialCollectionItem.source_url.like(f"{DEMO_URL_PREFIX}%")
        ),
    )

    # 先清依赖表再删用户，避免外键约束拒绝删除
    user_ids = (
        (
            await session.execute(
                select(User.id).where(
                    User.username.like(DEMO_USERNAME_PATTERN, escape="\\")
                )
            )
        )
        .scalars()
        .all()
    )
    if user_ids:
        for label, model in (
            ("推荐记录", RecommendationRecord),
            ("偏好标签", UserPreferenceTag),
            ("助手记忆(按用户)", UserMemoryEntry),
            ("借阅记录", BorrowingRecord),
            ("社群成员(按用户)", CommunityMember),
        ):
            await drop(label, delete(model).where(model.user_id.in_(user_ids)))

        # 消息 -> 会话 是外键链，消息必须先删
        session_ids = (
            (
                await session.execute(
                    select(ChatSession.id).where(ChatSession.user_id.in_(user_ids))
                )
            )
            .scalars()
            .all()
        )
        if session_ids:
            await drop(
                "对话消息",
                delete(ChatMessage).where(ChatMessage.session_id.in_(session_ids)),
            )
            await drop(
                "对话会话", delete(ChatSession).where(ChatSession.id.in_(session_ids))
            )

        # created_by 是软引用，不阻止删除，但会留下悬空 id
        await drop(
            "活动(按创建者)", delete(Activity).where(Activity.created_by.in_(user_ids))
        )
        await drop(
            "展线(按创建者)",
            delete(Exhibition).where(Exhibition.created_by.in_(user_ids)),
        )
        await drop(
            "阅读推广(按创建者)",
            delete(ReadingPromotion).where(ReadingPromotion.created_by.in_(user_ids)),
        )
        await drop("用户", delete(User).where(User.id.in_(user_ids)))

    await session.commit()
    print("  已删除：")
    for label, count in removed.items():
        if count:
            print(f"    {label:<16} {count}")
    return removed


# 入口


def build_parser() -> argparse.ArgumentParser:
    """构建命令行参数解析器"""
    parser = argparse.ArgumentParser(
        description="把每个功能都填满演示数据",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--reset", action="store_true", help="只删除本脚本造的演示数据")
    parser.add_argument(
        "--dry-run", action="store_true", help="只报告将写入多少数据，不落库"
    )
    parser.add_argument(
        "--students", type=int, default=60, help="演示用户数（默认 60）"
    )
    parser.add_argument(
        "--borrowings", type=int, default=40, help="每位用户的借阅数（默认 40）"
    )
    parser.add_argument(
        "--skip-vectors", action="store_true", help="跳过向量索引（需要 Ollama）"
    )
    parser.add_argument("--verbose", action="store_true")
    return parser


async def run(args: argparse.Namespace) -> int:
    """执行播种或重置"""
    # 全新克隆的库可能一张表都没有 —— 先建表，再谈填充
    await init_database()

    manifest = load_manifest()

    async with async_session() as session:
        if args.reset:
            print("重置演示数据…")
            await reset(session, manifest)
            save_manifest({})
            return 0

        fixture = load_fixture()
        rows = build_special_rows(fixture)
        print("填充演示数据…")
        print(f"  语料来源：{fixture.get('source')}（{fixture.get('license')}）")

        if args.dry_run:
            print(f"  [dry-run] 将写入特藏 {len(rows)} 条、活动 {len(ACTIVITIES)} 条、")
            print(
                f"            社群 {len(COMMUNITY_THEMES)} 个、展线 {len(EXHIBITION_BLUEPRINTS)} 条、"
            )
            print(f"            阅读推广 {len(PROMOTION_BLUEPRINTS)} 条")
            return 0

        # 人工整理语料：先自校验依据，再与抓取语料一起写入
        curated = load_curated()
        if curated:
            problems = validate_curated(curated)
            if problems:
                print("  ** 人工语料的依据校验未通过，已中止（未写入任何内容）：")
                for problem in problems[:8]:
                    print(f"     {problem}")
                return 1
            print(f"  人工语料：{len(curated)} 条，依据自校验通过")
            await merge_legacy_curated_duplicates(session, curated)

        # 同名条目保留人工整理的那条，避免两张同名卡片
        curated_titles = {
            _normalize(entry.get("title")) for entry in curated if entry.get("title")
        }
        if curated_titles:
            before = len(rows)
            rows = [
                row
                for row in rows
                if _normalize(row.get("title")) not in curated_titles
            ]
            if before != len(rows):
                print(f"  跳过 {before - len(rows)} 条与人工语料同名的抓取条目")

        all_rows = rows + build_curated_rows(curated)
        ids = await seed_special(session, all_rows, manifest)

        # 两个来源的 id 映射分开算：抓取的认 qid，人工的认 key
        qid_by_item: dict[str, int] = {}
        key_by_item: dict[str, int] = {}
        for item_id, row in zip(ids, all_rows, strict=False):
            marker = row["source_url"]
            if marker.startswith(f"{DEMO_URL_PREFIX}curated:"):
                key_by_item[marker.rsplit(":", 1)[-1]] = item_id
            else:
                qid_by_item[marker.rsplit(":", 1)[-1]] = item_id

        triples = build_triples(fixture, qid_by_item)
        triples += build_curated_triples(curated, key_by_item)
        await seed_triples(session, triples, manifest)

        await seed_activities(session, manifest)

        demo_user_ids = await seed_users_and_books(
            session, args.students, args.borrowings, manifest
        )

        # 必须在 seed_communities 之前：社群成员是按偏好标签匹配出来的
        await seed_theme_interests(session, demo_user_ids, manifest)
        await seed_communities(session, demo_user_ids, manifest)
        await seed_exhibitions(session, manifest)
        await seed_promotions(session, manifest)
        await seed_memory(session, demo_user_ids, manifest)

    save_manifest(manifest)
    print()
    print("完成。接下来：")
    print(
        "  1. 重建图谱统计：在特藏页点「重新抽取关系」或调用 POST /special-collections/graph/rebuild"
    )
    if not args.skip_vectors:
        print(
            "  2. 建立向量索引：POST /special-collections/reindex（需要 Ollama 提供嵌入）"
        )
    print(f"  清理演示数据： {pathlib.Path(__file__).name} --reset")
    return 0


def main() -> int:
    """入口：解析参数并运行播种"""
    args = build_parser().parse_args()
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING)
    try:
        return asyncio.run(run(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
