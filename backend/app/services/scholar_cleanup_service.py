"""学人档案主题清理与回滚"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from app.cli.support import sqlite_path
from app.services.special_collection_service import parse_papers
from app.utils.datetimes import now_local_iso, now_local_naive


BACKUP_PREFIX = "scholar-cleanup"
ARCHIVE_REASON_PREFIX = "scholar_cleanup:"
PAPER_PREDICATES = ("发表", "刊载于", "发表日期")
# 同义谓词关系也按题名裁剪
LLM_PAPER_PREDICATES = (
    "著有",
    "收录于",
    "发表年代",
    "发表年代为",
    "发表年份范围",
    "年代范围",
)


@dataclass
class CleanupRules:
    """学人档案清理规则与阈值"""

    collection_type: str = "hongshu"
    # 仅处理开放数据导入的学人条目
    source_prefix: str = "libdata:scholar:"
    include_patterns: list[str] = field(default_factory=list)
    exclude_patterns: list[str] = field(default_factory=list)
    min_kept_papers: int = 2
    archive_items_without_matches: bool = True
    _include: list[re.Pattern] = field(default_factory=list, repr=False)
    _exclude: list[re.Pattern] = field(default_factory=list, repr=False)

    def compile(self) -> None:
        """预编译包含与排除正则"""
        self._include = [re.compile(pattern, re.IGNORECASE) for pattern in self.include_patterns]
        self._exclude = [re.compile(pattern, re.IGNORECASE) for pattern in self.exclude_patterns]

    @property
    def include(self) -> list[re.Pattern]:
        """按需编译包含正则

        Returns:
            处理结果
        """
        if self.include_patterns and not self._include:
            self.compile()
        return self._include

    @property
    def exclude(self) -> list[re.Pattern]:
        """按需编译排除正则

        Returns:
            处理结果
        """
        if self.exclude_patterns and not self._exclude:
            self.compile()
        return self._exclude


@dataclass
class ItemPlan:
    """单条目清理决策与前后对照"""

    item_id: int
    title: str
    creator: str
    action: str  # keep / trim / archive
    original_content: str
    kept_lines: list[str]
    removed_lines: list[str]
    reasons: Counter
    description: str
    total_papers: int
    kept_papers: int
    was_archived: bool = False
    samples: list[dict] = field(default_factory=list)

    @property
    def removed_papers(self) -> int:
        """被移除的论文数量

        Returns:
            整数结果
        """
        return self.total_papers - self.kept_papers


def load_rules(path: Path) -> CleanupRules:
    """读取并校验规则文件

    Args:
        path: 路径参数

    Returns:
        处理结果

    Raises:
        ValueError: 异常情形
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    rules = CleanupRules(
        collection_type=str(data.get("collection_type") or "hongshu"),
        source_prefix=str(data.get("source_prefix") or "libdata:scholar:"),
        include_patterns=[str(value) for value in data.get("include_patterns") or []],
        exclude_patterns=[str(value) for value in data.get("exclude_patterns") or []],
        min_kept_papers=int(data.get("min_kept_papers") or 0),
        archive_items_without_matches=bool(data.get("archive_items_without_matches", True)),
    )
    if rules.min_kept_papers < 0:
        raise ValueError("min_kept_papers 不能为负数")
    if not rules.include_patterns:
        raise ValueError("include_patterns 不能为空；没有主题规则就无从判断「无关论文」")
    rules.compile()
    return rules


def _line_reason(line: str, rules: CleanupRules) -> str | None:
    """判断条目是否应删除"""
    for pattern in rules.exclude:
        match = pattern.search(line)
        if match:
            return f"excluded:{match.group(0)[:30]}"
    for pattern in rules.include:
        if pattern.search(line):
            return None
    return "no_topic_match"


def describe_papers(lines: list[str]) -> str:
    """按保留论文重新生成档案提要

    Args:
        lines: 参数值

    Returns:
        文本结果
    """
    papers = parse_papers("\n".join(lines))
    if not papers:
        return "已清理：没有保留主题相关论文"
    years = sorted({paper["year"] for paper in papers if paper["year"]})
    span = f"{years[0]}–{years[-1]}" if len(years) > 1 else (years[0] if years else "")
    venues = Counter(paper["venue"] for paper in papers if paper["venue"])
    parts = [f"共 {len(papers)} 篇主题相关论文"]
    if span:
        parts.append(f"发表年份 {span}")
    top_venues = [name for name, _ in venues.most_common(3)]
    if top_venues:
        parts.append("主要期刊：" + "、".join(top_venues))
    return "；".join(parts)


def plan_item(row: sqlite3.Row | dict, rules: CleanupRules) -> ItemPlan:
    """对单条目生成清理分类

    Args:
        row: 行参数
        rules: 参数值

    Returns:
        处理结果
    """
    item_id = int(row["id"])
    title = str(row["title"] or "")
    creator = str(row["creator"] or "")
    original = str(row["content_archive"] or row["content"] or "")
    lines = [line.strip() for line in original.splitlines() if line.strip()]

    kept: list[str] = []
    removed: list[str] = []
    reasons: Counter = Counter()
    samples: list[dict] = []
    for line in lines:
        reason = _line_reason(line, rules)
        if reason is None:
            kept.append(line)
        else:
            removed.append(line)
            reasons[reason] += 1
            if len(samples) < 5:
                samples.append({"line": line[:160], "reason": reason})

    total = len(lines)
    new_content = "\n".join(kept)
    current_content = str(row["content"] or "")
    if kept and len(kept) >= rules.min_kept_papers:
        description = describe_papers(kept)
        # 规则放宽时比较归档内容与当前正文
        needs_write = bool(removed) or current_content != new_content
        action = "trim" if needs_write else "keep"
    elif rules.archive_items_without_matches:
        action = "archive"
        description = describe_papers(kept)
        reasons["below_min_kept"] += 1
    else:
        action = "keep"
        description = str(row["description"] or "")

    was_archived = str(row["status"] or "") == "archived"
    if action == "keep" and was_archived:
        # 归档条目重新符合规则时恢复为完成状态
        action = "trim"

    return ItemPlan(
        item_id=item_id,
        title=title,
        creator=creator,
        action=action,
        original_content=original,
        kept_lines=kept,
        removed_lines=removed,
        reasons=reasons,
        description=description,
        total_papers=total,
        kept_papers=len(kept),
        was_archived=was_archived,
        samples=samples,
    )


def _iter_items(
    connection: sqlite3.Connection,
    rules: CleanupRules,
    limit: int | None = None,
    *,
    include_archived: bool = False,
):
    """筛选待评估的条目行"""
    query = """
        SELECT id, title, creator, content, content_archive, description, status
        FROM special_collection_items
        WHERE collection_type = ?
    """
    params: list = [rules.collection_type]
    if rules.source_prefix:
        query += " AND COALESCE(source_url, '') LIKE ?"
        params.append(f"{rules.source_prefix}%")
    if not include_archived:
        query += " AND COALESCE(status, '') != 'archived'"
    query += " ORDER BY id"
    if limit:
        query += " LIMIT ?"
        params.append(limit)
    yield from connection.execute(query, params)


def build_plan(
    connection: sqlite3.Connection,
    rules: CleanupRules,
    limit: int | None = None,
    *,
    include_archived: bool = False,
) -> list[ItemPlan]:
    """生成条目清理计划

    Args:
        connection: 数据库连接
        rules: 规则集合
        limit: 返回条数上限
        include_archived: 布尔结果

    Returns:
        处理结果
    """
    previous_factory = connection.row_factory
    connection.row_factory = sqlite3.Row
    try:
        return [
            plan_item(row, rules)
            for row in _iter_items(connection, rules, limit, include_archived=include_archived)
        ]
    finally:
        connection.row_factory = previous_factory


def summarize(plans: list[ItemPlan], rules: CleanupRules) -> dict:
    """汇总清理计划统计

    Args:
        plans: 参数值
        rules: 参数值

    Returns:
        字典结果
    """
    actions = Counter(plan.action for plan in plans)
    reasons: Counter = Counter()
    for plan in plans:
        reasons.update(plan.reasons)
    total = len(plans)
    kept_papers = sum(plan.kept_papers for plan in plans)
    total_papers = sum(plan.total_papers for plan in plans)
    return {
        "scanned": total,
        "kept": actions.get("keep", 0),
        "trimmed": actions.get("trim", 0),
        "archived": actions.get("archive", 0),
        "papers_total": total_papers,
        "papers_kept": kept_papers,
        "papers_removed": total_papers - kept_papers,
        "reasons": dict(reasons.most_common()),
        "rules": {
            "collection_type": rules.collection_type,
            "source_prefix": rules.source_prefix,
            "min_kept_papers": rules.min_kept_papers,
            "include_patterns": rules.include_patterns,
            "exclude_patterns": rules.exclude_patterns,
        },
        "samples": [plan.samples[0] for plan in plans if plan.samples][:20],
    }


def create_backup(
    connection: sqlite3.Connection,
    item_ids: list[int],
    *,
    triple_item_ids: list[int] | None = None,
    backup_dir: Path,
    summary: dict,
) -> Path:
    """备份受影响条目与三元组

    Args:
        connection: 参数值
        item_ids: 参数值
        triple_item_ids: 参数值
        backup_dir: 参数值
        summary: 字典结果

    Returns:
        处理结果
    """
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = now_local_naive().strftime("%Y%m%d-%H%M%S")
    path = backup_dir / f"{BACKUP_PREFIX}-{stamp}.db"
    if path.exists():
        path = backup_dir / f"{BACKUP_PREFIX}-{stamp}-{len(item_ids)}.db"

    connection.execute("ATTACH DATABASE ? AS cleanup_backup", (str(path),))
    try:
        connection.execute("CREATE TABLE cleanup_backup.cleanup_meta (key TEXT PRIMARY KEY, value TEXT)")
        connection.executemany(
            "INSERT INTO cleanup_backup.cleanup_meta (key, value) VALUES (?, ?)",
            [
                ("created_at", now_local_iso()),
                ("source_db", str(sqlite_path())),
                ("summary", json.dumps(summary, ensure_ascii=False)),
            ],
        )
        connection.execute("CREATE TEMP TABLE cleanup_ids (id INTEGER PRIMARY KEY)")
        connection.executemany(
            "INSERT OR IGNORE INTO cleanup_ids (id) VALUES (?)",
            [(item_id,) for item_id in item_ids],
        )
        connection.execute(
            "CREATE TABLE cleanup_backup.items AS "
            "SELECT * FROM main.special_collection_items "
            "WHERE id IN (SELECT id FROM cleanup_ids)"
        )
        triple_ids = triple_item_ids if triple_item_ids is not None else item_ids
        connection.execute("DROP TABLE IF EXISTS temp.cleanup_triple_ids")
        connection.execute("CREATE TEMP TABLE cleanup_triple_ids (id INTEGER PRIMARY KEY)")
        connection.executemany(
            "INSERT OR IGNORE INTO cleanup_triple_ids (id) VALUES (?)",
            [(item_id,) for item_id in triple_ids],
        )
        connection.execute(
            "CREATE TABLE cleanup_backup.triples AS "
            "SELECT * FROM main.knowledge_triples "
            "WHERE item_id IN (SELECT id FROM cleanup_triple_ids)"
        )
        connection.commit()
    finally:
        connection.execute("DROP TABLE IF EXISTS temp.cleanup_ids")
        connection.execute("DROP TABLE IF EXISTS temp.cleanup_triple_ids")
        connection.execute("DETACH DATABASE cleanup_backup")
    return path


def _kept_titles(lines: list[str]) -> set[str]:
    """kepttitles信息"""
    return {paper["title"] for paper in parse_papers("\n".join(lines)) if paper["title"]}


def rebuild_triples(connection: sqlite3.Connection, plan: ItemPlan) -> None:
    """按保留论文重建三元组

    Args:
        connection: 参数值
        plan: 参数值
    """
    existing = connection.execute(
        "SELECT subject, predicate, object, subject_type, object_type, confidence, source_span "
        "FROM knowledge_triples WHERE item_id = ?",
        (plan.item_id,),
    ).fetchall()
    kept_titles = _kept_titles(plan.kept_lines)
    rows: list[tuple] = []
    seen: set[tuple[str, str, str]] = set()

    for (
        subject,
        predicate,
        obj,
        subject_type,
        object_type,
        confidence,
        source_span,
    ) in existing:
        if predicate not in PAPER_PREDICATES and predicate not in LLM_PAPER_PREDICATES:
            rows.append(
                (
                    subject,
                    predicate,
                    obj,
                    subject_type,
                    object_type,
                    confidence,
                    source_span,
                )
            )
            continue
        relevant_title = obj if predicate in {"发表", "著有"} else subject
        if relevant_title in kept_titles:
            rows.append(
                (
                    subject,
                    predicate,
                    obj,
                    subject_type,
                    object_type,
                    confidence,
                    source_span,
                )
            )

    papers = parse_papers("\n".join(plan.kept_lines))
    for paper in papers:
        title = paper["title"]
        if not title:
            continue
        candidates = [
            (
                plan.creator or plan.title,
                "发表",
                title,
                "person",
                "work",
                f"清理后保留：{title[:120]}",
            )
        ]
        if paper["venue"]:
            candidates.append(
                (
                    title,
                    "刊载于",
                    paper["venue"],
                    "work",
                    "work",
                    f"期刊名称字段 → {paper['venue']}",
                )
            )
        if paper["year"]:
            candidates.append(
                (
                    title,
                    "发表日期",
                    paper["year"],
                    "work",
                    "time",
                    f"发表日期字段 → {paper['year']}",
                )
            )
        existing_keys = {row[:3] for row in rows}
        for (
            subject,
            predicate,
            obj,
            subject_type,
            object_type,
            source_span,
        ) in candidates:
            key = (subject, predicate, obj)
            if key in seen or key in existing_keys:
                continue
            seen.add(key)
            existing_keys.add(key)
            rows.append(
                (
                    subject,
                    predicate,
                    obj,
                    subject_type,
                    object_type,
                    "high",
                    source_span,
                )
            )

    connection.execute("DELETE FROM knowledge_triples WHERE item_id = ?", (plan.item_id,))
    connection.executemany(
        "INSERT INTO knowledge_triples "
        "(item_id, subject, predicate, object, subject_type, object_type, confidence, source_span) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [(plan.item_id, *row) for row in rows],
    )


def apply_plan(
    connection: sqlite3.Connection,
    plans: list[ItemPlan],
    *,
    rules: CleanupRules,
    backup_dir: Path,
    batch_size: int = 200,
) -> tuple[Path | None, dict]:
    """执行清理计划

    Args:
        connection: 参数值
        plans: 参数值
        rules: 参数值
        backup_dir: 参数值
        batch_size: 整数结果

    Returns:
        处理结果
    """
    affected = [plan for plan in plans if plan.action != "keep"]
    summary = summarize(plans, rules)
    if not affected:
        return None, summary

    backup_path = create_backup(
        connection,
        [plan.item_id for plan in affected],
        # 归档不删三元组，仅备份裁剪项原三元组
        triple_item_ids=[plan.item_id for plan in affected if plan.action == "trim"],
        backup_dir=backup_dir,
        summary=summary,
    )

    for start in range(0, len(affected), batch_size):
        batch = affected[start : start + batch_size]
        for plan in batch:
            if plan.action == "archive":
                reason = (
                    f"{ARCHIVE_REASON_PREFIX} 主题相关论文 {plan.kept_papers}/{plan.total_papers}，"
                    f"低于阈值 {rules.min_kept_papers}"
                )[:200]
                connection.execute(
                    "UPDATE special_collection_items SET "
                    "status = 'archived', "
                    "content_archive = COALESCE(content_archive, content), "
                    "archive_reason = ?, archived_at = datetime('now', '+8 hours'), updated_at = datetime('now', '+8 hours') "
                    "WHERE id = ?",
                    (reason, plan.item_id),
                )
                # 归档保留三元组以支持完整回滚
                continue

            assignments = [
                "content = ?",
                "content_archive = COALESCE(content_archive, ?)",
                "description = ?",
                "is_vectorized = 0",
                "updated_at = datetime('now', '+8 hours')",
            ]
            if plan.was_archived:
                assignments.extend(
                    [
                        "status = 'completed'",
                        "archive_reason = NULL",
                        "archived_at = NULL",
                    ]
                )
            connection.execute(
                f"UPDATE special_collection_items SET {', '.join(assignments)} WHERE id = ?",
                (
                    "\n".join(plan.kept_lines),
                    plan.original_content,
                    plan.description,
                    plan.item_id,
                ),
            )
            rebuild_triples(connection, plan)
        connection.commit()

    summary["backup"] = str(backup_path)
    summary["applied_at"] = now_local_iso()
    return backup_path, summary


def write_report(summary: dict, path: Path) -> Path:
    """写出 JSON 统计报告

    Args:
        summary: 字典结果
        path: 路径参数

    Returns:
        处理结果
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def write_markdown_report(summary: dict, path: Path) -> Path:
    """写出可读清理报告

    Args:
        summary: 字典结果
        path: 路径参数

    Returns:
        处理结果
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    rules = summary.get("rules") or {}
    lines = [
        "# 红树学人档案清理报告",
        "",
        f"- 生成时间：{summary.get('applied_at') or summary.get('generated_at') or ''}",
        f"- 模式：{summary.get('mode', '')}",
        f"- 备份：{summary.get('backup') or '（dry-run 未写库）'}",
        "",
        "## 规模",
        "",
        "| 指标 | 数量 |",
        "| --- | ---: |",
        f"| 扫描条目 | {summary.get('scanned', 0):,} |",
        f"| 保持原样 | {summary.get('kept', 0):,} |",
        f"| 裁剪论文 | {summary.get('trimmed', 0):,} |",
        f"| 归档条目 | {summary.get('archived', 0):,} |",
        f"| 保留论文 | {summary.get('papers_kept', 0):,} |",
        f"| 移除论文 | {summary.get('papers_removed', 0):,} |",
        "",
        "## 规则",
        "",
        f"- 特藏类别：`{rules.get('collection_type', '')}`",
        f"- 来源前缀：`{rules.get('source_prefix', '')}`",
        f"- 最少保留论文数：{rules.get('min_kept_papers', '')}",
        f"- 主题词：{'、'.join(rules.get('include_patterns') or [])}",
        f"- 排除词：{'、'.join(rules.get('exclude_patterns') or []) or '（无）'}",
        "",
        "## 命中原因",
        "",
        "| 原因 | 次数 |",
        "| --- | ---: |",
    ]
    for reason, count in (summary.get("reasons") or {}).items():
        lines.append(f"| `{reason}` | {count:,} |")
    lines.extend(["", "## 抽样核验", ""])
    samples = summary.get("samples") or []
    if not samples:
        lines.append("（无被移除样本）")
    for item in samples:
        lines.append(f"- `{item.get('reason')}`：{item.get('line', '')}")
    lines.extend(
        [
            "",
            "## 回滚",
            "",
            "```bash",
            f".venv/Scripts/python.exe scripts/clean_scholar_archive.py --rollback {summary.get('backup', '<备份.db>')}",
            "```",
            "",
            "裁剪过的条目 `is_vectorized=0`，需要在特藏页重建向量索引；归档条目的行与三元组保留但不再公开。",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def rollback(connection: sqlite3.Connection, backup_path: Path) -> dict:
    """按备份逐列恢复条目与三元组

    Args:
        connection: 参数值
        backup_path: 参数值

    Returns:
        字典结果

    Raises:
        FileNotFoundError: 异常情形
        ValueError: 异常情形
    """
    backup_path = Path(backup_path)
    if not backup_path.exists():
        raise FileNotFoundError(f"备份不存在：{backup_path}")

    connection.execute("ATTACH DATABASE ? AS cleanup_backup", (str(backup_path),))
    try:
        backup_cols = [
            row[1] for row in connection.execute("PRAGMA cleanup_backup.table_info(items)").fetchall()
        ]
        main_cols = {
            row[1]
            for row in connection.execute("PRAGMA main.table_info(special_collection_items)").fetchall()
        }
        columns = [column for column in backup_cols if column in main_cols]
        if not columns:
            raise ValueError("备份库与当前 special_collection_items 没有可恢复的公共列")

        assignments = ", ".join(
            f"{column} = (SELECT b.{column} FROM cleanup_backup.items b WHERE b.id = m.id)"
            for column in columns
        )
        connection.execute(
            f"UPDATE main.special_collection_items AS m SET {assignments} "
            "WHERE m.id IN (SELECT id FROM cleanup_backup.items)"
        )
        # 仅恢复备份中存有三元组的裁剪项
        connection.execute(
            "DELETE FROM main.knowledge_triples "
            "WHERE item_id IN (SELECT DISTINCT item_id FROM cleanup_backup.triples)"
        )
        backup_triple_cols = [
            row[1] for row in connection.execute("PRAGMA cleanup_backup.table_info(triples)").fetchall()
        ]
        main_triple_cols = {
            row[1] for row in connection.execute("PRAGMA main.table_info(knowledge_triples)").fetchall()
        }
        # 恢复时不带旧标识以避免主键冲突
        triple_columns = [
            column for column in backup_triple_cols if column in main_triple_cols and column != "id"
        ]
        if triple_columns:
            column_sql = ", ".join(triple_columns)
            connection.execute(
                f"INSERT INTO main.knowledge_triples ({column_sql}) "
                f"SELECT {column_sql} FROM cleanup_backup.triples "
                "WHERE item_id IN (SELECT id FROM cleanup_backup.items)"
            )
        restored_items = connection.execute("SELECT COUNT(*) FROM cleanup_backup.items").fetchone()[0]
        restored_triples = connection.execute("SELECT COUNT(*) FROM cleanup_backup.triples").fetchone()[0]
        connection.commit()
    finally:
        connection.execute("DETACH DATABASE cleanup_backup")

    return {
        "restored_items": restored_items,
        "restored_triples": restored_triples,
        "backup": str(backup_path),
        "rolled_back_at": now_local_iso(),
        "note": "向量索引未被清理脚本删除；若条目当时已索引，恢复后无需重建。",
    }
