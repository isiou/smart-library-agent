"""
馆藏总数口径与管理端图书检索
"""

from __future__ import annotations


def _admin_headers(client) -> dict:
    resp = client.post("/api/v1/auth/login", data={"username": "admin", "password": "123456"})
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_book_stats_are_consistent(client):
    resp = client.get("/api/v1/books/stats")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total_books"] >= body["categorized_books"] >= 0


def test_admin_book_search_matches_title_and_identifier(client):
    admin = _admin_headers(client)
    created = client.post(
        "/api/v1/admin/books",
        json={"title": "检索契约测试书", "author": "测试作者", "isbn": "9780000000001"},
        headers=admin,
    )
    assert created.status_code in {200, 201}, created.text
    book = created.json()
    try:
        by_title = client.get("/api/v1/admin/books", params={"q": "检索契约"}, headers=admin)
        assert by_title.status_code == 200
        assert any(item["id"] == book["id"] for item in by_title.json()["items"])

        by_isbn = client.get("/api/v1/admin/books", params={"q": "9780000000001"}, headers=admin)
        assert by_isbn.status_code == 200
        assert any(item["id"] == book["id"] for item in by_isbn.json()["items"])
    finally:
        client.delete(f"/api/v1/admin/books/{book['id']}", headers=admin)
