"""学者库开放数据导入与图谱三元组生成"""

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

# 特藏类别标识
COLLECTION_TYPE = "hongshu"
# 幂等外部键前缀
EXTERNAL_KEY_PREFIX = "libdata:scholar:"

# 机构信息位于方括号之后到分号之前
_AFFILIATION_RE = re.compile(r"\[[^\]]*\]\s*([^;]+)")

# 学者姓名格式样例
_AUTHOR_SPLIT_RE = re.compile(r"[;；]")


# 字段解析


def parse_authors(raw: str) -> list[str]:
    """按分号切分作者列表

    Args:
        raw: 文本结果

    Returns:
        处理结果
    """
    if not raw:
        return []
    out: list[str] = []
    for part in _AUTHOR_SPLIT_RE.split(raw):
        name = part.strip().rstrip(".").strip()
        # 丢弃噪声作者条目
        if not name or len(name) > 60:
            continue
        out.append(name)
    return out


def parse_affiliations(raw: str) -> list[str]:
    """从作者单位字符串提取机构名

    Args:
        raw: 文本结果

    Returns:
        处理结果
    """
    if not raw:
        return []

    out: list[str] = []
    for match in _AFFILIATION_RE.finditer(raw):
        # 取机构名首段
        org = match.group(1).strip()
        if not org:
            continue
        org = org.split(",")[0].strip().rstrip(".").strip()
        # 排除方括号内的作者名单
        if not org or len(org) > 80 or len(org) < 2:
            continue
        if org not in out:
            out.append(org)
    return out


def normalize_author(name: str) -> str:
    """生成幂等用的规范化学者名

    Args:
        name: 文本结果

    Returns:
        文本结果
    """
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", (name or "").lower())


def external_key_for(author: str) -> str:
    """生成学者的稳定外部键

    Args:
        author: 文本结果

    Returns:
        文本结果
    """
    return f"{EXTERNAL_KEY_PREFIX}{normalize_author(author)}"


def parse_year(raw: str) -> str:
    """取类日期字符串的前四位年份

    Args:
        raw: 文本结果

    Returns:
        文本结果
    """
    match = re.match(r"\s*(\d{4})", raw or "")
    return match.group(1) if match else ""


# 记录模型


@dataclass
class Paper:
    """学者库论文记录"""

    title: str
    authors: list[str]
    institutions: list[str]
    journal: str
    doc_type: str
    year: str


@dataclass
class Scholar:
    """学者及其名下论文"""

    display_name: str
    papers: list[Paper] = field(default_factory=list)

    @property
    def institutions(self) -> list[str]:
        """按论文数排序的前八机构

        Returns:
            处理结果
        """
        counter: Counter = Counter()
        for paper in self.papers:
            for inst in paper.institutions:
                counter[inst] += 1
        return [name for name, _ in counter.most_common(8)]

    @property
    def journals(self) -> list[str]:
        """按论文数排序的前八期刊

        Returns:
            处理结果
        """
        counter: Counter = Counter()
        for paper in self.papers:
            if paper.journal:
                counter[paper.journal] += 1
        return [name for name, _ in counter.most_common(8)]

    @property
    def years(self) -> list[str]:
        """去重排序的发表年份

        Returns:
            处理结果
        """
        return sorted({p.year for p in self.papers if p.year})

    @property
    def doc_types(self) -> list[str]:
        """去重排序的文献类型

        Returns:
            处理结果
        """
        return sorted({p.doc_type for p in self.papers if p.doc_type})


def build_content(scholar: Scholar, *, limit: int = 200) -> str:
    """将论文列表渲染为条目正文

    Args:
        scholar: 学人参数
        limit: 整数结果

    Returns:
        文本结果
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
    """生成学人档案简介

    Args:
        scholar: 学人参数

    Returns:
        文本结果
    """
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
    """从结构化列确定性生成图谱三元组

    Args:
        scholar: 学人参数

    Returns:
        处理结果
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


# 流式读取工作簿以避免整表载入

SCHOLAR_COLUMNS = {
    "doc_type": "论文分类",
    "title": "论文题名",
    "authors": "作者",
    "affiliations": "作者单位",
    "journal": "期刊名称",
    "date": "发表日期",
}


def _cell(row: tuple, index: dict[str, int], key: str) -> str:
    """从工作簿行读取逻辑列"""
    pos = index.get(SCHOLAR_COLUMNS[key])
    if pos is None or pos >= len(row) or row[pos] is None:
        return ""
    return str(row[pos]).strip()


def iter_scholar_rows(path, *, limit: int | None = None) -> Iterator[Paper]:
    """流式产出论文记录

    Args:
        path: 路径参数
        limit: 上限参数

    Raises:
        ValueError: 异常情形
    """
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
    """按作者聚合论文并过滤低产作者

    Args:
        papers: 参数值
        min_papers: 整数结果

    Returns:
        处理结果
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
    """学者库导入计数与错误摘要"""

    scholars: int = 0
    created: int = 0
    updated: int = 0
    triples: int = 0
    embedded: int = 0
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        """转换为可序列化字典

        Returns:
            字典结果
        """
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
    """将学者 upsert 为特藏条目并重建三元组

    Args:
        session_factory: 会话工厂
        scholars: 待导入学人列表
        batch_size: 每批条数
        embed: 是否建立语义索引
        progress: 进度回调

    Returns:
        处理结果
    """
    stats = ImportStats(scholars=len(scholars))
    if not scholars:
        return stats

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
                    # 每条独立保存点以隔离坏数据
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
                            # 内容变化时重置向量化标记
                            content_changed = any(
                                getattr(item, field_name, None) != value
                                for field_name, value in payload.items()
                            )
                            if content_changed:
                                item.is_vectorized = False
                            for field_name, value in payload.items():
                                setattr(item, field_name, value)
                            updated = True

                        # 整体替换条目的图谱边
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
                        # 嵌入前脱离会话以释放读事务
                        session.expunge(item)
                        await session.commit()
                        # 使用非分块写入以避免段失同步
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
