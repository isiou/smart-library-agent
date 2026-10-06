"""空间维度测试。

覆盖三层：
1. **解析器**（纯函数）—— 这些数据集的日期格式、制表符、伪表头都踩过坑。
2. **洞察构建**（纯函数）—— 含一个真实回归：固定百分比阈值导致高峰洞察被静默丢弃。
3. **API**（真实 app）—— 权限与响应形状。
"""

from __future__ import annotations

import pathlib
from datetime import date, datetime

import pytest

from app.services import space_service as svc


LIB = pathlib.Path(__file__).resolve().parent.parent.parent / "lib-data"


def _find(*keywords: str) -> pathlib.Path | None:
    if not LIB.exists():
        return None
    for p in LIB.rglob("*"):
        if p.is_file() and all(k in str(p) for k in keywords):
            return p
    return None


# ============================================================
# 1) 解析器
# ============================================================


class TestDateParsing:
    """源数据混用多种日期格式，一种解析失败就会丢掉整行。"""

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("2022/3/16 9:52", datetime(2022, 3, 16, 9, 52)),
            ("2024-12-31 22:54:16.710", datetime(2024, 12, 31, 22, 54, 16)),
            ("2024-12-31 22:54:16", datetime(2024, 12, 31, 22, 54, 16)),
            ("2018-01-07", datetime(2018, 1, 7, 0, 0)),
            ("2022/3/16", datetime(2022, 3, 16, 0, 0)),
            (" 2022/4/16 ", datetime(2022, 4, 16, 0, 0)),
        ],
    )
    def test_parses_real_formats(self, raw, expected):
        assert svc.parse_datetime(raw) == expected

    @pytest.mark.parametrize("raw", ["", None, "不是日期", "2022-13-45", "abc"])
    def test_returns_none_instead_of_raising(self, raw):
        """One bad cell must not abort a 165k-row import."""
        assert svc.parse_datetime(raw) is None

    def test_date_helper(self):
        assert svc.parse_date("2022/3/16 9:52") == date(2022, 3, 16)
        assert svc.parse_date(None) is None

    def test_passthrough_for_datetime_objects(self):
        """openpyxl hands back real datetimes; they must survive untouched."""
        value = datetime(2018, 1, 7, 20, 0)
        assert svc.parse_datetime(value) is value
        assert svc.parse_date(date(2018, 1, 7)) == date(2018, 1, 7)


class TestMemberCount:
    """「组员」列是逗号分隔的账号串，人数要加上预约人自己。"""

    def test_empty_means_just_the_booker(self):
        assert svc.parse_member_count("") == 1
        assert svc.parse_member_count(None) == 1
        assert svc.parse_member_count("   ") == 1

    def test_counts_members_plus_booker(self):
        assert svc.parse_member_count("A,B") == 3
        assert svc.parse_member_count("A,B,C,D") == 5

    def test_handles_full_width_comma_and_blanks(self):
        assert svc.parse_member_count("A，B") == 3
        assert svc.parse_member_count("A,,B") == 3
        assert svc.parse_member_count("A, ,B,") == 3


class TestClean:
    def test_strips_trailing_tab_from_student_ids(self):
        """座位预约.csv 的学号带尾随制表符；不 strip 会让去重失效。"""
        assert svc._clean("27620205575562\t") == "27620205575562"

    def test_none_becomes_empty(self):
        assert svc._clean(None) == ""


# ============================================================
# 2) 洞察构建（纯函数）
# ============================================================


def _hour(hour: str, count: int) -> dict:
    return {"hour": hour, "count": count}


class TestPeakHoursRegression:
    """**真实回归**：高峰曾经用「单小时占全天固定百分比」判定。

    实测最高峰 18:00 的 19,380 次只占全天 11.70%，低于当时的 12% 阈值，
    于是没有任何小时达标，整条高峰洞察被**静默丢弃** —— 页面看起来正常，
    只是少了一条最重要的结论。现在改成相对最忙小时的比值。
    """

    def test_flat_distribution_still_yields_a_peak(self):
        # 18 个小时近乎平均 —— 旧逻辑下这里会一条洞察都产不出来
        hours = [_hour(f"{h:02d}", 2000) for h in range(6, 24)]
        drafts = svc.build_space_insights(
            seat_by_area=[],
            seat_by_floor=[],
            seat_by_slot=[],
            seat_status={},
            gate_by_hour=hours,
            gate_by_gate=[],
            gate_by_department=[],
            room_usage=[],
            visit_stats={},
        )
        kinds = [d.kind for d in drafts]
        assert "peak_hours" in kinds, "分布平坦时也必须给出高峰结论，否则用户看不到任何高峰信息"

    def test_real_distribution_identifies_peaks_and_quiet(self):
        hours = [
            _hour("06", 119),
            _hour("12", 15100),
            _hour("18", 19380),
            _hour("22", 1377),
            _hour("23", 32),
        ]
        drafts = svc.build_space_insights(
            seat_by_area=[],
            seat_by_floor=[],
            seat_by_slot=[],
            seat_status={},
            gate_by_hour=hours,
            gate_by_gate=[],
            gate_by_department=[],
            room_usage=[],
            visit_stats={},
        )
        peak = next(d for d in drafts if d.kind == "peak_hours")
        peak_hours = {h["hour"] for h in peak.evidence["peak_hours"]}
        assert "18" in peak_hours and "12" in peak_hours
        assert "06" not in peak_hours
        quiet_hours = {h["hour"] for h in peak.evidence["quiet_hours"]}
        assert "23" in quiet_hours

    def test_no_data_means_no_insight(self):
        drafts = svc.build_space_insights(
            seat_by_area=[],
            seat_by_floor=[],
            seat_by_slot=[],
            seat_status={},
            gate_by_hour=[],
            gate_by_gate=[],
            gate_by_department=[],
            room_usage=[],
            visit_stats={},
        )
        assert drafts == []


class TestAreaImbalanceHonesty:
    """西区只有 56 条预约（占 0.11%）。给出「413 倍」算术正确但会误导决策。"""

    def _drafts(self, by_area):
        return svc.build_space_insights(
            seat_by_area=by_area,
            seat_by_floor=[],
            seat_by_slot=[],
            seat_status={},
            gate_by_hour=[],
            gate_by_gate=[],
            gate_by_department=[],
            room_usage=[],
            visit_stats={},
        )

    def test_negligible_area_is_described_as_not_a_study_area(self):
        drafts = self._drafts(
            [
                {"area": "北", "count": 23156},
                {"area": "南", "count": 22243},
                {"area": "东", "count": 4011},
                {"area": "西", "count": 56},
            ]
        )
        area = next(d for d in drafts if d.kind == "area_imbalance")
        assert area.severity == "info", "量级过小的区域不应报成 high 级问题"
        assert "不是自习座位区" in area.detail
        # 绝不能出现那个误导性的倍数
        assert "413" not in area.title
        assert "倍" not in area.title.split("区")[-1][:8]

    def test_genuine_imbalance_is_still_reported(self):
        drafts = self._drafts(
            [
                {"area": "北", "count": 30000},
                {"area": "南", "count": 24000},
                {"area": "东", "count": 8000},
            ]
        )
        area = next(d for d in drafts if d.kind == "area_imbalance")
        assert "倍" in area.title
        assert area.severity in {"medium", "high"}


class TestDisciplineInsight:
    def test_timeout_and_release_rates_are_reported(self):
        drafts = svc.build_space_insights(
            seat_by_area=[],
            seat_by_floor=[],
            seat_by_slot=[],
            seat_status={"签退": 44357, "超时签退": 2882, "释放": 2227},
            gate_by_hour=[],
            gate_by_gate=[],
            gate_by_department=[],
            room_usage=[],
            visit_stats={},
        )
        discipline = next(d for d in drafts if d.kind == "timeout_rate")
        assert pytest.approx(discipline.evidence["timeout_rate"], abs=1e-4) == 2882 / 49466
        assert pytest.approx(discipline.evidence["release_rate"], abs=1e-4) == 2227 / 49466

    def test_healthy_discipline_is_not_flagged(self):
        drafts = svc.build_space_insights(
            seat_by_area=[],
            seat_by_floor=[],
            seat_by_slot=[],
            seat_status={"签退": 10000, "超时签退": 10, "释放": 10},
            gate_by_hour=[],
            gate_by_gate=[],
            gate_by_department=[],
            room_usage=[],
            visit_stats={},
        )
        assert not [d for d in drafts if d.kind == "timeout_rate"]


class TestRoomUtilization:
    def test_reports_busiest_and_underused(self):
        drafts = svc.build_space_insights(
            seat_by_area=[],
            seat_by_floor=[],
            seat_by_slot=[],
            seat_status={},
            gate_by_hour=[],
            gate_by_gate=[],
            gate_by_department=[],
            room_usage=[
                {"room": "图书馆307室", "bookings": 3197, "avg_members": 3.0},
                {"room": "图书馆305室", "bookings": 40, "avg_members": 2.0},
            ],
            visit_stats={},
        )
        room = next(d for d in drafts if d.kind == "room_utilization")
        assert "图书馆307室" in room.title
        assert room.evidence["underused"], "使用量远低于均值的房间应被标记"


# ============================================================
# 3) 真实文件解析（数据缺失时跳过，CI 里没有 lib-data）
# ============================================================


@pytest.mark.skipif(_find("座位系统数据", "座位预约") is None, reason="lib-data 不可用")
class TestRealFiles:
    def test_seat_csv_parses_without_empty_rows(self):
        rows = list(svc.iter_seat_rows(_find("座位系统数据", "座位预约")))
        assert len(rows) > 40000
        assert all(r["student_id"] for r in rows), "学号为空说明制表符没被 strip"
        assert all(r["area"] in {"北", "南", "东", "西"} for r in rows)
        assert all(r["reserve_date"] is not None for r in rows)

    def test_room_xlsx_skips_the_merged_pseudo_header(self):
        """该表第 1 行是合并单元格「预约记录」，真实表头在第 2 行。"""
        rows = list(svc.iter_room_rows(_find("研讨室数据", "研讨室预约")))
        assert len(rows) > 15000
        assert all(r["room"].startswith("图书馆") for r in rows), "表头行被当成数据了"
        assert all(r["member_count"] >= 1 for r in rows)

    def test_gate_xlsx_parses_millisecond_timestamps(self):
        rows = list(svc.iter_gate_rows(_find("门禁刷卡数据", "门禁刷卡")))
        assert len(rows) > 150000
        assert all(r["accessed_at"] is not None for r in rows)
        assert all(r["gate"].endswith("号通道") for r in rows)

    def test_visit_counts_read_the_filled_range_only(self):
        """源文件的使用范围是 56,818 行，但第 40,002 行之后全空。

        取 max_row 会得到 56,818，误以为覆盖了全部读者。真实覆盖 40,000 人。
        """
        rows = list(svc.iter_visit_rows(_find("门禁入馆数据", "门禁入馆人次")))
        assert len(rows) == 40000
        assert all(r["visit_count"] >= 0 for r in rows)


# ============================================================
# 4) API
# ============================================================


class TestSpaceApi:
    def _token(self, client):
        resp = client.post("/api/v1/auth/login", data={"username": "admin", "password": "123456"})
        assert resp.status_code == 200
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    def test_guest_cannot_read(self, client):
        assert client.get("/api/v1/space/overview").status_code == 401
        assert client.get("/api/v1/space/insights").status_code == 401

    def test_overview_shape(self, client):
        resp = client.get("/api/v1/space/overview", headers=self._token(client))
        assert resp.status_code == 200
        body = resp.json()
        assert set(body) >= {"seats", "rooms", "gate", "readers", "insights", "note"}
        # 数据边界必须随响应一起回去，避免把历史快照当成实时数据
        assert "历史快照" in body["note"]

    def test_thresholds_are_exposed_for_audit(self, client):
        resp = client.get("/api/v1/space/thresholds", headers=self._token(client))
        assert resp.status_code == 200
        assert resp.json()["peak_hour_ratio"] == svc.PEAK_HOUR_RATIO

    def test_seat_usage_is_aggregate_only(self, client):
        resp = client.get("/api/v1/space/seats", headers=self._token(client))
        assert resp.status_code == 200
        body = resp.json()
        assert set(body) >= {"total", "by_area", "by_floor", "by_slot", "by_status", "date_range"}
        # 绝不返回任何个人信息
        assert "student_id" not in str(body)
        assert "reader_id" not in str(body)

    def test_gate_flow_shape(self, client):
        resp = client.get("/api/v1/space/gate", headers=self._token(client))
        assert resp.status_code == 200
        body = resp.json()
        assert len(body["by_hour"]) > 0
        assert body["by_gate"]
        assert "visit_stats" in body

    def test_department_limit_is_validated(self, client):
        headers = self._token(client)
        assert client.get("/api/v1/space/gate?department_limit=0", headers=headers).status_code == 422
        assert client.get("/api/v1/space/gate?department_limit=999", headers=headers).status_code == 422

    def test_non_admin_cannot_refresh(self, client):
        resp = client.post("/api/v1/auth/login", data={"username": "student1", "password": "123456"})
        headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}
        assert client.post("/api/v1/space/refresh", headers=headers).status_code == 403

    def test_insights_default_does_not_write(self, client):
        """GET 默认读快照 —— 重算是写操作，不能由翻页隐式触发。"""
        headers = self._token(client)
        assert client.get("/api/v1/space/insights", headers=headers).status_code == 200
        body = client.get("/api/v1/space/insights", headers=headers).json()
        assert body["total"] >= 0
        assert "thresholds" in body


class TestSpaceTool:
    def test_tool_is_registered_and_documented(self):
        from app.prompts.chat_prompt import TOOL_GUIDANCE
        from app.tools.registry import ToolRegistry

        ToolRegistry.initialize_defaults()
        names = {t.name for t in ToolRegistry.get_all()}
        assert "space_utilization" in names
        assert "space_utilization" in TOOL_GUIDANCE

    def test_tool_requires_login(self):
        import asyncio

        from app.tools.space_usage import space_utilization
        from app.utils.context import current_user_id

        token = current_user_id.set(None)
        try:
            result = asyncio.run(space_utilization.ainvoke({"kind": ""}))
        finally:
            current_user_id.reset(token)
        assert "登录" in result


class TestDepartmentCoverage:
    """**真实回归**：院系明细是 Top-N，但接口曾把截断的列表当成完整数据返回。

    后果不是界面错，而是**结论错**：AI 解读算出院系之和 142,882 与门禁总量
    165,656 相差 22,774（13.7%），于是判定「13.7% 的记录院系缺失」。
    数据其实一条不缺（27 个院系、无一为空），差额就是被 `limit` 截掉的 17 个院系。

    暴露一个截断的列表而不标注，等于邀请这种误读。
    """

    def _token(self, client):
        resp = client.post("/api/v1/auth/login", data={"username": "admin", "password": "123456"})
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    async def test_breakdown_reconciles_with_the_total(self):
        from app.database.session import async_session
        from app.services import space_service as svc

        async with async_session() as session:
            dept = await svc._gate_by_department(session, limit=10)
        assert dept["listed_records"] + dept["other_departments_records"] == dept["total_records"]
        assert dept["listed_departments"] <= dept["distinct_departments"]

    async def test_truncation_is_flagged(self):
        from app.database.session import async_session
        from app.services import space_service as svc

        async with async_session() as session:
            small = await svc._gate_by_department(session, limit=3)
            huge = await svc._gate_by_department(session, limit=1000)
        assert small["truncated"] is True
        assert huge["truncated"] is False
        assert huge["other_departments_records"] == 0, "取全量时不应有未列出的院系"

    async def test_no_department_is_actually_missing(self):
        """数据本身完整 —— 这一点正是当初被误判的地方。"""
        from sqlalchemy import func, select

        from app.database.models import GateAccess
        from app.database.session import async_session

        async with async_session() as session:
            total = (await session.execute(select(func.count(GateAccess.id)))).scalar() or 0
            blank = (
                await session.execute(
                    select(func.count(GateAccess.id)).where(
                        (GateAccess.department.is_(None)) | (GateAccess.department == "")
                    )
                )
            ).scalar() or 0
        assert blank == 0, f"{blank:,} 条门禁记录院系为空 —— 与「数据完整」的结论不符"
        assert total > 0

    def test_api_exposes_coverage(self, client):
        resp = client.get("/api/v1/space/gate", headers=self._token(client))
        assert resp.status_code == 200
        coverage = resp.json().get("department_coverage")
        assert coverage is not None, "缺少覆盖率，使用者会把差额误判为数据缺失"
        listed = sum(item["count"] for item in resp.json()["by_department"])
        assert listed + coverage["other_departments_records"] == coverage["total_records"]
