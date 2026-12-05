"""空间使用分析在解析器、洞察构建与 API 三层的测试"""

from __future__ import annotations

from datetime import date, datetime

import pytest

from app.lib_data import lib_data_path
from app.services import space_service as svc


# 空间类数据集在磁盘上的位置只从 `app.lib_data` 取
SPACE_FILES_ON_DISK = (
    "seat_reservations",
    "study_rooms",
    "gate_accesses",
    "gate_visits",
)
requires_space_files = pytest.mark.skipif(
    not all(lib_data_path(name).exists() for name in SPACE_FILES_ON_DISK),
    reason="LibData 不可用（空间类数据集未就位）",
)

# 1) 解析器


class TestDateParsing:
    """源数据混用多种日期格式，一种解析失败就会丢掉整行"""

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
        """测试parsesrealformats信息"""
        assert svc.parse_datetime(raw) == expected

    @pytest.mark.parametrize("raw", ["", None, "不是日期", "2022-13-45", "abc"])
    def test_returns_none_instead_of_raising(self, raw):
        """一个坏单元格不能中断 16.5 万行的导入"""
        assert svc.parse_datetime(raw) is None

    def test_parse_date_returns_a_date(self):
        """`parse_date` 是 `parse_datetime` 的取日期版本，两者不能各写一套格式表"""
        assert svc.parse_date("2022/3/16 9:52") == date(2022, 3, 16)
        assert svc.parse_date(None) is None

    def test_passthrough_for_datetime_objects(self):
        """`openpyxl` 会直接交回真正的 `datetime`，原样传下去，不能再解析一遍"""
        value = datetime(2018, 1, 7, 20, 0)
        assert svc.parse_datetime(value) is value
        assert svc.parse_date(date(2018, 1, 7)) == date(2018, 1, 7)


class TestMemberCount:
    """“组员”列是逗号分隔的账号串，人数要加上预约人自己"""

    def test_empty_means_just_the_booker(self):
        """测试空值meansjustbooker信息"""
        assert svc.parse_member_count("") == 1
        assert svc.parse_member_count(None) == 1
        assert svc.parse_member_count("   ") == 1

    def test_counts_members_plus_booker(self):
        """测试统计membersplusbooker信息"""
        assert svc.parse_member_count("A,B") == 3
        assert svc.parse_member_count("A,B,C,D") == 5

    def test_handles_full_width_comma_and_blanks(self):
        """测试handlesfullwidthcommablanks信息"""
        assert svc.parse_member_count("A，B") == 3
        assert svc.parse_member_count("A,,B") == 3
        assert svc.parse_member_count("A, ,B,") == 3


class TestClean:
    def test_strips_trailing_tab_from_student_ids(self):
        """座位预约.csv 的学号带尾随制表符；不 strip 会让去重失效"""
        assert svc._clean("27620205575562\t") == "27620205575562"

    def test_none_becomes_empty(self):
        """测试空becomes空值信息"""
        assert svc._clean(None) == ""


# 2) 洞察构建（纯函数）


def _hour(hour: str, count: int) -> dict:
    """hour信息"""
    return {"hour": hour, "count": count}


class TestPeakHoursRegression:
    """高峰必须相对于最忙的那个时段判定，不能用全天固定百分比"""

    # 回归绊线：最高峰 18:00 的 19,380 次只占全天 11.70%，低于当时的 12% 阈值，于是没有任何小时达标，整条高峰洞察被静默丢弃

    def test_flat_distribution_still_yields_a_peak(self):
        # 18 个小时近乎平均 —— 旧逻辑下这里会一条洞察都产不出来
        """测试flatdistributionstillyieldspeak信息"""
        hours = [_hour(f"{h:02d}", 2000) for h in range(6, 24)]
        drafts = svc.build_space_insights(
            seat_by_area=[],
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
        """测试realdistributionidentifiespeaksquiet信息"""
        hours = [
            _hour("06", 119),
            _hour("12", 15100),
            _hour("18", 19380),
            _hour("22", 1377),
            _hour("23", 32),
        ]
        drafts = svc.build_space_insights(
            seat_by_area=[],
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
        # 区间必须按小时最小/最大生成，不能按计数排序后取首尾
        assert "12:00–19:00" in peak.title
        quiet_hours = {h["hour"] for h in peak.evidence["quiet_hours"]}
        assert "23" in quiet_hours

    def test_no_data_means_no_insight(self):
        """测试数据meansinsight信息"""
        drafts = svc.build_space_insights(
            seat_by_area=[],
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
    """西区只有 56 条预约（占 0.11%）。给出“413 倍”算术正确但会误导决策"""

    def _drafts(self, by_area):
        """drafts信息"""
        return svc.build_space_insights(
            seat_by_area=by_area,
            seat_by_slot=[],
            seat_status={},
            gate_by_hour=[],
            gate_by_gate=[],
            gate_by_department=[],
            room_usage=[],
            visit_stats={},
        )

    def test_negligible_area_is_described_as_not_a_study_area(self):
        """测试negligiblearea判断describedstudyarea信息"""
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
        """测试genuineimbalance判断stillreported信息"""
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
        """测试timeoutreleaserates判断reported信息"""
        drafts = svc.build_space_insights(
            seat_by_area=[],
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
        """测试healthydiscipline判断flagged信息"""
        drafts = svc.build_space_insights(
            seat_by_area=[],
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
        """测试报告busiestunderused信息"""
        drafts = svc.build_space_insights(
            seat_by_area=[],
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


# 3) 真实文件解析（数据缺失时跳过，CI 里没有 LibData）


@requires_space_files
class TestRealFiles:
    def test_seat_csv_parses_without_empty_rows(self):
        """测试seatcsvparses空值行信息"""
        rows = list(svc.iter_seat_rows(lib_data_path("seat_reservations")))
        assert len(rows) > 40000
        assert all(r["student_id"] for r in rows), "学号为空说明制表符没被 strip"
        assert all(r["area"] in {"北", "南", "东", "西"} for r in rows)
        assert all(r["reserve_date"] is not None for r in rows)

    def test_room_xlsx_skips_the_merged_pseudo_header(self):
        """该表第 1 行是合并单元格“预约记录”，真实表头在第 2 行"""
        rows = list(svc.iter_room_rows(lib_data_path("study_rooms")))
        assert len(rows) > 15000
        assert all(r["room"].startswith("图书馆") for r in rows), "表头行被当成数据了"
        assert all(r["member_count"] >= 1 for r in rows)

    def test_gate_xlsx_parses_millisecond_timestamps(self):
        """测试gatexlsxparsesmillisecondtimestamps信息"""
        rows = list(svc.iter_gate_rows(lib_data_path("gate_accesses")))
        assert len(rows) > 150000
        assert all(r["accessed_at"] is not None for r in rows)
        assert all(r["gate"].endswith("号通道") for r in rows)

    def test_visit_counts_read_the_filled_range_only(self):
        """入馆人次只能数非空行，`max_row` 会高估到 56,818"""
        rows = list(svc.iter_visit_rows(lib_data_path("gate_visits")))
        assert len(rows) == 40000
        assert all(r["visit_count"] >= 0 for r in rows)


# 4) API


class TestSpaceApi:
    def test_guest_cannot_read(self, client):
        """测试游客cannot读取信息"""
        assert client.get("/api/v1/space/overview").status_code == 401
        assert client.get("/api/v1/space/insights").status_code == 401

    def test_overview_shape(self, client, login_headers):
        """测试overviewshape信息"""
        resp = client.get("/api/v1/space/overview", headers=login_headers(client))
        assert resp.status_code == 200
        body = resp.json()
        assert set(body) >= {"seats", "rooms", "gate", "readers", "insights"}
        assert "note" not in body

    def test_thresholds_are_exposed_for_audit(self, client, login_headers):
        """测试thresholds判断exposedaudit信息"""
        resp = client.get("/api/v1/space/thresholds", headers=login_headers(client))
        assert resp.status_code == 200
        assert resp.json()["peak_hour_ratio"] == svc.PEAK_HOUR_RATIO

    def test_seat_usage_is_aggregate_only(self, client, login_headers, space_corpus):
        """测试seatusage判断aggregate信息

        Args:
            client: 客户端参数
            login_headers: 参数值
            space_corpus: 参数值
        """
        resp = client.get("/api/v1/space/seats", headers=login_headers(client))
        assert resp.status_code == 200
        body = resp.json()
        assert set(body) >= {
            "total",
            "by_area",
            "by_floor",
            "by_slot",
            "by_status",
            "date_range",
        }
        assert body["total"] >= space_corpus["seats"]
        # 绝不返回任何个人信息
        assert "student_id" not in str(body)
        assert "reader_id" not in str(body)

    def test_gate_flow_shape(self, client, login_headers, space_corpus):
        """测试gateflowshape信息"""
        resp = client.get("/api/v1/space/gate", headers=login_headers(client))
        assert resp.status_code == 200
        body = resp.json()
        assert len(body["by_hour"]) > 0
        assert body["by_gate"]
        assert "visit_stats" in body
        assert body["total"] >= space_corpus["gate_rows"]

    def test_department_limit_is_validated(self, client, login_headers):
        """测试department上限判断validated信息"""
        headers = login_headers(client)
        assert client.get("/api/v1/space/gate?department_limit=0", headers=headers).status_code == 422
        assert client.get("/api/v1/space/gate?department_limit=999", headers=headers).status_code == 422

    def test_non_admin_cannot_refresh(self, client, login_headers):
        """测试non管理员cannot刷新信息"""
        headers = login_headers(client, "student1")
        assert client.post("/api/v1/space/refresh", headers=headers).status_code == 403

    def test_insights_default_does_not_write(self, client, login_headers, space_corpus):
        """`GET` 默认读快照，重算是写操作，不能由翻页隐式触发"""
        headers = login_headers(client)
        body = client.get("/api/v1/space/insights", headers=headers).json()
        assert body["total"] == len(body["items"])
        assert body["total"] >= 1, "快照为空说明默认路径没有读持久化洞察"
        assert "thresholds" in body


class TestSpaceTool:
    def test_tool_requires_login(self):
        """测试工具requires登录信息"""
        import asyncio

        from app.tools.space_usage import get_space_utilization
        from app.utils.context import current_user_id

        token = current_user_id.set(None)
        try:
            result = asyncio.run(get_space_utilization.ainvoke({"kind": ""}))
        finally:
            current_user_id.reset(token)
        assert "登录" in result


class TestDepartmentCoverage:
    """院系明细是 Top-N，端点必须标注截断，不能把截断的列表当成完整数据"""

    # 回归绊线：AI 解读算出院系之和与门禁总量相差 13.7%，据此判定院系缺失，而差额只是被 `limit` 截掉的院系

    async def test_breakdown_reconciles_with_the_total(self, space_corpus):
        """测试breakdownreconcilestotal信息"""
        from app.database.session import async_session
        from app.services import space_service as svc

        async with async_session() as session:
            dept = await svc._gate_by_department(session, limit=10)
        assert dept["listed_records"] + dept["other_departments_records"] == dept["total_records"]
        assert dept["listed_departments"] <= dept["distinct_departments"]
        assert dept["total_records"] >= space_corpus["gate_rows"]

    async def test_truncation_is_flagged(self, space_corpus):
        """测试truncation判断flagged信息"""
        from app.database.session import async_session
        from app.services import space_service as svc

        async with async_session() as session:
            small = await svc._gate_by_department(session, limit=3)
            huge = await svc._gate_by_department(session, limit=1000)
        assert small["distinct_departments"] > 3, "语料的院系数不足以触发截断，这条检查会永远通过"
        assert small["truncated"] is True
        assert huge["truncated"] is False
        assert huge["other_departments_records"] == 0, "取全量时不应有未列出的院系"

    async def test_no_department_is_actually_missing(self, space_corpus):
        """数据本身完整，院系缺失是 Top-N 截断造成的误判"""
        from sqlalchemy import func, select

        from app.database.models import GateAccess
        from app.database.session import async_session
        from app.services import space_service as svc

        async with async_session() as session:
            total = (await session.execute(select(func.count(GateAccess.id)))).scalar() or 0
            blank = (
                await session.execute(
                    select(func.count(GateAccess.id)).where(
                        (GateAccess.department.is_(None)) | (GateAccess.department == "")
                    )
                )
            ).scalar() or 0
            coverage = await svc._gate_by_department(session, limit=3)
        assert blank == 0, f"{blank:,} 条门禁记录院系为空 —— 与「数据完整」的结论不符"
        assert total >= space_corpus["gate_rows"]
        # 差额必须恰好是“未列出的院系”，而不是缺失的记录
        assert coverage["other_departments_records"] == total - coverage["listed_records"]

    def test_api_exposes_coverage(self, client, login_headers, space_corpus):
        """测试API暴露coverage信息"""
        resp = client.get("/api/v1/space/gate", headers=login_headers(client))
        assert resp.status_code == 200
        coverage = resp.json().get("department_coverage")
        assert coverage is not None, "缺少覆盖率，使用者会把差额误判为数据缺失"
        listed = sum(item["count"] for item in resp.json()["by_department"])
        assert listed + coverage["other_departments_records"] == coverage["total_records"]
        assert coverage["distinct_departments"] >= space_corpus["departments"]
