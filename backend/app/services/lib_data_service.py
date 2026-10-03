"""图书馆开放数据导入（大赛附件《图书馆开放数据文档说明》）。

第一个落地数据集是**学者库**（39,861 篇论文，2011–2020），映射为
「红树学人档案」特藏 + 知识图谱。

## 为什么不用 LLM 抽取三元组

这张表的字段本身就是结构化关系：作者、作者单位、期刊、发表日期都是独立列。
所以三元组**直接由字段生成**，不调用大模型。相比 `special_collection_service`
里那条「正文 → LLM 抽三元组」的路径，这里：

  * 零 token 成本、零幻觉（关系本来就写在数据里）
  * 完全确定性，可重复执行
  * `source_span` 直接记录原始字段值，溯源是精确的而不是模型回忆的

LLM 抽取仍然保留给**非结构化**语料（公众号文章、PDF 正文）。

## 两个必须避开的解析陷阱（实测踩出来的）

1. **机构名在方括号之后，不在括号内。**
   作者单位形如::

       [Guo, Weidong; Yang, Liyang] Xiamen Univ, State Key Lab Marine Environm Sci, Xiamen 361005, Peoples R China; [Stedmon, Colin A.] Aarhus Univ, Dept Marine Ecol, DK-4000 Roskilde, Denmark

   方括号里是**作者名**，机构紧随其后。按括号内提取会把作者当成机构
   （第一版脚本的「高频机构」出来全是 `Lin, Boqiang`、`Liu, Qing Huo`）。

2. **「论文分类」是文献类型，不是学科分类。**
   取值是 Article / Review / Proceedings Paper / Editorial Material…（34 种），
   属于文献类型维度。这张表**没有学科分类字段**，学科维度只能从期刊名或关键词另取。
   不要把它当成学科写进图谱。

## 幂等性

以 `source_url = "libdata:scholar:<规范化学者名>"` 作为稳定外部键：重复运行是
更新而不是重复插入；三元组按 item 整体替换（先删后建），不会累积近似重复。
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


# ============================================================
# 字段解析（纯函数，便于测试）
# ============================================================


def parse_authors(raw: str) -> list[str]:
    """Split a semicolon-delimited author list.

    Format is ``"Guo, W. D.; Yang, L. Y.; Hong, H. S."`` — note the comma inside
    each name, so the separator must be ``;`` only.
    """
    if not raw:
        return []
    out: list[str] = []
    for part in _AUTHOR_SPLIT_RE.split(raw):
        name = part.strip().rstrip(".").strip()
        # Drop obvious noise rather than creating junk graph nodes.
        if not name or len(name) > 60:
            continue
        out.append(name)
    return out


def parse_affiliations(raw: str) -> list[str]:
    """Extract **institution** names from an affiliation string.

    Returns the text *following* each ``[...]`` block, reduced to the leading
    organisation name (everything before the first comma). This is trap #1 above:
    the bracketed part holds author names, not institutions.
    """
    if not raw:
        return []

    out: list[str] = []
    for match in _AFFILIATION_RE.finditer(raw):
        # "Xiamen Univ, State Key Lab..., Xiamen 361005, China" -> "Xiamen Univ"
        org = match.group(1).strip()
        if not org:
            continue
        org = org.split(",")[0].strip().rstrip(".").strip()
        # Guard against a bracketed author list being picked up as an org.
        if not org or len(org) > 80 or len(org) < 2:
            continue
        if org not in out:
            out.append(org)
    return out


def normalize_author(name: str) -> str:
    """Canonical form used as the idempotency key.

    Case- and punctuation-insensitive so "Lin, Boqiang" and "LIN, BOQIANG" do not
    become two scholars.
    """
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", (name or "").lower())


def external_key_for(author: str) -> str:
    return f"{EXTERNAL_KEY_PREFIX}{normalize_author(author)}"


def parse_year(raw: str) -> str:
    """First four digits of a date-ish string, else ''."""
    match = re.match(r"\s*(\d{4})", raw or "")
    return match.group(1) if match else ""


# ============================================================
# 记录模型
# ============================================================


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
    """One 学人 and the papers attributed to them."""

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
    """Render a scholar's paper list as the item body.

    Capped because a handful of authors have >700 papers; the body is for
    display and chunked embedding, not for exhaustive storage.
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
    """Generate graph triples **from the structured columns** (no LLM).

    Relations emitted:

    * ``学人 —任职于→ 机构``      (person → org)
    * ``学人 —发表→ 论文``        (person → work)
    * ``论文 —刊载于→ 期刊``      (work → work)
    * ``论文 —发表日期→ 年份``    (work → time)

    ``source_span`` records the raw field value so every edge is traceable to the
    source row rather than to a model's recollection.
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


# ============================================================
# 读取 xlsx（流式，避免一次性载入内存）
# ============================================================

SCHOLAR_COLUMNS = {
    "doc_type": "论文分类",
    "title": "论文题名",
    "authors": "作者",
    "affiliations": "作者单位",
    "journal": "期刊名称",
    "date": "发表日期",
}


def _cell(row: tuple, index: dict[str, int], key: str) -> str:
    """Read one logical column out of a raw xlsx row.

    A module-level helper rather than a closure defined inside the read loop: a
    closure captures ``row``/``index`` by reference and would only work because it
    happens to be called before the next iteration rebinds them (ruff B023).
    """
    pos = index.get(SCHOLAR_COLUMNS[key])
    if pos is None or pos >= len(row) or row[pos] is None:
        return ""
    return str(row[pos]).strip()


def iter_scholar_rows(path, *, limit: int | None = None) -> Iterator[Paper]:
    """Stream ``Paper`` records out of the 学者库 workbook."""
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
    """Group papers by author, keeping only authors above ``min_papers``.

    Most of the 114k author strings are one-off co-authors; a 学人档案 is only
    meaningful for people with a sustained publication record, and the cap also
    keeps the knowledge graph readable.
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


# ============================================================
# 导入
# ============================================================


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
    """Upsert scholars as 特藏 items and rebuild their triples.

    Idempotent: matching is by ``source_url`` external key. Triples are replaced
    per item, so re-running never accumulates near-duplicates.

    **One session per batch, deliberately.** An earlier version kept a single
    session for the whole run and committed every 500 scholars. That failed on the
    first commit boundary with ``sqlite3.OperationalError: unable to open database
    file``: a ~15k-row transaction needs SQLite temp storage, which is unavailable
    when the OS temp directory is unwritable, and the error misleadingly blames the
    database file. Bounded transactions also keep the identity map from growing to
    300k objects, and release the connection between batches.

    ``session_factory`` is an ``async_sessionmaker`` (passed in rather than imported
    so tests can supply their own).
    """
    stats = ImportStats(scholars=len(scholars))
    if not scholars:
        return stats

    # Existing external keys, fetched once as plain strings — holding every ORM
    # object for the whole run is what we are avoiding.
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

            for scholar in batch:
                key = external_key_for(scholar.display_name)
                try:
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
                        existing[key] = item
                        known.add(key)
                        stats.created += 1
                    else:
                        for field_name, value in payload.items():
                            setattr(item, field_name, value)
                        stats.updated += 1

                    # Replace the item's graph edges wholesale.
                    await session.execute(delete(KnowledgeTriple).where(KnowledgeTriple.item_id == item.id))
                    triples = build_triples(scholar)
                    for triple in triples:
                        session.add(KnowledgeTriple(item_id=item.id, **triple))
                    stats.triples += len(triples)

                    if embed:
                        import asyncio

                        from app.services.special_collection_service import index_item

                        written = await asyncio.to_thread(index_item, item)
                        item.is_vectorized = written > 0
                        stats.embedded += 1 if written else 0

                except Exception as exc:
                    logger.exception("Failed to import scholar %s", scholar.display_name)
                    stats.errors.append(f"{scholar.display_name}: {exc}")

            await session.commit()

        done += len(batch)
        if progress is not None:
            progress(min(done, total), total)

    return stats
