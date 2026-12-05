"""用户资料可见性：默认值、撮合过滤、社群聚合与读者列表"""

from __future__ import annotations

from app.services import interest_graph_service as igs


def _profile(user_id: int, username: str, *, visibility: str, show_affiliation: bool) -> igs.InterestProfile:
    """构造指定可见性设置的读者画像"""
    return igs.InterestProfile(
        user_id=user_id,
        username=username,
        full_name=f"读者{user_id}",
        department=f"院系{user_id}",
        major=f"专业{user_id}",
        grade="2024",
        tags=["文学"],
        profile_visibility=visibility,
        show_affiliation=show_affiliation,
    )


class TestMatchPeersVisibility:
    """伙伴撮合结果的可见性过滤"""

    def test_private_peer_is_excluded_by_default(self):
        """private 读者不出现在默认撮合结果中"""
        me = _profile(1, "me", visibility="peers", show_affiliation=False)
        private = _profile(2, "private", visibility="private", show_affiliation=False)
        peers = _profile(3, "peers", visibility="peers", show_affiliation=False)
        public = _profile(4, "public", visibility="public", show_affiliation=True)

        matches = igs.match_peers(me, [private, peers, public], limit=10)
        ids = {item["user_id"] for item in matches}
        assert ids == {3, 4}

    def test_admin_can_include_private_and_affiliation(self):
        """管理员视图可包含 private 读者并返回院系信息"""
        me = _profile(1, "me", visibility="peers", show_affiliation=False)
        private = _profile(2, "private", visibility="private", show_affiliation=False)

        matches = igs.match_peers(me, [private], limit=10, include_private=True)
        assert matches[0]["user_id"] == 2
        assert matches[0]["department"] == "院系2"

    def test_affiliation_is_hidden_until_enabled(self):
        """未开启 `show_affiliation` 的读者不返回院系与专业"""
        me = _profile(1, "me", visibility="peers", show_affiliation=False)
        peer = _profile(2, "peer", visibility="peers", show_affiliation=False)
        visible_peer = _profile(3, "visible", visibility="peers", show_affiliation=True)

        matches = igs.match_peers(me, [peer, visible_peer], limit=10)
        by_id = {item["user_id"]: item for item in matches}
        assert by_id[2]["department"] is None
        assert by_id[2]["major"] is None
        assert by_id[3]["department"] == "院系3"


class TestCommunityVisibility:
    """社群成员列表的可见性过滤"""

    def test_private_members_are_removed_from_non_admin_view(self):
        """非管理员视图剔除 private 成员并按开关隐藏院系"""
        profiles = {
            1: _profile(1, "me", visibility="public", show_affiliation=False),
            2: _profile(2, "private", visibility="private", show_affiliation=False),
            3: _profile(3, "peer", visibility="peers", show_affiliation=False),
        }
        community = igs.Community(
            name="文学研读社",
            theme="文学",
            keywords=["文学"],
            members=[(1, 0.9), (2, 0.8), (3, 0.7)],
        )

        payload = community.to_dict(
            profiles,
            visible_ids={1, 3},
            viewer_id=1,
            include_affiliation=False,
        )
        assert payload["member_count"] == 2
        assert {m["user_id"] for m in payload["members"]} == {1, 3}
        assert payload["members"][0]["department"] == "院系1"
        assert payload["members"][1]["department"] is None


class TestVisibilityApi:
    """资料可见性设置端点"""

    def test_default_and_update(self, client, student):
        """默认值为 peers 且隐藏院系，更新后立即生效"""
        response = client.get("/api/v1/memory/profile", headers=student)
        assert response.status_code == 200, response.text
        assert response.json()["visibility"] == {
            "profile_visibility": "peers",
            "show_affiliation": False,
        }

        updated = client.patch(
            "/api/v1/memory/profile/visibility",
            json={"profile_visibility": "private", "show_affiliation": True},
            headers=student,
        )
        assert updated.status_code == 200, updated.text
        assert updated.json() == {
            "profile_visibility": "private",
            "show_affiliation": True,
        }

        reloaded = client.get("/api/v1/memory/profile", headers=student)
        assert reloaded.json()["visibility"] == {
            "profile_visibility": "private",
            "show_affiliation": True,
        }

    def test_invalid_visibility_is_rejected(self, client, student):
        """非法可见性取值返回 422"""
        response = client.patch(
            "/api/v1/memory/profile/visibility",
            json={"profile_visibility": "friends", "show_affiliation": False},
            headers=student,
        )
        assert response.status_code == 422


class TestReadersVisibility:
    """读者列表端点的可见性过滤"""

    def test_student_sees_only_public_readers(self, client, student, monkeypatch):
        """学生只看到 public 读者且不含院系信息"""
        profiles = [
            _profile(1, "public", visibility="public", show_affiliation=False),
            _profile(2, "peers", visibility="peers", show_affiliation=False),
            _profile(3, "private", visibility="private", show_affiliation=False),
        ]

        async def fake_snapshot(session):
            """fake快照信息"""
            return profiles, []

        monkeypatch.setattr(igs, "load_snapshot", fake_snapshot)
        response = client.get("/api/v1/community/readers", headers=student)
        assert response.status_code == 200, response.text
        assert [item["username"] for item in response.json()] == ["public"]
        assert response.json()[0]["department"] is None

    def test_admin_sees_all_readers(self, client, admin, monkeypatch):
        """管理员看到全部读者并带院系信息"""
        profiles = [
            _profile(1, "public", visibility="public", show_affiliation=False),
            _profile(2, "peers", visibility="peers", show_affiliation=False),
            _profile(3, "private", visibility="private", show_affiliation=False),
        ]

        async def fake_snapshot(session):
            """fake快照信息"""
            return profiles, []

        monkeypatch.setattr(igs, "load_snapshot", fake_snapshot)
        response = client.get("/api/v1/community/readers", headers=admin)
        assert response.status_code == 200, response.text
        assert {item["username"] for item in response.json()} == {
            "public",
            "peers",
            "private",
        }
        assert all(item["department"] for item in response.json())
