"""馆藏布局 v5.1：直角化手动描点、目录优先定位与数据完整性"""

from __future__ import annotations

import pytest

from app.services import layout_service as svc


def _ring_is_orthogonal(ring: list[list[float]]) -> bool:
    """ring判断orthogonal信息"""
    for index, point in enumerate(ring):
        other = ring[(index + 1) % len(ring)]
        if point[0] != other[0] and point[1] != other[1]:
            return False
    return True


# 分类号


@pytest.mark.parametrize(
    ("call_no", "code", "prefix"),
    [
        ("TM1/16", "TM", "T"),
        ("TP311.5/123", "TP", "TP"),
        ("TU-0/1", "TU", "TU"),
        ("TN4/1", "TN", "TN"),
        ("I247.55/1", "I", "I"),
        ("O13/6", "O", "O"),
        ("D693.0/S957C", "D", "D"),
        ("  z12/3  ", "Z", "Z"),
    ],
)
def test_parse_call_number_prefers_two_letter_prefixes(call_no: str, code: str, prefix: str) -> None:
    """测试解析callnumberpreferstwoletterprefixes信息"""
    parsed = svc.parse_call_number(call_no)
    assert parsed["classCode"] == code
    assert parsed["classPrefix"] == prefix


def test_parse_call_number_handles_empty() -> None:
    """测试解析callnumberhandles空值信息"""
    assert svc.parse_class(None) is None
    assert svc.parse_class("") is None
    assert svc.parse_class("123/456") is None


# 馆藏地


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("三楼嘉庚新书022架", 3),
        ("3层", 3),
        ("F4", 4),
        ("5F", 5),
        ("四楼", 4),
    ],
)
def test_parse_floor_from_text(text: str, expected: int) -> None:
    """测试解析楼层文本信息"""
    assert svc.parse_floor_from_text(text) == expected


def test_parse_floor_returns_none_without_floor_token() -> None:
    """测试解析楼层返回空楼层令牌信息"""
    assert svc.parse_floor_from_text("嘉庚中文书库") is None
    assert svc.parse_floor_from_text(None) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("022", 22),
        ("三楼嘉庚新书022架", 22),
        ("架位：45", 45),
        ("四楼", None),
        (None, None),
    ],
)
def test_parse_rack_number(text: str | None, expected: int | None) -> None:
    """测试解析racknumber信息"""
    assert svc.parse_rack_number(text) == expected


# 定位链路


def test_exact_catalogue_location_wins_over_class_fallback() -> None:
    """测试exactcatalogue架位winsoverclass兜底信息"""
    result = svc.locate("TP274/340=3", "三楼嘉庚新书022架")
    assert result["matched"] is True
    assert result["floor"] == 3
    assert result["shelf"] == 22
    assert result["status"] == "catalogue_exact_floor_and_rack"
    assert result["source"] == "catalogue-location"
    # 目录说三楼时不能把四楼 TP 分区硬套上去
    assert result["zone_id"] is None
    assert result["anchors"] == []
    assert result["anchor_uv"] is None
    assert "022" in result["instruction"]


def test_floor_only_catalogue_location_is_not_upgraded_to_a_rack() -> None:
    """测试楼层catalogue架位判断upgradedrack信息"""
    result = svc.locate("TP274/340=3", "三楼")
    assert result["floor"] == 3
    assert result["shelf"] is None
    assert result["zone_id"] is None
    assert result["status"] == "catalogue_floor_only"
    assert result["spatial_precision"] == "floor_only_no_xy"


def test_class_fallback_has_all_feature_anchors_without_fake_centroid() -> None:
    """测试class兜底判断allfeatureanchorsfakecentroid信息"""
    result = svc.locate("F275/208.2")
    assert result["floor"] == 2
    assert result["zone_id"] == "F2-F"
    assert result["status"] == "legacy_class_fallback"
    assert result["confidence"] == "low_legacy_fallback"
    assert result["feature_ids"] == ["F2-F-01", "F2-F-02", "F2-CUSTOM-01"]
    assert len(result["anchors"]) == 3
    assert result["anchor_uv"] is None


def test_k_class_is_modelled_in_v51() -> None:
    """测试kclass判断modelledv51信息"""
    result = svc.locate("K825/1")
    assert result["floor"] == 4
    assert result["zone_id"] == "F4-K"
    assert result["feature_ids"] == ["F4-K-01"]


def test_untraced_tn_zone_returns_floor_only_without_fake_geometry() -> None:
    """测试untracedtn分区返回楼层fakegeometry信息"""
    result = svc.locate("TN4/1")
    assert result["floor"] == 4
    assert result["zone_id"] == "F4-TN"
    assert result["feature_ids"] == []
    assert result["anchors"] == []
    assert result["status"] == "legacy_class_fallback"
    assert "尚未描绘" in result["instruction"]


def test_unknown_class_stays_unresolved() -> None:
    """测试未知classstaysunresolved信息"""
    result = svc.locate("L123/1")
    assert result["matched"] is False
    assert result["floor"] is None
    assert result["status"] == "unresolved"


def test_dense_stacks_are_staff_assisted_not_navigated_into() -> None:
    """测试densestacks判断staffassistednavigated信息"""
    result = svc.locate("A123/9", "嘉庚密集书库")
    assert result["status"] == "staff_assisted"
    assert result["floor"] == 1
    assert result["anchors"] == []
    assert result["anchor_uv"] is None
    assert result["requires_onsite_verification"] is True
    assert "服务台" in result["instruction"] + result["message"]


@pytest.mark.parametrize(
    ("holding", "zone_id", "floor"),
    [
        ("五楼2019-2024过刊合订本", "F5-BACK-2019-2024", 5),
        ("五楼2013-2018过刊合订本", "F5-BACK-2013-2018", 5),
        ("五楼外文期刊", "F5-FOREIGN", 5),
        ("五楼2015学会合订本", "F5-SOCIETY-2015", 5),
        ("五楼过报合订本", "F5-SOCIETY-2015", 5),
        ("五楼现刊", "F5-CURRENT", 5),
        ("五楼报纸", "F5-报纸", 5),
    ],
)
def test_bound_periodicals_resolve_to_v51_f5_zone(holding: str, zone_id: str, floor: int) -> None:
    """测试boundperiodicals解析v51f5分区信息"""
    result = svc.locate("A123/9", holding)
    assert result["floor"] == floor
    assert result["zone_id"] == zone_id
    assert result["status"] == "catalogue_floor_only"
    assert len(result["anchors"]) == 1


def test_generic_periodical_label_does_not_guess_a_zone() -> None:
    """测试genericperiodical标签doesguess分区信息"""
    result = svc.locate("A123/9", "五楼过刊合订本")
    assert result["floor"] == 5
    assert result["zone_id"] is None
    assert result["status"] == "catalogue_floor_only"
    assert result["anchors"] == []


def test_catalogue_floor_only_with_class_still_resolves_zone_anchors() -> None:
    """测试catalogue楼层classstillresolves分区anchors信息"""
    result = svc.locate("I247.55/1", "三楼")
    assert result["floor"] == 3
    assert result["zone_id"] == "F3-I"
    assert result["status"] == "catalogue_floor_only"
    assert len(result["anchors"]) == 4
    assert result["anchor_uv"] is None


def test_without_any_location_information() -> None:
    """测试any架位information信息"""
    result = svc.locate(None)
    assert result["matched"] is False
    assert result["source"] == "none"
    assert result["status"] == "unresolved"


# 数据完整性


def test_floors_payload_shape() -> None:
    """测试floors载荷shape信息"""
    payload = svc.floors_payload()
    assert payload["version"] == 5
    assert [floor["level"] for floor in payload["floors"]] == [2, 3, 4, 5]
    assert payload["map_reference_date"] == "2025-09-01"
    assert payload["source"].startswith("https://")
    assert payload["legend"]
    assert sum(len(floor["features"]) for floor in payload["floors"]) == 36
    assert sum(1 for floor in payload["floors"] for zone in floor["zones"] if zone["feature_ids"]) == 27
    for floor in payload["floors"]:
        assert floor["aspect"]["east_west"] > 0
        assert floor["footprint_uv"]
        assert floor["open_areas"]
        assert floor["zones"]
        assert floor["features"]


def test_uv_geometry_stays_in_normalized_range() -> None:
    """测试uvgeometrystaysnormalizedrange信息"""
    for floor in svc.load_layout()["floors"]:
        for point in floor["footprintUV"]:
            assert all(0 <= value <= 1 for value in point), f"{floor['id']} 轮廓越界"
        for area in floor.get("openAreas") or []:
            for point in area.get("polygonUV") or []:
                assert all(0 <= value <= 1 for value in point), f"{area['id']} 开敞区越界"
        for feature in floor.get("features") or []:
            if feature.get("anchorUV"):
                assert all(0 <= value <= 1 for value in feature["anchorUV"])
            for point in feature.get("polygonUV") or []:
                assert all(0 <= value <= 1 for value in point), f"{feature['id']} 图元越界"
            if feature.get("bboxUV"):
                u0, v0, u1, v1 = feature["bboxUV"]
                assert u1 > u0 and v1 > v0


def test_floor_footprints_and_features_are_orthogonal() -> None:
    """测试楼层footprintsfeatures判断orthogonal信息"""
    for floor in svc.load_layout()["floors"]:
        assert _ring_is_orthogonal(floor["footprintPx"]), f"{floor['id']} 轮廓不是直角边"
        for feature in floor.get("features") or []:
            assert _ring_is_orthogonal(feature["sourcePolygonPx"]), f"{feature['id']} 不是直角边"
        for area in floor.get("openAreas") or []:
            assert _ring_is_orthogonal(area["sourcePolygonPx"]), f"{area['id']} 不是直角矩形"


def test_open_area_is_common_centered_rectangle() -> None:
    """测试openarea判断commoncenteredrectangle信息"""
    rectangles = []
    for floor in svc.load_layout()["floors"]:
        area = floor["openAreas"][0]
        x0, y0, x1, y1 = (
            area["sourcePolygonPx"][0][0],
            area["sourcePolygonPx"][0][1],
            area["sourcePolygonPx"][2][0],
            area["sourcePolygonPx"][2][1],
        )
        assert x1 - x0 == 72, f"{floor['id']} 中庭宽度不是 72px"
        assert y1 - y0 == 106, f"{floor['id']} 中庭高度不是 106px"
        rectangles.append((x0, y0, x1, y1))
    assert len(rectangles) == 4


def test_empty_zones_are_preserved_but_not_rendered() -> None:
    """测试空值zones判断preservedbutrendered信息"""
    raw = svc.load_layout()
    empty = {
        zone["id"]
        for floor in raw["floors"]
        for zone in floor.get("zones") or []
        if not zone.get("featureIds")
    }
    assert {
        "F2-报纸",
        "F4-PQRS",
        "F4-TTM",
        "F4-TN",
        "F4-TU",
        "F4-UVXZ",
        "F4-NEW",
    } <= empty
    legend_keys = {item["key"] for item in svc.floors_payload()["legend"]}
    assert not (empty & legend_keys)


def test_zones_and_features_reference_each_other() -> None:
    """测试zonesfeaturesreferenceeachother信息"""
    for floor in svc.load_layout()["floors"]:
        features = {feature["id"]: feature for feature in floor.get("features") or []}
        for zone in floor.get("zones") or []:
            for feature_id in zone.get("featureIds") or []:
                feature = features.get(feature_id)
                assert feature, f"{zone['id']} 指向不存在的 {feature_id}"
                assert feature.get("semanticZoneId") == zone["id"]
        for feature in features.values():
            assert feature["semanticZoneId"] in {zone["id"] for zone in floor["zones"]}


def test_f3_labels_and_feature_zones_are_corrected() -> None:
    """测试f3labelsfeaturezones判断corrected信息"""
    layout = svc.load_layout()
    f3 = next(floor for floor in layout["floors"] if floor["id"] == "F3")
    zones = {zone["id"]: zone for zone in f3["zones"]}
    assert zones["F3-G"]["label"] == "G类"
    assert zones["F3-H"]["label"] == "H类"
    assert zones["F3-I"]["label"] == "I类"
    features = {feature["id"]: feature for feature in f3["features"]}
    assert features["F3-G-03"]["semanticZoneId"] == "F3-H"
    assert features["F3-H-01"]["semanticZoneId"] == "F3-I"
    assert features["F3-G-04"]["semanticZoneId"] == "F3-I"
    assert features["F3-CUSTOM-01"]["semanticZoneId"] == "F3-I"
    assert "F3-儿少-教材-工具书" in zones


def test_class_zone_map_covers_core_codes_without_duplicates() -> None:
    """测试class分区映射覆盖corecodesduplicates信息"""
    mapping = svc.class_zone_map()
    assert mapping["K"][0] == 4 and mapping["K"][1] == "F4-K"
    assert mapping["TP"][0] == 4 and mapping["TP"][1] == "F4-TP"
    assert mapping["TN"][0] == 4 and mapping["TN"][1] == "F4-TN"
    assert mapping["G"][0] == 3 and mapping["G"][1] == "F3-G"
    seen: dict[str, str] = {}
    for floor in svc.load_layout()["floors"]:
        for zone in floor.get("zones") or []:
            for code in zone.get("classificationCodes") or []:
                assert code not in seen, f"分类号 {code} 同时属于 {seen[code]} 与 {zone['id']}"
                seen[code] = zone["id"]


def test_geometry_audit_passed() -> None:
    """测试geometryauditpassed信息"""
    audit = svc.load_layout()["geometryAudit"]
    assert audit["status"] == "passed"
    assert audit["issues"] == []
    assert len(audit["floorSummary"]) == 4
    assert all(item["issues"] == 0 for item in audit["floorSummary"])
    assert audit["corrections"]
    assert any("TP-TV" in item or "TP-TU" in item for item in audit.get("warnings", []))
    assert any(
        feature["footprintContainmentRatio"] >= 0.999
        for floor in svc.load_layout()["floors"]
        for feature in floor["features"]
    )


# API


def test_layout_floors_endpoint(client) -> None:
    """测试layoutfloors端点信息"""
    response = client.get("/api/v1/layout/floors")
    assert response.status_code == 200
    body = response.json()
    assert body["version"] == 5
    assert [floor["level"] for floor in body["floors"]] == [2, 3, 4, 5]
    assert body["legend"]
    assert body["source_title"].startswith("馆藏布局")
    assert body["floors"][0]["features"]
    assert body["floors"][0]["open_areas"]
    assert not any(item["key"] == "F4-TN" for item in body["legend"])


def test_layout_locate_endpoint(client) -> None:
    """测试layoutlocate端点信息"""
    response = client.get("/api/v1/layout/locate", params={"call_no": "TM1/16"})
    assert response.status_code == 200
    body = response.json()
    assert body["matched"] is True
    assert body["floor"] == 4
    assert body["zone_id"] == "F4-TTM"
    assert body["anchors"] == []
    assert body["status"] == "legacy_class_fallback"


def test_layout_locate_endpoint_with_shelf_text(client) -> None:
    """测试layoutlocate端点书架文本信息"""
    response = client.get(
        "/api/v1/layout/locate",
        params={"call_no": "TM1/16", "shelf_text": "三楼嘉庚新书45架"},
    )
    body = response.json()
    assert body["shelf"] == 45
    assert body["floor"] == 3
    assert body["zone_id"] is None
    assert body["status"] == "catalogue_exact_floor_and_rack"


def test_layout_locate_endpoint_with_shelf_number(client) -> None:
    """测试layoutlocate端点书架number信息

    Args:
        client: 客户端参数
    """
    response = client.get(
        "/api/v1/layout/locate",
        params={"call_no": "TP274/340=3", "shelf_number": "022"},
    )
    body = response.json()
    assert body["shelf"] == 22
    # 只有独立架号、没有楼层时，楼层仍来自分类号兜底；不能升级为目录精确楼层
    assert body["floor"] == 4
    assert body["zone_id"] == "F4-TP"
    assert len(body["anchors"]) == 2
    assert body["status"] == "legacy_class_fallback"


class TestLayoutStatsCache:
    """分类册数缓存 60 秒；陈旧一分钟可接受，避免每次进页面全表扫描"""

    async def test_fresh_cache_is_served_without_recomputing(self, client, monkeypatch):
        """测试fresh缓存判断servedrecomputing信息"""
        import time

        from app.routers import layout
        from app.schemas.layout import LayoutStatsOut

        sentinel = LayoutStatsOut(total=12345, zones=[], note="sentinel")
        monkeypatch.setattr(layout, "_stats_cache", (time.monotonic(), sentinel))
        resp = client.get("/api/v1/layout/stats")
        assert resp.status_code == 200, resp.text
        assert resp.json()["total"] == 12345

    async def test_expired_cache_is_recomputed(self, client, monkeypatch):
        """测试expired缓存判断recomputed信息"""
        import time

        from app.routers import layout
        from app.schemas.layout import LayoutStatsOut

        stale = LayoutStatsOut(total=12345, zones=[], note="stale")
        monkeypatch.setattr(layout, "_stats_cache", (time.monotonic() - 61, stale))
        resp = client.get("/api/v1/layout/stats")
        assert resp.status_code == 200, resp.text
        assert resp.json()["total"] != 12345


@pytest.mark.parametrize(
    ("shelf", "feature_id", "range_text"),
    [
        ("43", "F2-CUSTOM-01", "43-45"),
        ("46", "F2-F-02", "46-60"),
        ("48", "F2-F-02", "46-60"),
        ("61", "F2-F-01", "61-70"),
        ("70", "F2-F-01", "61-70"),
    ],
)
def test_shelf_number_selects_one_feature_in_multi_segment_zone(
    shelf: str, feature_id: str, range_text: str
) -> None:
    """测试书架numberselectsonefeaturemultisegment分区信息"""
    result = svc.locate("F275/208.2", shelf_number=shelf)
    assert result["floor"] == 2
    assert result["zone_id"] == "F2-F"
    assert result["status"] == "legacy_class_fallback"
    assert result["feature_ids"] == [feature_id]
    assert len(result["anchors"]) == 1
    assert range_text in result["anchors"][0]["label"]
    assert result["shelf"] == int(shelf)


def test_catalogue_holding_shelf_selects_segment() -> None:
    """测试catalogueholding书架selectssegment信息"""
    result = svc.locate("F275/208.2", "二楼F区 48架")
    assert result["floor"] == 2
    assert result["zone_id"] == "F2-F"
    assert result["status"] == "catalogue_exact_floor_and_rack"
    assert result["feature_ids"] == ["F2-F-02"]
    assert result["rack_label"] == "048 架"


def test_shelf_range_request_matches_the_containing_feature() -> None:
    """测试书架range请求匹配containingfeature信息"""
    result = svc.locate("F275/208.2", shelf_number="46-60")
    assert result["feature_ids"] == ["F2-F-02"]
    assert result["shelf"] == 46
    assert result["rack_label"] == "046–060 架"


def test_unzoned_shelf_search_can_resolve_a_feature() -> None:
    """测试unzoned书架检索判断解析feature信息"""
    result = svc.locate(None, "二楼F区 48架")
    assert result["floor"] == 2
    assert result["zone_id"] == "F2-F"
    assert result["feature_ids"] == ["F2-F-02"]
    assert result["status"] == "catalogue_exact_floor_and_rack"


def test_empty_standard_zone_can_resolve_by_floor_shelf() -> None:
    """测试空值standard分区判断解析楼层书架信息"""
    result = svc.locate("TN4/1", shelf_number="45")
    assert result["floor"] == 4
    assert result["zone_id"] == "F4-T-TN类"
    assert result["feature_ids"] == ["F4-CUSTOM-07"]
    assert result["status"] == "legacy_class_fallback"


def test_named_new_book_shelf_can_use_same_floor_class_zone() -> None:
    """测试namednew图书书架判断usesame楼层class分区信息"""
    result = svc.locate("F275/208.2", "二楼嘉庚新书048架")
    assert result["floor"] == 2
    assert result["zone_id"] == "F2-F"
    assert result["feature_ids"] == ["F2-F-02"]
    assert result["status"] == "catalogue_exact_floor_and_rack"


def test_named_new_book_shelf_can_resolve_an_untraced_class_zone_by_shelf() -> None:
    """测试namednew图书书架判断解析untracedclass分区书架信息"""
    result = svc.locate("TM1/50", "四楼嘉庚新书45架")
    assert result["floor"] == 4
    assert result["zone_id"] == "F4-T-TN类"
    assert result["feature_ids"] == ["F4-CUSTOM-07"]
    assert result["status"] == "catalogue_exact_floor_and_rack"
