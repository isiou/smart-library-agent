"""数据库会话与建表/迁移：只支持 SQLite，单写者语义下用 `NullPool` 避免句柄被多任务共享。"""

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

# 数据库时间语义版本：0 = 旧库 UTC/业务时间混合，1 = 全库北京时间墙钟。
BEIJING_TIME_USER_VERSION = 1

# 只迁移确定为 UTC 的系统时间列；活动起止、借阅、空间等业务本地时间列不能加 8 小时。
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
    """在时间语义迁移前复制一份数据库；没有存量数据时跳过。"""
    path = Path(sqlite_file_path())
    if not path.exists() or path.stat().st_size == 0:
        return None
    try:
        with sqlite3.connect(path) as source:
            version = int(source.execute("PRAGMA user_version").fetchone()[0])
            if version >= BEIJING_TIME_USER_VERSION:
                return None
            try:
                has_rows = source.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None
            except sqlite3.Error:
                has_rows = False
    except sqlite3.Error:
        # 首次建库时文件可能还不存在；此时没有数据需要备份。
        return None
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
    """逐连接的 SQLite 设置，五条 PRAGMA 一条都不能删（各自作用见 `AGENTS.md` 的数据库一节）。"""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA temp_store=MEMORY")
    cursor.execute("PRAGMA busy_timeout=15000")
    # journal_mode 持久化在数据库文件里；逐连接设置无害，还让新库首次连接即采用。
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.close()


async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _run_migrations(conn) -> None:
    """给存量表补缺失的列与索引，`create_all` 只建缺失的表、不会给已有表加列。"""
    from sqlalchemy import inspect

    async def get_column_names(table_name: str) -> set[str]:
        """读取指定表的列名集合。"""
        columns = await conn.run_sync(lambda sync_conn: inspect(sync_conn).get_columns(table_name))
        return {c["name"] for c in columns}

    users_cols = await get_column_names("users")
    if "major" not in users_cols:
        await conn.execute(text("ALTER TABLE users ADD COLUMN major VARCHAR(100)"))
    if "grade" not in users_cols:
        await conn.execute(text("ALTER TABLE users ADD COLUMN grade VARCHAR(20)"))
    if "token_version" not in users_cols:
        await conn.execute(text("ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0"))
    if "profile_visibility" not in users_cols:
        await conn.execute(
            text("ALTER TABLE users ADD COLUMN profile_visibility VARCHAR(20) NOT NULL DEFAULT 'peers'")
        )
    if "show_affiliation" not in users_cols:
        await conn.execute(text("ALTER TABLE users ADD COLUMN show_affiliation BOOLEAN NOT NULL DEFAULT 0"))

    regs_cols = await get_column_names("regulations")
    if "is_vectorized" not in regs_cols:
        await conn.execute(text("ALTER TABLE regulations ADD COLUMN is_vectorized BOOLEAN DEFAULT 0"))
    if "source_url" not in regs_cols:
        await conn.execute(text("ALTER TABLE regulations ADD COLUMN source_url VARCHAR(1000)"))
    # 规章分类幂等收敛为 borrowing / conduct / service，存量 hours/membership 并入服务指南。
    await conn.execute(
        text("UPDATE regulations SET category = 'service' WHERE category IN ('hours', 'membership')")
    )

    entries_cols = await get_column_names("knowledge_entries")
    if "status" not in entries_cols:
        await conn.execute(
            text("ALTER TABLE knowledge_entries ADD COLUMN status VARCHAR(20) DEFAULT 'completed'")
        )
    if "vectorization_version" not in entries_cols:
        await conn.execute(
            text("ALTER TABLE knowledge_entries ADD COLUMN vectorization_version INTEGER DEFAULT 0")
        )

    # 旧英文代码与 `feq` 拼写幂等迁移为界面显示的中文值；新写入由 Pydantic 归一化。
    from app.schemas.knowledge import CATEGORY_ALIASES, SOURCE_ALIASES

    for legacy, canonical in CATEGORY_ALIASES.items():
        await conn.execute(
            text("UPDATE knowledge_entries SET category = :canonical WHERE category = :legacy"),
            {"canonical": canonical, "legacy": legacy},
        )
    for legacy, canonical in SOURCE_ALIASES.items():
        await conn.execute(
            text("UPDATE knowledge_entries SET source = :canonical WHERE source = :legacy"),
            {"canonical": canonical, "legacy": legacy},
        )

    # chat_messages：对话「参考 N 条来源」面板用的结构化 RAG 引用
    messages_cols = await get_column_names("chat_messages")
    if "sources" not in messages_cols:
        await conn.execute(text("ALTER TABLE chat_messages ADD COLUMN sources JSON"))
    # 附件名：刷新后仍要能看到「这条消息带过哪个文件」，见 ChatMessage.attachment_name。
    if "attachment_name" not in messages_cols:
        await conn.execute(text("ALTER TABLE chat_messages ADD COLUMN attachment_name VARCHAR(200)"))
    # 多附件摘要：一张消息卡片可能带多个文件；attachment_name 继续兼容旧消息。
    if "attachments" not in messages_cols:
        await conn.execute(text("ALTER TABLE chat_messages ADD COLUMN attachments JSON"))
    # 思考内容与耗时：同样要能回放，否则刷新后「已思考」整块消失。
    if "reasoning" not in messages_cols:
        await conn.execute(text("ALTER TABLE chat_messages ADD COLUMN reasoning TEXT"))
    if "reasoning_seconds" not in messages_cols:
        await conn.execute(text("ALTER TABLE chat_messages ADD COLUMN reasoning_seconds INTEGER"))
    # 结构化工具步骤（历史回放），替代只写不读且塞了模型内部内容的 tools_used。
    if "tool_steps" not in messages_cols:
        await conn.execute(text("ALTER TABLE chat_messages ADD COLUMN tool_steps JSON"))
    # 结构化结果卡片（书目与馆藏位置）：刷新后要能重建卡片与内嵌反馈。
    if "cards" not in messages_cols:
        await conn.execute(text("ALTER TABLE chat_messages ADD COLUMN cards JSON"))
    # 服务端联网工具的原始 item：多轮历史回放要原样回传上游，缺列时写入助手消息失败。
    if "server_tool_items" not in messages_cols:
        await conn.execute(text("ALTER TABLE chat_messages ADD COLUMN server_tool_items JSON"))
    # 思考与工具的交错时间线：只靠 reasoning + tool_steps 无法恢复工具在思考中的位置。
    if "process_steps" not in messages_cols:
        await conn.execute(text("ALTER TABLE chat_messages ADD COLUMN process_steps JSON"))

    # chat_attachments：附件双轨的 Files API 引用与过期时间
    attachment_cols = await get_column_names("chat_attachments")
    if "file_id" not in attachment_cols:
        await conn.execute(text("ALTER TABLE chat_attachments ADD COLUMN file_id VARCHAR(128)"))
    if "file_expires_at" not in attachment_cols:
        await conn.execute(text("ALTER TABLE chat_attachments ADD COLUMN file_expires_at DATETIME"))

    # `user_id` 是建表后加的列：存量库要补列与索引，否则首次写入会话失败或退化为全表扫描。
    sessions_cols = await get_column_names("chat_sessions")
    if "user_id" not in sessions_cols:
        await conn.execute(text("ALTER TABLE chat_sessions ADD COLUMN user_id INTEGER"))
    if "pinned" not in sessions_cols:
        await conn.execute(text("ALTER TABLE chat_sessions ADD COLUMN pinned BOOLEAN NOT NULL DEFAULT 0"))
    await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_chat_sessions_user_id ON chat_sessions (user_id)"))

    # `marc_no` 是导入幂等键，需唯一索引；SQLite 允许多个 NULL，存量行无需回填。
    books_cols = await get_column_names("books")
    if "marc_no" not in books_cols:
        await conn.execute(text("ALTER TABLE books ADD COLUMN marc_no VARCHAR(64)"))
    await conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_books_marc_no ON books (marc_no)"))
    if "call_no" not in books_cols:
        await conn.execute(text("ALTER TABLE books ADD COLUMN call_no VARCHAR(64)"))
    await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_books_call_no ON books (call_no)"))

    # FTS5 trigram 索引与就绪标记；FTS5 不可用时只留标记表，搜索自动回退，启动不能失败。
    await conn.execute(
        text(
            "CREATE TABLE IF NOT EXISTS search_index_state ("
            "name TEXT PRIMARY KEY, ready INTEGER NOT NULL DEFAULT 0, updated_at DATETIME)"
        )
    )
    await conn.execute(text("INSERT OR IGNORE INTO search_index_state(name, ready) VALUES ('books_fts', 0)"))
    try:
        await conn.execute(
            text(
                "CREATE VIRTUAL TABLE IF NOT EXISTS books_fts USING fts5("
                "title, author, isbn, call_no, marc_no, "
                "content='books', content_rowid='id', tokenize='trigram')"
            )
        )
        await conn.execute(
            text(
                """
                CREATE TRIGGER IF NOT EXISTS books_fts_ai AFTER INSERT ON books BEGIN
                    INSERT INTO books_fts(rowid, title, author, isbn, call_no, marc_no)
                    VALUES (new.id, new.title, new.author, new.isbn, new.call_no, new.marc_no);
                END
                """
            )
        )
        await conn.execute(
            text(
                """
                CREATE TRIGGER IF NOT EXISTS books_fts_ad AFTER DELETE ON books BEGIN
                    INSERT INTO books_fts(
                        books_fts, rowid, title, author, isbn, call_no, marc_no
                    )
                    VALUES (
                        'delete', old.id, old.title, old.author, old.isbn, old.call_no, old.marc_no
                    );
                END
                """
            )
        )
        await conn.execute(
            text(
                """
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
                """
            )
        )
    except OperationalError:
        logger.warning("SQLite FTS5 unavailable; books search will use scan fallback")

    # 补 `borrowing_records.book_id` 索引；缺了它馆藏分析的 NOT EXISTS 关联子查询会全表扫描。
    await conn.execute(
        text("CREATE INDEX IF NOT EXISTS ix_borrowing_records_book_id ON borrowing_records (book_id)")
    )

    # 最新消息正文的结构化 HTML；旧行补空列后由同步流程按需回填，可退回 content 纯文本。
    latest_news_cols = await get_column_names("latest_news")
    if "content_html" not in latest_news_cols:
        await conn.execute(text("ALTER TABLE latest_news ADD COLUMN content_html TEXT"))

    # 特藏条目的清理/归档列；不补列时存量库首次写归档状态会失败。
    special_cols = await get_column_names("special_collection_items")
    for column, ddl in (
        ("content_archive", "TEXT"),
        ("archived_at", "DATETIME"),
        ("archive_reason", "VARCHAR(200)"),
    ):
        if column not in special_cols:
            await conn.execute(text(f"ALTER TABLE special_collection_items ADD COLUMN {column} {ddl}"))

    # 策展相关列；存量行必须默认 published，升级后不能集体消失。
    exhibition_cols = await get_column_names("exhibitions")
    if exhibition_cols:
        for column, ddl in (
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
        ):
            if column not in exhibition_cols:
                await conn.execute(text(f"ALTER TABLE exhibitions ADD COLUMN {column} {ddl}"))
        await conn.execute(text("UPDATE exhibitions SET status = 'published' WHERE status IS NULL"))
        await conn.execute(text("UPDATE exhibitions SET updated_at = created_at WHERE updated_at IS NULL"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_exhibitions_status ON exhibitions (status)"))

    stop_cols = await get_column_names("exhibition_stops")
    if stop_cols and "section_index" not in stop_cols:
        await conn.execute(text("ALTER TABLE exhibition_stops ADD COLUMN section_index INTEGER DEFAULT 0"))

    # AI 整理所需的列；activities 表早已建出，必须走迁移补列。
    activities_cols = await get_column_names("activities")
    if activities_cols:
        for column, ddl in (
            ("content_raw", "TEXT"),
            ("refine_status", "VARCHAR(20) DEFAULT 'pending'"),
            ("refined_at", "DATETIME"),
            ("refine_provider", "VARCHAR(20)"),
            ("refine_notes", "TEXT"),
            ("field_evidence", "JSON"),
            ("field_verified", "JSON"),
            ("field_confidence", "JSON"),
        ):
            if column not in activities_cols:
                await conn.execute(text(f"ALTER TABLE activities ADD COLUMN {column} {ddl}"))
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_activities_refine_status ON activities (refine_status)")
        )
        # 进程重启后 running 整理必须标 failed；放在补列之后，旧表可能还没有 refine_status。
        await conn.execute(
            text("UPDATE activities SET refine_status = 'failed' WHERE refine_status = 'running'")
        )

    # 检索与馆藏分析路径的索引；已有表上的新索引必须走这里，否则老库一直全表扫描。
    for ddl in (
        "CREATE INDEX IF NOT EXISTS ix_books_title ON books (title)",
        "CREATE INDEX IF NOT EXISTS ix_books_location_id ON books (location_id)",
        "CREATE INDEX IF NOT EXISTS ix_knowledge_triples_predicate ON knowledge_triples (predicate)",
        # 列表端点按 updated_at 倒序分页；模型 index=True 只对新库生效，存量库必须在这里补。
        "CREATE INDEX IF NOT EXISTS ix_chat_sessions_updated_at ON chat_sessions (updated_at)",
        "CREATE INDEX IF NOT EXISTS ix_knowledge_entries_updated_at ON knowledge_entries (updated_at)",
    ):
        await conn.execute(text(ddl))

    # 只有带导入标记的行需要 source_url 唯一（幂等键），故建部分唯一索引；IF NOT EXISTS 不替换旧索引，先查定义必要时 DROP 重建。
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

    # 建唯一索引前先查历史重复：有重复时报出清单并跳过，避免启动阶段失败。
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

    # 一次性把 UTC 系统元数据迁到北京时间墙钟；放在所有补列之后，业务本地时间列不在迁移表里。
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
            # updated_at 存有 UTC 与本地墙钟混合值；只迁移 +8 后与 last_seen_at 基本重合的 UTC 行。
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
    """建缺失的表，然后给存量表补列、索引与时间语义迁移。"""
    from app.database.models import Base

    # 备份是同步整库复制，必须下放到线程；只发生在首次时间语义迁移。
    await asyncio.to_thread(_backup_before_beijing_migration)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await _run_migrations(conn)


async def close_database() -> None:
    """释放连接池。"""
    await engine.dispose()


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI 依赖：给出一个 `AsyncSession`；本依赖不自动提交，写操作必须显式 commit。"""
    async with async_session() as session:
        yield session
