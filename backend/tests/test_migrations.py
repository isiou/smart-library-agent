"""存量库迁移守卫：给已有表补列必须走 `_run_migrations`"""

# 回归绊线：`Base.metadata.create_all` 只创建缺失的表，表已存在时什么都不做，“模型有列、`_run_migrations` 没补”是存量库首次写入即失败的根因

from __future__ import annotations

import pathlib

from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool


# 无索引、无外键、无 CHECK 约束的列：SQLite 的 DROP COLUMN 对这几种都会拒绝，因此只对它们做删掉再补回来的真迁移验证
RESTORED_COLUMNS = [
    ("chat_messages", "tool_steps"),
    ("chat_messages", "process_steps"),
    ("chat_messages", "cards"),
    ("chat_messages", "reasoning"),
    ("chat_messages", "attachment_name"),
    ("chat_messages", "sources"),
    ("activities", "content_raw"),
    ("activities", "field_evidence"),
    ("latest_news", "content_html"),
    ("knowledge_entries", "status"),
    ("regulations", "is_vectorized"),
    ("regulations", "source_url"),
]


def _session_source() -> str:
    from app.database import session as session_module

    return pathlib.Path(session_module.__file__).read_text(encoding="utf-8")


class TestLegacySchemaUpgrade:
    async def test_dropped_columns_come_back_from_migrations(self, tmp_path):
        from app.database.models import Base
        from app.database.session import _run_migrations

        db_path = tmp_path / "legacy.db"
        url = f"sqlite+aiosqlite:///{db_path.as_posix()}"

        engine = create_async_engine(url, poolclass=NullPool)
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            async with engine.begin() as conn:
                for table, column in RESTORED_COLUMNS:
                    await conn.execute(
                        text(f"ALTER TABLE {table} DROP COLUMN {column}")
                    )
            async with engine.begin() as conn:
                await _run_migrations(conn)

            async with engine.connect() as conn:
                for table, column in RESTORED_COLUMNS:
                    columns = await conn.run_sync(
                        lambda sync_conn, t=table: inspect(sync_conn).get_columns(t)
                    )
                    names = {item["name"] for item in columns}
                    assert (
                        column in names
                    ), f"{table}.{column} 没有被迁移补回，存量库会首次写入即失败"
        finally:
            await engine.dispose()


class TestBeijingTimeMigration:
    async def test_only_system_timestamps_shift(self, tmp_path):
        """历史迁移只能加系统 UTC 列的 8 小时，不能动业务本地时间"""
        from app.database.models import Base
        from app.database.session import _run_migrations

        engine = create_async_engine(
            f"sqlite+aiosqlite:///{(tmp_path / 'time-migration.db').as_posix()}",
            poolclass=NullPool,
        )
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
                await conn.execute(
                    text(
                        "INSERT INTO users (username, password_hash, created_at) "
                        "VALUES ('u', 'h', '2026-01-01 00:00:00')"
                    )
                )
                await conn.execute(
                    text(
                        "INSERT INTO activities "
                        "(title, source, status, start_at, end_at, created_at, refined_at) "
                        "VALUES ('a', 'manual', 'published', '2026-01-01 09:30:00', "
                        "'2026-01-01 10:30:00', '2026-01-01 00:00:00', '2026-01-01 01:00:00')"
                    )
                )
                await conn.execute(
                    text(
                        "INSERT INTO latest_news "
                        "(category, title, source_url, reviewed_at, last_seen_at, created_at, "
                        "updated_at, status) VALUES "
                        "('latest', 'n1', 'u1', '2026-01-01 08:00:00', '2026-01-01 08:00:00', "
                        "'2026-01-01 00:00:00', '2026-01-01 00:00:00', 'published'), "
                        "('latest', 'n2', 'u2', '2026-01-01 08:00:00', '2026-01-01 08:00:00', "
                        "'2026-01-01 00:00:00', '2026-01-01 08:00:00', 'published')"
                    )
                )
                await conn.execute(
                    text(
                        "INSERT INTO latest_news_sync_runs (trigger, status, started_at) "
                        "VALUES ('manual', 'completed', '2026-01-01 08:00:00')"
                    )
                )
                await conn.execute(
                    text(
                        "INSERT INTO sync_runs (task, trigger, status, started_at) "
                        "VALUES ('x', 'manual', 'completed', '2026-01-01 00:00:00')"
                    )
                )
                await _run_migrations(conn)

                user_created = (
                    await conn.execute(text("SELECT created_at FROM users"))
                ).scalar_one()
                activity = (
                    await conn.execute(
                        text(
                            "SELECT start_at, end_at, created_at, refined_at FROM activities"
                        )
                    )
                ).one()
                news = (
                    await conn.execute(
                        text(
                            "SELECT created_at, reviewed_at, last_seen_at, updated_at "
                            "FROM latest_news ORDER BY id"
                        )
                    )
                ).all()
                latest_run = (
                    await conn.execute(
                        text("SELECT started_at FROM latest_news_sync_runs")
                    )
                ).scalar_one()
                sync_run = (
                    await conn.execute(text("SELECT started_at FROM sync_runs"))
                ).scalar_one()
                version = (await conn.execute(text("PRAGMA user_version"))).scalar_one()

            assert user_created == "2026-01-01 08:00:00"
            assert activity.start_at == "2026-01-01 09:30:00"
            assert activity.end_at == "2026-01-01 10:30:00"
            assert activity.created_at == "2026-01-01 08:00:00"
            assert activity.refined_at == "2026-01-01 09:00:00"
            assert news[0].created_at == "2026-01-01 08:00:00"
            assert news[0].reviewed_at == "2026-01-01 08:00:00"
            assert news[0].last_seen_at == "2026-01-01 08:00:00"
            assert news[0].updated_at == "2026-01-01 08:00:00"
            # 已经是本地墙钟的 updated_at 不能被再加 8 小时
            assert news[1].updated_at == "2026-01-01 08:00:00"
            assert latest_run == "2026-01-01 08:00:00"
            assert sync_run == "2026-01-01 08:00:00"
            assert version == 1
        finally:
            await engine.dispose()


class TestActivityRefineRunningReset:
    async def test_legacy_activity_refine_status_is_added_before_reset(self, tmp_path):
        """存量库缺 refine_status 时，迁移必须先补列再重置 running"""
        from app.database.models import Base
        from app.database.session import _run_migrations

        engine = create_async_engine(
            f"sqlite+aiosqlite:///{(tmp_path / 'legacy-activities.db').as_posix()}",
            poolclass=NullPool,
        )
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            async with engine.begin() as conn:
                await conn.execute(text("DROP INDEX ix_activities_refine_status"))
                await conn.execute(
                    text("ALTER TABLE activities DROP COLUMN refine_status")
                )
            async with engine.begin() as conn:
                await _run_migrations(conn)
            async with engine.begin() as conn:
                await conn.execute(
                    text(
                        "INSERT INTO activities (title, source, status, refine_status) "
                        "VALUES ('legacy', 'manual', 'published', 'running')"
                    )
                )
            async with engine.begin() as conn:
                await _run_migrations(conn)
                status = (
                    await conn.execute(
                        text(
                            "SELECT refine_status FROM activities WHERE title = 'legacy'"
                        )
                    )
                ).scalar_one()
            assert status == "failed"
        finally:
            await engine.dispose()


class TestSpecialCollectionSourceUrlIndex:
    """导入幂等键只在带标记的行上唯一，管理端来源链接允许重复"""

    async def test_marker_urls_conflict_but_admin_urls_do_not(self, tmp_path):
        from sqlalchemy.exc import IntegrityError

        from app.database.models import Base

        db_path = tmp_path / "unique-index.db"
        engine = create_async_engine(
            f"sqlite+aiosqlite:///{db_path.as_posix()}", poolclass=NullPool
        )
        insert = (
            "INSERT INTO special_collection_items (title, collection_type, source_url) "
            "VALUES (:title, 'hongshu', :url)"
        )
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

            async with engine.begin() as conn:
                for index in range(2):
                    await conn.execute(
                        text(insert),
                        {
                            "title": f"管理端条目{index}",
                            "url": "https://example.com/same-page",
                        },
                    )

            async with engine.begin() as conn:
                await conn.execute(
                    text(insert), {"title": "学者甲", "url": "libdata:scholar:张三"}
                )

            async with engine.begin() as conn:
                try:
                    await conn.execute(
                        text(insert), {"title": "学者乙", "url": "libdata:scholar:张三"}
                    )
                except IntegrityError:
                    pass
                else:
                    raise AssertionError("导入标记相同的两行没有被唯一索引拦住")
        finally:
            await engine.dispose()


class TestChatSessionUserIdMigration:
    """`chat_sessions.user_id` 由建表之后的提交加入模型，存量库必须能补上这一列"""

    def test_model_declares_the_column(self):
        from app.database.models import ChatSession

        assert "user_id" in ChatSession.__table__.columns

    def test_migration_covers_the_column(self):
        """列加了但没进 `_run_migrations`，早于该提交的库会在首次写入会话时报缺列"""
        assert "chat_sessions ADD COLUMN user_id" in _session_source()

    def test_migration_covers_the_index(self):
        """模型上这一列是索引列，`create_all` 同样不会给已有表补索引"""
        assert "ix_chat_sessions_user_id" in _session_source()


class TestListSortColumnIndexes:
    """DB-17：会话列表（chat.py）与知识库列表（knowledge.py）每次请求都按 `updated_at` 倒序分页，存量库必须补上这两列的索引，否则每条列表请求 都是一次全表排序"""

    def test_model_declares_the_indexes(self):
        """新库由 `create_all` 按模型声明建索引；声明缺失时连新库都会全表排序"""
        from app.database.models import ChatSession, KnowledgeEntry

        assert ChatSession.__table__.columns["updated_at"].index is True
        assert KnowledgeEntry.__table__.columns["updated_at"].index is True

    async def test_migration_recreates_dropped_indexes(self, tmp_path):
        """`create_all` 不会给已有表补索引：老库缺这两个索引时必须由 `_run_migrations` 补回"""
        from app.database.models import Base
        from app.database.session import _run_migrations

        engine = create_async_engine(
            f"sqlite+aiosqlite:///{(tmp_path / 'sort-indexes.db').as_posix()}",
            poolclass=NullPool,
        )
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            # 模拟建表早于索引声明的存量库
            async with engine.begin() as conn:
                await conn.execute(text("DROP INDEX ix_chat_sessions_updated_at"))
                await conn.execute(text("DROP INDEX ix_knowledge_entries_updated_at"))
            async with engine.begin() as conn:
                await _run_migrations(conn)

            async with engine.connect() as conn:
                index_names = await conn.run_sync(
                    lambda sync_conn: {
                        index["name"]
                        for table in ("chat_sessions", "knowledge_entries")
                        for index in inspect(sync_conn).get_indexes(table)
                    }
                )
            assert "ix_chat_sessions_updated_at" in index_names
            assert "ix_knowledge_entries_updated_at" in index_names
        finally:
            await engine.dispose()


class TestChatMessageToolStepsContract:
    """助手消息的工具步骤按结构化的 `tool_steps` 落库并回放"""

    # 回归绊线：三层缺一层（模型列、迁移、响应字段），刷新后的过程时间线就会静默丢失

    def test_model_declares_tool_steps(self):
        from app.database.models import ChatMessage

        assert "tool_steps" in ChatMessage.__table__.columns

    def test_migration_covers_the_column(self):
        assert "chat_messages ADD COLUMN tool_steps" in _session_source()

    def test_response_exposes_tool_steps(self):
        from app.schemas.chat import MessageResponse

        assert "tool_steps" in MessageResponse.model_fields

    def test_response_no_longer_exposes_tools_used(self):
        from app.schemas.chat import MessageResponse

        assert "tools_used" not in MessageResponse.model_fields
