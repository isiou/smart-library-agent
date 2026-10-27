"""AI 虚拟策展：输出契约、CRUD 与权限。

策展是唯一会把大模型输出直接变成「对外展线」的功能，所以测试盯着三件事：

1. 模型输出里的章节 / 标签 / 图谱节点 / 版式都被解析并校验；
2. 编造的藏品 id 会被丢弃；
3. 草稿默认不公开，发布 / 更新 / 删除都需要管理员。
"""

from __future__ import annotations

import json

import pytest

from app.database.models import SpecialCollectionItem
from app.database.session import async_session
from app.services import special_collection_service as scs


def _curation_payload(item_id: int) -> dict:
    return {
        "title": "红树与海岸：一条展线",
        "subtitle": "从一株红树读到一片海岸",
        "period": "2011–2025",
        "theme": "红树林修复与海岸生态",
        "narrative": "从红树林的根系讲到海岸带的社区。",
        "sections": [
            {"title": "起：红树", "description": "从一株红树开始。", "stop_orders": [1]},
            {"title": "承：海岸", "description": "把视角推向海岸带。", "stop_orders": [2]},
        ],
        "stops": [
            {
                "item_id": item_id,
                "title": "红树学人",
                "caption": "一位研究者的论文与田野。",
                "section": "起：红树",
            },
            {
                "item_id": item_id,
                "title": "海岸档案",
                "caption": "海岸带的影像与记录。",
                "section": "承：海岸",
            },
        ],
        "tags": ["红树林", "海岸生态"],
        "graph_nodes": [
            {"name": "陈嘉庚", "kind": "person", "relation": "校主"},
            {"name": "不存在的实体", "kind": "person", "relation": "编造"},
        ],
        "layout": {"style": "时间线", "columns": 2, "notes": "入口放红树年轮。"},
    }


class TestParseCuration:
    def test_sections_tags_graph_nodes_and_layout_are_parsed(self):
        parsed = scs._parse_curation(
            json.dumps(_curation_payload(7)),
            {7},
            allowed_entities={"陈嘉庚"},
            stop_count=6,
        )
        assert parsed is not None
        assert parsed.subtitle == "从一株红树读到一片海岸"
        assert parsed.period == "2011–2025"
        assert [stop["section_index"] for stop in parsed.stops] == [0, 1]
        assert [section["title"] for section in parsed.sections] == ["起：红树", "承：海岸"]
        assert parsed.sections[0]["stop_orders"] == [1]
        assert parsed.tags == ["红树林", "海岸生态"]
        # 编造的图节点必须被过滤，真实实体保留
        assert [node["name"] for node in parsed.graph_nodes] == ["陈嘉庚"]
        assert parsed.layout["columns"] == 2

    def test_fabricated_item_ids_are_dropped(self):
        parsed = scs._parse_curation(json.dumps(_curation_payload(999)), {7}, stop_count=6)
        assert parsed is None

    def test_stop_count_caps_the_route(self):
        payload = _curation_payload(7)
        payload["sections"] = [{"title": "唯一章节", "stop_orders": [1, 2, 3]}]
        payload["stops"] = [
            {"item_id": 7, "title": f"展项 {index}", "caption": "", "section": "唯一章节"}
            for index in range(5)
        ]
        parsed = scs._parse_curation(json.dumps(payload), {7}, stop_count=3)
        assert parsed is not None
        assert len(parsed.stops) == 3

    def test_missing_sections_falls_back_to_one_route(self):
        payload = {
            "title": "无章节展线",
            "stops": [{"item_id": 7, "title": "展项", "caption": ""}],
        }
        parsed = scs._parse_curation(json.dumps(payload), {7}, stop_count=6)
        assert parsed is not None
        assert parsed.sections[0]["title"] == "展线"
        assert parsed.sections[0]["stop_orders"] == [1]


@pytest.fixture
def fake_curation(monkeypatch, graph_corpus):
    """不调用大模型，但走完整的候选检索、解析、落库路径。"""
    item_id = graph_corpus["item_ids"][0]
    output = json.dumps(_curation_payload(item_id), ensure_ascii=False)
    monkeypatch.setattr(scs, "generate_text", lambda *args, **kwargs: output)
    monkeypatch.setattr(scs, "retrieve_special", lambda *args, **kwargs: [])
    return item_id


def _create_exhibition(client, headers, wait_for_task, **payload) -> dict:
    """策展生成是后台任务：POST 返回 202，展线详情在任务结果里。"""
    response = client.post("/api/v1/special-collections/exhibitions", json=payload, headers=headers)
    assert response.status_code == 202, response.text
    task = wait_for_task(client, headers, response.json()["task_id"])
    assert task["status"] == "done", task
    return task["result"]


class TestCurationCrud:
    def test_admin_creates_a_draft(self, client, login_headers, fake_curation, wait_for_task):
        body = _create_exhibition(
            client,
            login_headers(client, "admin"),
            wait_for_task,
            theme="红树林修复",
            description="从卢昌义教授讲到嘉庚学院的海洋生态",
            stop_count=3,
        )
        assert body["status"] == "draft"
        assert body["subtitle"] == "从一株红树读到一片海岸"
        assert body["period"] == "2011–2025"
        assert body["description"].startswith("从卢昌义教授")
        assert body["sections"] and body["tags"] and body["graph_nodes"]
        assert body["layout"]["style"] == "时间线"

    def test_draft_is_hidden_from_public_until_published(
        self, client, login_headers, fake_curation, wait_for_task
    ):
        admin_headers = login_headers(client, "admin")
        created = _create_exhibition(
            client, admin_headers, wait_for_task, theme="红树林修复", description="面向新生"
        )
        public_list = client.get("/api/v1/special-collections/exhibitions").json()
        assert all(row["id"] != created["id"] for row in public_list)
        assert client.get(f"/api/v1/special-collections/exhibitions/{created['id']}").status_code == 404

        published = client.patch(
            f"/api/v1/special-collections/exhibitions/{created['id']}/status",
            json={"status": "published"},
            headers=admin_headers,
        )
        assert published.status_code == 200
        assert published.json()["status"] == "published"
        public_list = client.get("/api/v1/special-collections/exhibitions").json()
        assert any(row["id"] == created["id"] for row in public_list)
        assert client.get(f"/api/v1/special-collections/exhibitions/{created['id']}").status_code == 200

    def test_update_and_delete(self, client, login_headers, fake_curation, wait_for_task):
        admin_headers = login_headers(client, "admin")
        created = _create_exhibition(
            client, admin_headers, wait_for_task, theme="红树林修复", description="更新测试"
        )
        updated = client.put(
            f"/api/v1/special-collections/exhibitions/{created['id']}",
            json={"title": "更新后的展线", "tags": ["新标签"]},
            headers=admin_headers,
        )
        assert updated.status_code == 200
        assert updated.json()["title"] == "更新后的展线"
        assert updated.json()["tags"] == ["新标签"]

        deleted = client.delete(
            f"/api/v1/special-collections/exhibitions/{created['id']}",
            headers=admin_headers,
        )
        assert deleted.status_code == 200
        assert client.get(f"/api/v1/special-collections/exhibitions/{created['id']}").status_code == 404

    def test_published_line_cannot_be_emptied_by_put(
        self, client, login_headers, fake_curation, wait_for_task
    ):
        admin_headers = login_headers(client, "admin")
        created = _create_exhibition(client, admin_headers, wait_for_task, theme="红树林修复")
        published = client.patch(
            f"/api/v1/special-collections/exhibitions/{created['id']}/status",
            json={"status": "published"},
            headers=admin_headers,
        )
        assert published.status_code == 200
        emptied = client.put(
            f"/api/v1/special-collections/exhibitions/{created['id']}",
            json={"stops": []},
            headers=admin_headers,
        )
        assert emptied.status_code == 422
        still = client.get(f"/api/v1/special-collections/exhibitions/{created['id']}").json()
        assert still["stops"]
        client.delete(
            f"/api/v1/special-collections/exhibitions/{created['id']}",
            headers=admin_headers,
        )

    def test_guest_and_non_admin_are_rejected(self, client, login_headers, fake_curation, wait_for_task):
        assert (
            client.post(
                "/api/v1/special-collections/exhibitions",
                json={"theme": "x"},
            ).status_code
            == 401
        )
        headers = login_headers(client, "student1")
        assert (
            client.post(
                "/api/v1/special-collections/exhibitions",
                json={"theme": "x"},
                headers=headers,
            ).status_code
            == 403
        )
        # 已存在展线的管理操作也必须拒绝，不能只守 POST。
        created = _create_exhibition(client, login_headers(client, "admin"), wait_for_task, theme="权限测试")
        assert (
            client.put(
                f"/api/v1/special-collections/exhibitions/{created['id']}",
                json={"title": "越权"},
                headers=headers,
            ).status_code
            == 403
        )
        assert (
            client.patch(
                f"/api/v1/special-collections/exhibitions/{created['id']}/status",
                json={"status": "archived"},
                headers=headers,
            ).status_code
            == 403
        )
        assert (
            client.delete(
                f"/api/v1/special-collections/exhibitions/{created['id']}",
                headers=headers,
            ).status_code
            == 403
        )

    def test_publishing_an_empty_line_is_rejected(self, client, login_headers):
        """直接构造一条空展线，发布必须 422。"""
        from app.cli.support import connect_sqlite

        connection = connect_sqlite()
        try:
            cursor = connection.execute(
                "INSERT INTO exhibitions (title, status, stops) VALUES (?, ?, ?)",
                ("空展线", "draft", "[]"),
            )
            connection.commit()
            exhibition_id = cursor.lastrowid
        finally:
            connection.close()

        resp = client.patch(
            f"/api/v1/special-collections/exhibitions/{exhibition_id}/status",
            json={"status": "published"},
            headers=login_headers(client, "admin"),
        )
        assert resp.status_code == 422


class TestCurationCandidateVisibility:
    async def test_semantic_hits_cannot_smuggle_archived_items(self, graph_corpus, monkeypatch):
        async with async_session() as session:
            archived = SpecialCollectionItem(
                title="归档策展条目",
                collection_type="hongshu",
                status="archived",
                source_url="test:curation:archived",
            )
            session.add(archived)
            await session.commit()
            await session.refresh(archived)
            try:
                active_id = graph_corpus["item_ids"][0]
                hits = [
                    {
                        "item_id": str(archived.id),
                        "title": archived.title,
                        "collection_type": "红树学人档案",
                        "snippet": "不应入选",
                        "score": 0.99,
                    },
                    {
                        "item_id": str(active_id),
                        "title": "图谱语料：嘉庚沿革",
                        "collection_type": "闽南地方文献",
                        "snippet": "可以入选",
                        "score": 0.8,
                    },
                ]
                monkeypatch.setattr(scs, "retrieve_special", lambda *args, **kwargs: hits)
                items = await scs._curation_candidates(
                    session,
                    theme="测试",
                    description="",
                    collection_type=None,
                    item_ids=None,
                    limit=10,
                )
                assert all(item.status != "archived" for item in items)
                assert all(item.id != archived.id for item in items)
            finally:
                await session.delete(archived)
                await session.commit()
