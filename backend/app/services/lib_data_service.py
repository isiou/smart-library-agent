"""图书馆开放数据导入（大赛附件《图书馆开放数据文档说明》）。

第一个落地数据集是学者库（39,861 篇论文，2011–2020），映射为「红树学人档案」特藏
+ 知识图谱。

三元组直接由字段生成，不调用 LLM：这张表的字段本身就是结构化关系，作者、作者单位、
期刊、发表日期都是独立列。与 `special_collection_service` 那条「正文 -> LLM 抽三元组」
的路径相比：

  - 零 token 成本、零幻觉，关系本来就写在数据里；
  - 完全确定性，可重复执行；
  - `source_span` 记录原始字段值，溯源是精确的而不是模型回忆的。

LLM 抽取保留给非结构化语料（公众号文章、PDF 正文）。

两个解析陷阱（由 `tests/test_lib_data.py` 锁住）：

  - 机构名在方括号之后，不在括号内。作者单位形如
    `[Guo, Weidong; Yang, Liyang] Xiamen Univ, State Key Lab Marine Environm Sci, ...;
    [Stedmon, Colin A.] Aarhus Univ, Dept Marine Ecol, ...`，
    方括号里是作者名，机构紧随其后。按括号内提取会把作者当成机构收进图谱，
    榜单出来全是 `Lin, Boqiang`、`Liu, Qing Huo` 这类名字。
  - 「论文分类」是文献类型（Article / Review / Proceedings Paper / Editorial Material
    等 34 种），不是学科分类。这张表没有学科分类字段，学科维度只能从期刊名或关键词
    另取，不要把它当成学科写进图谱。

幂等：`source_url = "libdata:scholar:<规范化学者名>"` 是稳定外部键，重复运行是更新
而不是重复插入；三元组按 item 整体替换（先删后建），不会累积近似重复。
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete, select

from app.database.models import KnowledgeTriple, SpecialCollectionItem


logger = logging.getLogger(__name__)

# 特藏类别：红树学人档案
COLLECTION_TYPE = "hongshu"
# 外部键前缀，用于幂等
EXTERNAL_KEY_PREFIX = "libdata:scholar:"

# `[作者名列表] 机构; [作者名] 机构; ...` —— 机构是 `]` 之后到下一个 `;` 之前的内容
_AFFILIATION_RE = re.compile(r"\[[^\]]*\]\s*([^;]+)")

# 学者名形如 "Guo, Weidong" / "Lin, Boqiang" / "Wang, Y"
_AUTHOR_SPLIT_RE = re.compile(r"[;；]")


# 字段解析（纯函数，便于测试）


def parse_authors(raw: str) -> list[str]:
    """按分号切分作者列表。

    格式是 `"Guo, W. D.; Yang, L. Y.; Hong, H. S."` —— 每个名字内部也有逗号，
    所以分隔符只能是 `;`。
    """
    if not raw:
        return []
    out: list[str] = []
    for part in _AUTHOR_SPLIT_RE.split(raw):
        name = part.strip().rstrip(".").strip()
        # 明显的噪声直接丢掉，不要拿它去建图谱节点。
        if not name or len(name) > 60:
            continue
        out.append(name)
    return out


def parse_affiliations(raw: str) -> list[str]:
    """从作者单位字符串里提取机构名。

    取每个 `[...]` 块之后的文本，并截到首个逗号为止的机构名。方括号里装的是作者名，
    不是机构 —— 见模块 docstring 的陷阱一。
    """
    if not raw:
        return []

    out: list[str] = []
    for match in _AFFILIATION_RE.finditer(raw):
        # 形如 "Xiamen Univ, State Key Lab..., Xiamen 361005, China" -> 取 "Xiamen Univ"
        org = match.group(1).strip()
        if not org:
            continue
        org = org.split(",")[0].strip().rstrip(".").strip()
        # 防止把方括号里的作者名单当成机构收进来。
        if not org or len(org) > 80 or len(org) < 2:
            continue
        if org not in out:
            out.append(org)
    return out


def normalize_author(name: str) -> str:
    """用作幂等键的规范形式。

    忽略大小写与标点，避免 "Lin, Boqiang" 与 "LIN, BOQIANG" 变成两位学者。
    """
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", (name or "").lower())


def external_key_for(author: str) -> str:
    return f"{EXTERNAL_KEY_PREFIX}{normalize_author(author)}"


def parse_year(raw: str) -> str:
    """取类日期字符串的前四位数字，取不到返回 ''。"""
    match = re.match(r"\s*(\d{4})", raw or "")
    return match.group(1) if match else ""


# 记录模型


@dataclass
class Paper:
    title: str
    authors: list[str]
    institutions: list[str]
    journal: str
    doc_type: str
    year: str


@dataclass
class Scholar:
    """一位学人及其名下的论文。"""

    display_name: str
    papers: list[Paper] = field(default_factory=list)

    @property
    def institutions(self) -> list[str]:
        counter: Counter = Counter()
        for paper in self.papers:
            for inst in paper.institutions:
                counter[inst] += 1
        return [name for name, _ in counter.most_common(8)]

    @property
    def journals(self) -> list[str]:
        counter: Counter = Counter()
        for paper in self.papers:
            if paper.journal:
                counter[paper.journal] += 1
        return [name for name, _ in counter.most_common(8)]

    @property
    def years(self) -> list[str]:
        return sorted({p.year for p in self.papers if p.year})

    @property
    def doc_types(self) -> list[str]:
        return sorted({p.doc_type for p in self.papers if p.doc_type})


def build_content(scholar: Scholar, *, limit: int = 200) -> str:
    """把学者的论文列表渲染成条目正文。

    有上限：少数作者有 700 篇以上论文；正文是给展示与嵌入用的，不做穷尽存储。
    """
    lines = []
    for paper in scholar.papers[:limit]:
        bits = [paper.title or "(无题名)"]
        if paper.journal:
            bits.append(paper.journal)
        if paper.year:
            bits.append(paper.year)
        lines.append(" | ".join(bits))
    if len(scholar.papers) > limit:
        lines.append(f"…（另有 {len(scholar.papers) - limit} 篇未列出）")
    return "\n".join(lines)


def build_description(scholar: Scholar) -> str:
    years = scholar.years
    span = f"{years[0]}–{years[-1]}" if len(years) > 1 else (years[0] if years else "")
    parts = [f"共 {len(scholar.papers)} 篇论文"]
    if span:
        parts.append(f"发表年份 {span}")
    insts = scholar.institutions
    if insts:
        parts.append("主要单位：" + "、".join(insts[:3]))
    journals = scholar.journals
    if journals:
        parts.append("主要期刊：" + "、".join(journals[:3]))
    return "；".join(parts)


def build_triples(scholar: Scholar) -> list[dict[str, Any]]:
    """从结构化列生成图谱三元组（不调用 LLM）。

    产出的关系：

      - `学人 —任职于→ 机构`（person -> org）
      - `学人 —发表→ 论文`（person -> work）
      - `论文 —刊载于→ 期刊`（work -> work）
      - `论文 —发表日期→ 年份`（work -> time）

    `source_span` 记录的是原始字段值，所以每条边都溯源到源数据行，而不是模型的回忆。
    """
    triples: list[dict[str, Any]] = []
    me = scholar.display_name

    for inst in scholar.institutions:
        triples.append(
            {
                "subject": me,
                "predicate": "任职于",
                "object": inst,
                "subject_type": "person",
                "object_type": "org",
                "confidence": "high",
                "source_span": f"作者单位字段 → {inst}",
            }
        )

    for paper in scholar.papers:
        title = (paper.title or "").strip()
        if not title:
            continue
        triples.append(
            {
                "subject": me,
                "predicate": "发表",
                "object": title[:200],
                "subject_type": "person",
                "object_type": "work",
                "confidence": "high",
                "source_span": f"作者字段含「{me}」；论文题名：{title[:120]}",
            }
        )
        if paper.journal:
            triples.append(
                {
                    "subject": title[:200],
                    "predicate": "刊载于",
                    "object": paper.journal[:200],
                    "subject_type": "work",
                    "object_type": "work",
                    "confidence": "high",
                    "source_span": f"期刊名称字段 → {paper.journal}",
                }
            )
        if paper.year:
            triples.append(
                {
                    "subject": title[:200],
                    "predicate": "发表日期",
                    "object": paper.year,
                    "subject_type": "work",
                    "object_type": "time",
                    "confidence": "high",
                    "source_span": f"发表日期字段 → {paper.year}",
                }
            )

    return triples


# 读取 xlsx（流式，避免一次性载入内存）

SCHOLAR_COLUMNS = {
    "doc_type": "论文分类",
    "title": "论文题名",
    "authors": "作者",
    "affiliations": "作者单位",
    "journal": "期刊名称",
    "date": "发表日期",
}


def _cell(row: tuple, index: dict[str, int], key: str) -> str:
    """从一行原始 xlsx 里读出某个逻辑列。

    刻意做成模块级函数，而不是在读循环内部定义闭包：闭包按引用捕获 `row` / `index`，
    它「能用」只是因为恰好在下一轮重新绑定之前被调用（ruff B023）。
    """
    pos = index.get(SCHOLAR_COLUMNS[key])
    if pos is None or pos >= len(row) or row[pos] is None:
        return ""
    return str(row[pos]).strip()


def iter_scholar_rows(path, *, limit: int | None = None) -> Iterator[Paper]:
    """从学者库工作簿里流式产出 `Paper` 记录。"""
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = workbook[workbook.sheetnames[0]]
        index: dict[str, int] = {}
        yielded = 0

        for row_no, row in enumerate(sheet.iter_rows(values_only=True)):
            if row_no == 0:
                header = [str(c).strip() if c is not None else "" for c in row]
                index = {name: header.index(name) for name in header}
                missing = [col for col in SCHOLAR_COLUMNS.values() if col not in index]
                if missing:
                    raise ValueError(f"学者库缺少必需列: {missing}（实际列: {header}）")
                continue

            authors = parse_authors(_cell(row, index, "authors"))
            if not authors:
                continue

            yield Paper(
                title=_cell(row, index, "title"),
                authors=authors,
                institutions=parse_affiliations(_cell(row, index, "affiliations")),
                journal=_cell(row, index, "journal"),
                doc_type=_cell(row, index, "doc_type"),
                year=parse_year(_cell(row, index, "date")),
            )
            yielded += 1
            if limit is not None and yielded >= limit:
                return
    finally:
        workbook.close()


def group_by_scholar(papers: Iterable[Paper], *, min_papers: int) -> list[Scholar]:
    """按作者聚合论文，只保留论文数达到 `min_papers` 的作者。

    11.4 万个作者字符串里绝大多数是一次性合作者；学人档案只对持续发表的人有意义，
    这个下限同时也让知识图谱保持可读。
    """
    index: dict[str, Scholar] = {}
    for paper in papers:
        for author in paper.authors:
            key = normalize_author(author)
            if not key:
                continue
            scholar = index.get(key)
            if scholar is None:
                scholar = Scholar(display_name=author)
                index[key] = scholar
            scholar.papers.append(paper)

    return [s for s in index.values() if len(s.papers) >= min_papers]


# 导入


@dataclass
class ImportStats:
    scholars: int = 0
    created: int = 0
    updated: int = 0
    triples: int = 0
    embedded: int = 0
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "scholars": self.scholars,
            "created": self.created,
            "updated": self.updated,
            "triples": self.triples,
            "embedded": self.embedded,
            "errors": self.errors[:10],
            "error_count": len(self.errors),
        }


async def import_scholars(
    session_factory,
    scholars: list[Scholar],
    *,
    batch_size: int = 100,
    embed: bool = False,
    progress=None,
) -> ImportStats:
    """把学者 upsert 成特藏条目并重建其三元组。

    幂等：以 `source_url` 外部键匹配。三元组按条目整体替换，所以重跑不会堆积近似重复。

    每批一个 session 是刻意的：有界事务避免 identity map 涨到 30 万个对象，并在批次之间
    释放连接。

    回归绊线：整轮共用一个 session、每 500 位学者才 commit 一次时，第一个 commit 边界就
    报 `sqlite3.OperationalError: unable to open database file` —— 约 1.5 万行的事务
    需要 SQLite 临时存储，而本机 OS 临时目录不可写，报错信息还误导性地指向数据库文件。

    `session_factory` 做成参数传入（而不是在这里 import），方便测试注入自己的。
    """
    stats = ImportStats(scholars=len(scholars))
    if not scholars:
        return stats

    # 已存在的外部键一次取完，且只取字符串 —— 整轮持有全部 ORM 对象正是要避开的事。
    async with session_factory() as session:
        known = set(
            (
                await session.execute(
                    select(SpecialCollectionItem.source_url).where(
                        SpecialCollectionItem.source_url.like(f"{EXTERNAL_KEY_PREFIX}%")
                    )
                )
            )
            .scalars()
            .all()
        )

    total = len(scholars)
    done = 0

    for start in range(0, total, batch_size):
        batch = scholars[start : start + batch_size]

        async with session_factory() as session:
            keys = [external_key_for(s.display_name) for s in batch]
            existing_rows = (
                (
                    await session.execute(
                        select(SpecialCollectionItem).where(SpecialCollectionItem.source_url.in_(keys))
                    )
                )
                .scalars()
                .all()
            )
            existing = {row.source_url: row for row in existing_rows}
            pending_embed: list[int] = []

            for scholar in batch:
                key = external_key_for(scholar.display_name)
                created = False
                updated = False
                triple_count = 0
                item_id: int | None = None
                try:
                    # 每条一个 savepoint：坏数据只回滚该条，不会让整个批次进入
                    # PendingRollback 状态。
                    async with session.begin_nested():
                        item = existing.get(key)
                        years = scholar.years
                        payload = {
                            "title": scholar.display_name[:200],
                            "collection_type": COLLECTION_TYPE,
                            "creator": scholar.display_name[:120],
                            "era": (
                                f"{years[0]}–{years[-1]}" if len(years) > 1 else (years[0] if years else None)
                            ),
                            "language": "en",
                            "carrier": "论文",
                            "description": build_description(scholar),
                            "content": build_content(scholar),
                            "keywords": {
                                "journals": scholar.journals,
                                "institutions": scholar.institutions,
                                "doc_types": scholar.doc_types,
                                "paper_count": len(scholar.papers),
                                "source": "图书馆开放数据·学者库",
                            },
                        }

                        if item is None:
                            item = SpecialCollectionItem(source_url=key, is_vectorized=False, **payload)
                            session.add(item)
                            await session.flush()
                            created = True
                        else:
                            # 内容变了，旧向量就不再代表这条记录。即使本轮不 embed，
                            # 也必须把标记打回 false，否则 reindex(force=False) 会跳过它，
                            # 语义检索会一直返回上一次导入的摘要。
                            content_changed = any(
                                getattr(item, field_name, None) != value
                                for field_name, value in payload.items()
                            )
                            if content_changed:
                                item.is_vectorized = False
                            for field_name, value in payload.items():
                                setattr(item, field_name, value)
                            updated = True

                        # 整体替换该条目的图谱边；savepoint 失败时旧边仍在。
                        await session.execute(
                            delete(KnowledgeTriple).where(KnowledgeTriple.item_id == item.id)
                        )
                        triples = build_triples(scholar)
                        for triple in triples:
                            session.add(KnowledgeTriple(item_id=item.id, **triple))
                        triple_count = len(triples)
                        await session.flush()
                        item_id = item.id

                    existing[key] = item
                    known.add(key)
                    stats.created += int(created)
                    stats.updated += int(updated)
                    stats.triples += triple_count
                    if embed and item_id is not None:
                        pending_embed.append(item_id)
                except Exception as exc:
                    logger.exception("Failed to import scholar %s", scholar.display_name)
                    stats.errors.append(f"{scholar.display_name}: {exc}")

            await session.commit()

            if embed and pending_embed:
                import asyncio

                from app.services.special_collection_service import index_item

                for item_id in pending_embed:
                    try:
                        item = await session.get(SpecialCollectionItem, item_id)
                        if item is None:
                            continue
                        # 先把已加载字段脱离 session，避免嵌入线程运行期间继续持有读事务。
                        session.expunge(item)
                        await session.commit()
                        # 这里必须 `chunked=False`。学人条目的 content 是完整论文列表，
                        # 分块后每位学者约 64 个向量：既慢到约 1 条/秒，又会让新集合的
                        # metadata segment 与 vector segment 失去同步，整个集合变成不可读。
                        written = await asyncio.to_thread(index_item, item, chunked=False)
                        row = await session.get(SpecialCollectionItem, item_id)
                        if row is not None:
                            row.is_vectorized = written > 0
                            await session.commit()
                        stats.embedded += 1 if written else 0
                    except Exception as exc:
                        await session.rollback()
                        logger.exception("Failed to embed scholar item %s", item_id)
                        stats.errors.append(f"item {item_id}: {exc}")

        done += len(batch)
        if progress is not None:
            progress(min(done, total), total)

    return stats
