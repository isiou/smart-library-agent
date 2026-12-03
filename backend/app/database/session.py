"""异步 SQLite 会话管理、表结构创建与存量库迁移"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import AsyncGenerator
from pathlib import Path

from sqlalchemy import event, text
from sqlalchemy.engine.url import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import DATABASE_URL, sqlite_file_path
from app.utils.datetimes import now_local_naive


logger = logging.getLogger(__name__)

# 数据库时间语义版本（0 为历史混合时间，1 为全库北京时间墙钟）
BEIJING_TIME_USER_VERSION = 1

# 需要执行 +8 小时迁移的系统时间戳列清单
_BEIJING_SHIFT_COLUMNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("users", ("created_at",)),
    ("books", ("created_at", "updated_at")),
    ("regulations", ("created_at",)),
    ("knowledge_entries", ("created_at", "updated_at")),
    ("chat_sessions", ("created_at", "updated_at")),
    ("chat_messages", ("created_at",)),
    ("user_preference_tags", ("created_at", "updated_at")),
    ("recommendation_records", ("created_at",)),
    ("user_memory_entries", ("created_at", "updated_at")),
    ("special_collection_items", ("created_at", "updated_at", "archived_at")),
    ("knowledge_triples", ("created_at",)),
    ("knowledge_entity_aliases", ("created_at",)),
    ("exhibitions", ("created_at", "updated_at")),
    ("reading_promotions", ("created_at",)),
    ("community_groups", ("created_at", "updated_at")),
    ("community_members", ("created_at",)),
    ("collection_insights", ("created_at",)),
    ("seat_reservations", ("created_at",)),
    ("study_room_reservations", ("created_at",)),
    ("gate_accesses", ("created_at",)),
    ("gate_visit_counts", ("created_at",)),
    ("space_insights", ("created_at",)),
    ("exam_prep_registrations", ("created_at",)),
    ("activities", ("created_at", "updated_at", "refined_at")),
    ("latest_news", ("created_at",)),
    ("sync_settings", ("updated_at",)),
    ("sync_runs", ("started_at", "finished_at")),
    ("reading_articles", ("created_at", "updated_at")),
    ("ai_analyses", ("created_at",)),
    ("catalog_highlights", ("synced_at",)),
    ("catalog_highlight_syncs", ("synced_at",)),
)


def _backup_before_beijing_migration() -> Path | None:
    """在执行时间语义迁移前备份存量 SQLite 数据库"""
    path = Path(sqlite_file_path())
    if not path.exists() or path.stat().st_size == 0:
        return None
    with sqlite3.connect(path) as source:
        version = int(source.execute("PRAGMA user_version").fetchone()[0])
        if version >= BEIJING_TIME_USER_VERSION:
            return None
        has_users_table = (
            source.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'users' LIMIT 1"
            ).fetchone()
            is not None
        )
        has_rows = bool(
            has_users_table and source.execute("SELECT 1 FROM users LIMIT 1").fetchone()
        )
    if not has_rows:
        return None

    backup_dir = path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = now_local_naive().strftime("%Y%m%d-%H%M%S")
    destination = backup_dir / f"{path.stem}-pre-beijing-{stamp}.db"
    try:
        with sqlite3.connect(path) as source, sqlite3.connect(destination) as target:
            source.backup(target)
    except sqlite3.Error as exc:
        raise RuntimeError(f"北京时间迁移前备份失败，已中止：{exc}") from exc
    logger.warning("北京时间迁移前已备份数据库：%s", destination)
    return destination


DATABASE_DIALECT = make_url(DATABASE_URL).get_backend_name()

if DATABASE_DIALECT != "sqlite":
    raise RuntimeError(
        f"This project is SQLite-only, but DATABASE_URL points at {DATABASE_DIALECT!r}.\n"
        f"  Got: {DATABASE_URL}\n"
        "  Expected something like: sqlite+aiosqlite:///./data/db/library.db\n"
        "  Unset DATABASE_URL to use the default, or fix it in backend/.env."
    )

engine = create_async_engine(
    DATABASE_URL,
    echo=False,
    poolclass=NullPool,
    pool_pre_ping=True,
)


@event.listens_for(engine.sync_engine, "connect")
def _set_sqlite_pragma(dbapi_connection, connection_record):
    """配置 SQLite 连接级 PRAGMA 参数"""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA temp_store=MEMORY")
    cursor.execute("PRAGMA busy_timeout=15000")
    # 启用 WAL 日志模式并放宽同步刷盘级别
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.close()


async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _run_migrations(conn) -> None:
    """执行存量表增量补列、索引创建与时间语义迁移"""
    from sqlalchemy import inspect

    async def get_column_names(table_name: str) -> set[str]:
        """查询指定数据表的现有列名集合"""
        columns = await conn.run_sync(
            lambda sync_conn: inspect(sync_conn).get_columns(table_name)
        )
        return {c["name"] for c in columns}

    async def ensure_columns(
        table_name: str, columns_ddl: tuple[tuple[str, str], ...]
    ) -> set[str]:
        """按声明补齐数据表缺失列并返回现有列名集合"""
        existing = await get_column_names(table_name)
        for column, ddl in columns_ddl:
            if column not in existing:
                await conn.execute(
                    text(f"ALTER TABLE {table_name} ADD COLUMN {column} {ddl}")
                )
        return existing

    await ensure_columns(
        "users",
        (
            ("major", "VARCHAR(100)"),
            ("grade", "VARCHAR(20)"),
            ("token_version", "INTEGER NOT NULL DEFAULT 0"),
            ("profile_visibility", "VARCHAR(20) NOT NULL DEFAULT 'peers'"),
            ("show_affiliation", "BOOLEAN NOT NULL DEFAULT 0"),
        ),
    )

    await ensure_columns(
        "regulations",
        (
            ("is_vectorized", "BOOLEAN DEFAULT 0"),
            ("source_url", "VARCHAR(1000)"),
        ),
    )
    # 归一化历史规章分类到 service
    await conn.execute(
        text(
            "UPDATE regulations SET category = 'service' WHERE category IN ('hours', 'membership')"
        )
    )

    await ensure_columns(
        "knowledge_entries",
        (
            ("status", "VARCHAR(20) DEFAULT 'completed'"),
            ("vectorization_version", "INTEGER DEFAULT 0"),
        ),
    )

    # 归一化知识库历史分类与来源别名
    from app.schemas.knowledge import CATEGORY_ALIASES, SOURCE_ALIASES

    for legacy, canonical in CATEGORY_ALIASES.items():
        await conn.execute(
            text(
                "UPDATE knowledge_entries SET category = :canonical WHERE category = :legacy"
            ),
            {"canonical": canonical, "legacy": legacy},
        )
    for legacy, canonical in SOURCE_ALIASES.items():
        await conn.execute(
            text(
                "UPDATE knowledge_entries SET source = :canonical WHERE source = :legacy"
            ),
            {"canonical": canonical, "legacy": legacy},
        )

    # 补齐对话消息扩展字段
    await ensure_columns(
        "chat_messages",
        (
            ("sources", "JSON"),
            ("attachment_name", "VARCHAR(200)"),
            ("attachments", "JSON"),
            ("reasoning", "TEXT"),
            ("reasoning_seconds", "INTEGER"),
            ("tool_steps", "JSON"),
            ("cards", "JSON"),
            ("server_tool_items", "JSON"),
            ("process_steps", "JSON"),
        ),
    )

    # 补齐对话附件远端文件引用字段
    await ensure_columns(
        "chat_attachments",
        (
            ("file_id", "VARCHAR(128)"),
            ("file_expires_at", "DATETIME"),
        ),
    )

    # 补齐会话归属与置顶列及用户索引
    await ensure_columns(
        "chat_sessions",
        (
            ("user_id", "INTEGER"),
            ("pinned", "BOOLEAN NOT NULL DEFAULT 0"),
        ),
    )
    await conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_chat_sessions_user_id ON chat_sessions (user_id)"
        )
    )

    # 补齐书目记录号、索书号及对应索引
    await ensure_columns(
        "books",
        (
            ("marc_no", "VARCHAR(64)"),
            ("call_no", "VARCHAR(64)"),
        ),
    )
    await conn.execute(
        text("CREATE UNIQUE INDEX IF NOT EXISTS ix_books_marc_no ON books (marc_no)")
    )
    await conn.execute(
        text("CREATE INDEX IF NOT EXISTS ix_books_call_no ON books (call_no)")
    )

    # 初始化馆藏 FTS5 虚表、同步触发器与状态记录表
    await conn.execute(
        text(
            "CREATE TABLE IF NOT EXISTS search_index_state ("
            "name TEXT PRIMARY KEY, ready INTEGER NOT NULL DEFAULT 0, updated_at DATETIME)"
        )
    )
    await conn.execute(
        text(
            "INSERT OR IGNORE INTO search_index_state(name, ready) VALUES ('books_fts', 0)"
        )
    )
    try:
        await conn.execute(
            text(
                "CREATE VIRTUAL TABLE IF NOT EXISTS books_fts USING fts5("
                "title, author, isbn, call_no, marc_no, "
                "content='books', content_rowid='id', tokenize='trigram')"
            )
        )
        await conn.execute(text("""
                CREATE TRIGGER IF NOT EXISTS books_fts_ai AFTER INSERT ON books BEGIN
                    INSERT INTO books_fts(rowid, title, author, isbn, call_no, marc_no)
                    VALUES (new.id, new.title, new.author, new.isbn, new.call_no, new.marc_no);
                END
                """))
        await conn.execute(text("""
                CREATE TRIGGER IF NOT EXISTS books_fts_ad AFTER DELETE ON books BEGIN
                    INSERT INTO books_fts(
                        books_fts, rowid, title, author, isbn, call_no, marc_no
                    )
                    VALUES (
                        'delete', old.id, old.title, old.author, old.isbn, old.call_no, old.marc_no
                    );
                END
                """))
        await conn.execute(text("""
                CREATE TRIGGER IF NOT EXISTS books_fts_au AFTER UPDATE ON books BEGIN
                    INSERT INTO books_fts(
                        books_fts, rowid, title, author, isbn, call_no, marc_no
                    )
                    VALUES (
                        'delete', old.id, old.title, old.author, old.isbn, old.call_no, old.marc_no
                    );
                    INSERT INTO books_fts(rowid, title, author, isbn, call_no, marc_no)
                    VALUES (new.id, new.title, new.author, new.isbn, new.call_no, new.marc_no);
                END
                """))
    except OperationalError:
        logger.warning("SQLite FTS5 不可用，馆藏检索回退扫描模式")

    # 补充借阅记录书目外键索引
    await conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_borrowing_records_book_id ON borrowing_records (book_id)"
        )
    )

    # 补充最新消息结构化 HTML 字段
    await ensure_columns("latest_news", (("content_html", "TEXT"),))

    # 补充特藏清理归档字段
    await ensure_columns(
        "special_collection_items",
        (
            ("content_archive", "TEXT"),
            ("archived_at", "DATETIME"),
            ("archive_reason", "VARCHAR(200)"),
        ),
    )

    # 补充展览与站点字段及默认发布状态
    exhibition_cols = await get_column_names("exhibitions")
    if exhibition_cols:
        await ensure_columns(
            "exhibitions",
            (
                ("subtitle", "VARCHAR(300)"),
                ("period", "VARCHAR(100)"),
                ("curator", "VARCHAR(100)"),
                ("description", "TEXT"),
                ("sections", "JSON"),
                ("tags", "JSON"),
                ("graph_nodes", "JSON"),
                ("layout", "JSON"),
                ("sources", "JSON"),
                ("status", "VARCHAR(20) DEFAULT 'published'"),
                ("updated_at", "DATETIME"),
            ),
        )
        await conn.execute(
            text("UPDATE exhibitions SET status = 'published' WHERE status IS NULL")
        )
        await conn.execute(
            text(
                "UPDATE exhibitions SET updated_at = created_at WHERE updated_at IS NULL"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_exhibitions_status ON exhibitions (status)"
            )
        )

    stop_cols = await get_column_names("exhibition_stops")
    if stop_cols and "section_index" not in stop_cols:
        await conn.execute(
            text(
                "ALTER TABLE exhibition_stops ADD COLUMN section_index INTEGER DEFAULT 0"
            )
        )

    # 补充活动 AI 整理字段并重置遗留运行态
    activities_cols = await get_column_names("activities")
    if activities_cols:
        await ensure_columns(
            "activities",
            (
                ("content_raw", "TEXT"),
                ("refine_status", "VARCHAR(20) DEFAULT 'pending'"),
                ("refined_at", "DATETIME"),
                ("refine_provider", "VARCHAR(20)"),
                ("refine_notes", "TEXT"),
                ("field_evidence", "JSON"),
                ("field_verified", "JSON"),
                ("field_confidence", "JSON"),
            ),
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_activities_refine_status ON activities (refine_status)"
            )
        )
        # 重置进程中断遗留的 running 状态
        await conn.execute(
            text(
                "UPDATE activities SET refine_status = 'failed' WHERE refine_status = 'running'"
            )
        )

    # 补充存量库高频查询索引
    for ddl in (
        "CREATE INDEX IF NOT EXISTS ix_books_title ON books (title)",
        "CREATE INDEX IF NOT EXISTS ix_books_location_id ON books (location_id)",
        "CREATE INDEX IF NOT EXISTS ix_knowledge_triples_predicate ON knowledge_triples (predicate)",
        "CREATE INDEX IF NOT EXISTS ix_chat_sessions_updated_at ON chat_sessions (updated_at)",
        "CREATE INDEX IF NOT EXISTS ix_knowledge_entries_updated_at ON knowledge_entries (updated_at)",
    ):
        await conn.execute(text(ddl))

    # 重建带 WHERE 条件的导入幂等键部分唯一索引
    marker_filter = "source_url LIKE 'libdata:scholar:%' OR source_url LIKE 'demo:%'"
    index_def = (
        await conn.execute(
            text(
                "SELECT sql FROM sqlite_master "
                "WHERE type='index' AND name='ix_special_collection_items_source_url'"
            )
        )
    ).scalar()
    if index_def is not None and "WHERE" not in index_def.upper():
        await conn.execute(text("DROP INDEX ix_special_collection_items_source_url"))
        index_def = None

    # 建索引前检测重复导入记录并告警跳过
    duplicated = (
        await conn.execute(
            text(
                "SELECT source_url, COUNT(*) FROM special_collection_items "
                f"WHERE ({marker_filter}) "
                "GROUP BY source_url HAVING COUNT(*) > 1 ORDER BY COUNT(*) DESC LIMIT 20"
            )
        )
    ).all()
    if duplicated:
        logger.error(
            "special_collection_items.source_url 有 %d 组重复，未建唯一索引；"
            "请清理这些条目后重启（导入幂等键要求唯一）：%s",
            len(duplicated),
            ", ".join(f"{row[0]}×{row[1]}" for row in duplicated),
        )
    elif index_def is None:
        await conn.execute(
            text(
                "CREATE UNIQUE INDEX ix_special_collection_items_source_url "
                f"ON special_collection_items (source_url) WHERE {marker_filter}"
            )
        )

    # 执行存量库 UTC 到北京时间墙钟一次性迁移
    version = int((await conn.execute(text("PRAGMA user_version"))).scalar() or 0)
    if version < BEIJING_TIME_USER_VERSION:
        for table, columns in _BEIJING_SHIFT_COLUMNS:
            existing = await get_column_names(table)
            for column in columns:
                if column not in existing:
                    continue
                await conn.execute(
                    text(
                        f'UPDATE "{table}" SET "{column}" = '
                        f'datetime("{column}", \'+8 hours\') WHERE "{column}" IS NOT NULL'
                    )
                )

        latest_columns = await get_column_names("latest_news")
        if "updated_at" in latest_columns:
            # 仅迁移 +8 小时后与 last_seen_at 对齐的 UTC 历史行
            if "last_seen_at" in latest_columns:
                condition = (
                    "last_seen_at IS NULL OR "
                    "abs(strftime('%s', datetime(updated_at, '+8 hours')) "
                    "- strftime('%s', last_seen_at)) <= 7200"
                )
            else:
                condition = "1 = 1"
            await conn.execute(
                text(
                    "UPDATE latest_news "
                    "SET updated_at = datetime(updated_at, '+8 hours') "
                    "WHERE updated_at IS NOT NULL AND " + condition
                )
            )

        await conn.execute(text(f"PRAGMA user_version = {BEIJING_TIME_USER_VERSION}"))
        logger.warning("数据库时间语义已迁移为北京时间（UTC+8）")


async def init_database() -> None:
    """初始化数据库表结构并执行存量迁移"""
    from app.database.models import Base

    # 在工作线程中执行迁移前全库备份
    await asyncio.to_thread(_backup_before_beijing_migration)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await _run_migrations(conn)


async def close_database() -> None:
    """释放异步数据库引擎连接池"""
    await engine.dispose()


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """生成请求级异步数据库会话"""
    async with async_session() as session:
        yield session
