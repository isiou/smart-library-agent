"""存量库迁移守卫：给已有表补列必须走 `_run_migrations`。

`Base.metadata.create_all` 只创建缺失的表，表已存在时它什么都不做 —— 即使模型里
多了新列。因此「模型有列、`_run_migrations` 没补」是存量库首次写入即失败的根因。

两层守卫：

  - `TestLegacySchemaUpgrade` 在一份一次性临时库上建好全部表，把迁移负责补的列
    真的删掉，再跑一次 `_run_migrations` 并检查列回来了。这条会随迁移代码一起失败，
    而不是随字符串改写一起失败。
  - 下面的源码断言作为兜底，覆盖那些带索引/外键、无法安全 DROP COLUMN 的列。
"""

from __future__ import annotations

import pathlib

from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool


# 无索引、无外键、无 CHECK 约束的列：SQLite 的 DROP COLUMN 对这几种都会拒绝，
# 因此只对它们做「删掉再补回来」的真迁移验证。
RESTORED_COLUMNS = [
    ("chat_messages", "tool_steps"),
    ("chat_messages", "reasoning"),
    ("chat_messages", "attachment_name"),
    ("chat_messages", "sources"),
    ("activities", "content_raw"),
    ("activities", "field_evidence"),
    ("latest_news", "content_html"),
    ("knowledge_entries", "status"),
    ("regulations", "is_vectorized"),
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
                    await conn.execute(text(f"ALTER TABLE {table} DROP COLUMN {column}"))
            async with engine.begin() as conn:
                await _run_migrations(conn)

            async with engine.connect() as conn:
                for table, column in RESTORED_COLUMNS:
                    columns = await conn.run_sync(
                        lambda sync_conn, t=table: inspect(sync_conn).get_columns(t)
                    )
                    names = {item["name"] for item in columns}
                    assert column in names, f"{table}.{column} 没有被迁移补回，存量库会首次写入即失败"
        finally:
            await engine.dispose()


class TestChatSessionUserIdMigration:
    """`chat_sessions.user_id` 由建表之后的提交加入模型，存量库必须能补上这一列。"""

    def test_model_declares_the_column(self):
        from app.database.models import ChatSession

        assert "user_id" in ChatSession.__table__.columns

    def test_migration_covers_the_column(self):
        """列加了但没进 `_run_migrations`，早于该提交的库会在首次写入会话时报缺列。"""
        assert "chat_sessions ADD COLUMN user_id" in _session_source()

    def test_migration_covers_the_index(self):
        """模型上这一列是索引列，`create_all` 同样不会给已有表补索引。"""
        assert "ix_chat_sessions_user_id" in _session_source()


class TestChatMessageToolStepsContract:
    """助手消息的工具步骤按结构化的 `tool_steps` 落库并回放。

    `tool_steps` 存 `[{tool, status, summary}]`（summary 由服务端算好），替代只写不读、
    且把模型原始检索内容（含 `[参考 N] (相关度)` 内部标记）塞进库的旧 `tools_used`。
    三层缺一层（模型列 / 迁移 / 响应字段），刷新后的「过程」时间线就会静默丢失。
    """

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
