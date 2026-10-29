"""
API 风格治理：集合查询别名与统一分页字段
"""

from __future__ import annotations


def test_books_collection_alias_matches_search(client):
    params = {"q": "三体", "page": 1, "size": 5}
    collection = client.get("/api/v1/books", params=params)
    legacy = client.get("/api/v1/books/search", params=params)
    assert collection.status_code == 200, collection.text
    assert legacy.status_code == 200, legacy.text
    assert collection.json()["items"] == legacy.json()["items"]
    assert collection.json()["total"] == legacy.json()["total"]
    assert collection.json()["page"] == 1
    assert collection.json()["size"] == 5


def test_regulations_collection_alias_matches_search(client):
    params = {"q": "借阅", "page": 1, "size": 5}
    collection = client.get("/api/v1/regulations", params=params)
    legacy = client.get("/api/v1/regulations/search", params=params)
    assert collection.status_code == 200, collection.text
    assert legacy.status_code == 200, legacy.text
    assert collection.json()["items"] == legacy.json()["items"]
    assert collection.json()["total"] == legacy.json()["total"]
    assert collection.json()["page"] == 1
    assert collection.json()["size"] == 5


def test_catalog_collection_route_is_registered(client):
    from app.main import app

    paths = {getattr(route, "path", "") for route in app.routes}
    assert "/api/v1/catalog" in paths
    spec = client.get("/openapi.json").json()
    assert "/api/v1/catalog" in spec["paths"]
    assert "/api/v1/catalog/search" in spec["paths"]
