"""红树学人档案清理的规则、备份与回滚"""

from __future__ import annotations

import json
import re

import pytest
from sqlalchemy import create_engine

from app.database.models import Base
from app.services import scholar_cleanup_service as cleanup


def _item(**overrides) -> dict:
    """条目信息

    Args:
        overrides: 参数值

    Returns:
        字典结果
    """
    data = {
        "id": 1,
        "title": "Yan, Chongling",
        "creator": "Yan, Chongling",
        "content": "",
        "content_archive": None,
        "description": "共 5 篇论文",
        "status": "completed",
    }
    data.update(overrides)
    return data


def _rules(**overrides) -> cleanup.CleanupRules:
    """rules信息"""
    data = {
        "include_patterns": ["mangrove", "红树"],
        "exclude_patterns": ["retraction"],
        "min_kept_papers": 2,
    }
    data.update(overrides)
    rules = cleanup.CleanupRules(**data)
    rules.compile()
    return rules


class TestLoadRules:
    def test_reads_and_compiles(self, tmp_path):
        """测试读取compiles信息

        Args:
            tmp_path: 参数值
        """
        path = tmp_path / "rules.json"
        path.write_text(
            json.dumps(
                {
                    "collection_type": "hongshu",
                    "source_prefix": "libdata:scholar:",
                    "include_patterns": ["mangrove"],
                    "min_kept_papers": 3,
                }
            ),
            encoding="utf-8",
        )
        rules = cleanup.load_rules(path)
        assert rules.min_kept_papers == 3
        assert rules.include

    def test_empty_include_patterns_is_rejected(self, tmp_path):
        """没有主题规则就无从判断“无关论文”，必须拒绝而不是全部保留/删除"""
        path = tmp_path / "rules.json"
        path.write_text(json.dumps({"include_patterns": []}), encoding="utf-8")
        with pytest.raises(ValueError):
            cleanup.load_rules(path)

    def test_bad_regex_fails_loudly(self, tmp_path):
        """测试badregexfailsloudly信息"""
        path = tmp_path / "rules.json"
        path.write_text(json.dumps({"include_patterns": ["("]}), encoding="utf-8")
        with pytest.raises(re.error):
            cleanup.load_rules(path)


class TestPlanItem:
    def test_trim_keeps_only_topic_lines(self):
        """测试trim保持topiclines信息"""
        content = "\n".join(
            [
                "Mangrove carbon storage | Estuarine Coastal and Shelf Science | 2019",
                "A quantum dot study | Physical Review B | 2018",
                "红树林湿地氮循环 | 生态学报 | 2020",
                "Mangrove root microbiome | Nature Communications | 2021",
            ]
        )
        plan = cleanup.plan_item(_item(content=content), _rules())
        assert plan.action == "trim"
        assert plan.kept_papers == 3
        assert plan.removed_papers == 1
        assert plan.reasons["no_topic_match"] == 1
        assert all("quantum" not in line for line in plan.kept_lines)
        assert plan.description.startswith("共 3 篇")

    def test_below_threshold_archives_item(self):
        """测试belowthresholdarchives条目信息"""
        content = "One mangrove paper | Estuarine Coastal and Shelf Science | 2019"
        plan = cleanup.plan_item(_item(content=content), _rules())
        assert plan.action == "archive"
        assert plan.reasons["below_min_kept"] == 1

    def test_exclusion_pattern_wins_over_topic_match(self):
        """测试exclusion模式winsovertopicmatch信息"""
        content = "\n".join(
            [
                "Mangrove study | Estuarine Coastal and Shelf Science | 2019",
                "RETRACTION: Mangrove study | Estuarine Coastal and Shelf Science | 2020",
                "Another mangrove study | Wetlands | 2021",
            ]
        )
        plan = cleanup.plan_item(_item(content=content), _rules())
        assert plan.kept_papers == 2
        assert any(reason.startswith("excluded:") for reason in plan.reasons)

    def test_archive_content_is_the_source_for_repeated_runs(self):
        """第二次清理必须从 content_archive 重新评估，不能在上次裁短的结果上再裁"""
        archived = "Mangrove A | Wetlands | 2019\nMangrove B | Wetlands | 2020\nUnrelated | X | 2021"
        item = _item(content="Mangrove A", content_archive=archived)
        plan = cleanup.plan_item(item, _rules())
        assert plan.kept_papers == 2
        assert plan.action == "trim"

    def test_already_clean_item_is_a_noop(self):
        """测试already清理条目判断noop信息"""
        content = "Mangrove A | Wetlands | 2019\nMangrove B | Wetlands | 2020"
        plan = cleanup.plan_item(
            _item(
                content=content,
                description=cleanup.describe_papers(content.splitlines()),
            ),
            _rules(),
        )
        assert plan.action == "keep"

    def test_summary_is_closed(self):
        """测试摘要判断closed信息"""
        content = "Mangrove A | Wetlands | 2019\nUnrelated | X | 2020"
        plans = [
            cleanup.plan_item(_item(id=1, content=content), _rules()),
            cleanup.plan_item(_item(id=2, content="Unrelated | X | 2020"), _rules()),
        ]
        summary = cleanup.summarize(plans, _rules())
        assert summary["scanned"] == summary["kept"] + summary["trimmed"] + summary["archived"]
        assert summary["papers_total"] == summary["papers_kept"] + summary["papers_removed"]

    def test_markdown_report_contains_counts_and_rollback(self, tmp_path):
        """测试markdown报告contains统计rollback信息"""
        content = "Mangrove A | Wetlands | 2019\nUnrelated | X | 2020"
        summary = cleanup.summarize([cleanup.plan_item(_item(content=content), _rules())], _rules())
        summary["backup"] = "data/backups/example.db"
        path = cleanup.write_markdown_report(summary, tmp_path / "report.md")
        text = path.read_text(encoding="utf-8")
        assert "裁剪论文" in text
        assert "no_topic_match" in text
        assert "--rollback data/backups/example.db" in text


class TestBackupAndRollback:
    """真实 SQLite 上的 apply → rollback：正文、状态、三元组逐项恢复"""

    def _database(self, tmp_path):
        """数据库信息"""
        path = tmp_path / "library.db"
        engine = create_engine(f"sqlite:///{path.as_posix()}")
        Base.metadata.create_all(engine)
        engine.dispose()
        return path

    def test_apply_then_rollback_restores_everything(self, tmp_path):
        """测试应用thenrollbackrestoreseverything信息

        Args:
            tmp_path: 参数值
        """
        from app.cli.support import connect_sqlite

        path = self._database(tmp_path)
        connection = connect_sqlite(path)
        try:
            connection.executemany(
                "INSERT INTO special_collection_items "
                "(id, title, collection_type, creator, content, description, status, source_url) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        1,
                        "Yan, Chongling",
                        "hongshu",
                        "Yan, Chongling",
                        "Mangrove A | Wetlands | 2019\nMangrove B | Wetlands | 2020\nUnrelated | X | 2021",
                        "共 3 篇论文",
                        "completed",
                        "libdata:scholar:yan",
                    ),
                    (
                        2,
                        "Irrelevant, Author",
                        "hongshu",
                        "Irrelevant, Author",
                        "Quantum dots | Physical Review B | 2018",
                        "共 1 篇论文",
                        "completed",
                        "libdata:scholar:irrelevant",
                    ),
                ],
            )
            connection.executemany(
                "INSERT INTO knowledge_triples "
                "(item_id, subject, predicate, object, subject_type, object_type, confidence, source_span) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        1,
                        "Yan, Chongling",
                        "任职于",
                        "Xiamen Univ",
                        "person",
                        "org",
                        "high",
                        "作者单位",
                    ),
                    (
                        1,
                        "Yan, Chongling",
                        "发表",
                        "Mangrove A",
                        "person",
                        "work",
                        "high",
                        "论文 A",
                    ),
                    (
                        1,
                        "Yan, Chongling",
                        "发表",
                        "Unrelated",
                        "person",
                        "work",
                        "high",
                        "论文 C",
                    ),
                    (
                        2,
                        "Irrelevant, Author",
                        "任职于",
                        "Some Univ",
                        "person",
                        "org",
                        "high",
                        "作者单位",
                    ),
                ],
            )
            connection.commit()

            plans = cleanup.build_plan(connection, _rules())
            assert {plan.item_id: plan.action for plan in plans} == {
                1: "trim",
                2: "archive",
            }

            backup, summary = cleanup.apply_plan(
                connection,
                plans,
                rules=_rules(),
                backup_dir=tmp_path / "backups",
            )
            assert backup is not None and backup.exists()

            content, status = connection.execute(
                "SELECT content, status FROM special_collection_items WHERE id = 1"
            ).fetchone()
            assert "Unrelated" not in content
            assert status == "completed"
            archived_status = connection.execute(
                "SELECT status FROM special_collection_items WHERE id = 2"
            ).fetchone()[0]
            assert archived_status == "archived"
            # 归档不删三元组：图谱按 status 排除它们，回滚才有完整依据
            assert (
                connection.execute("SELECT COUNT(*) FROM knowledge_triples WHERE item_id = 2").fetchone()[0]
                == 1
            )

            stats = cleanup.rollback(connection, backup)
            assert stats["restored_items"] == 2
            content, status = connection.execute(
                "SELECT content, status FROM special_collection_items WHERE id = 1"
            ).fetchone()
            assert "Unrelated" in content
            assert status == "completed"
            assert (
                connection.execute("SELECT COUNT(*) FROM knowledge_triples WHERE item_id = 1").fetchone()[0]
                == 3
            )
            assert (
                connection.execute("SELECT COUNT(*) FROM knowledge_triples WHERE item_id = 2").fetchone()[0]
                == 1
            )
            archived_content, archived_restored_status = connection.execute(
                "SELECT content, status FROM special_collection_items WHERE id = 2"
            ).fetchone()
            assert archived_restored_status == "completed"
            assert "Quantum dots" in archived_content
            assert summary["trimmed"] == 1 and summary["archived"] == 1
        finally:
            connection.close()
