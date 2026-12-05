"""馆藏空间布局加载与架位解析服务"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any


LAYOUT_PATH = Path(__file__).resolve().parents[2] / "resources" / "library_layout.json"
MAP_REFERENCE_DATE = "2025-09-01"
SOURCE_PAGE = "https://library.xujc.com/2025/0901/c4536a161543/page.htm"
SOURCE_TITLE = "馆藏布局"
_TWO_LETTER_PREFIXES = {"TN", "TP", "TS", "TQ", "TU"}
_CN_FLOOR = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5}

_CALL_RE = re.compile(r"^([A-Za-z]{1,3})(?=\s*[\d.\-])")
_FLOOR_RE = re.compile(r"([一二三四五1-5])\s*(?:楼|层)")
_FLOOR_ID_RE = re.compile(r"(?:^|\b)F\s*([1-5])(?:\b|$)", re.IGNORECASE)
_FLOOR_ID_SUFFIX_RE = re.compile(r"(?:^|\b)([1-5])\s*F(?:\b|$)", re.IGNORECASE)
_RACK_PURE_RE = re.compile(r"^0*\d{1,3}$")
_RACK_CONTEXT_RE = re.compile(r"(?:嘉庚新书|新书|书架号|架位|书架|架)\s*[:：#-]?\s*0*(\d{1,3})\s*架?")
_RACK_SUFFIX_RE = re.compile(r"0*(\d{1,3})\s*架")
_RACK_RANGE_RE = re.compile(r"(?<!\d)0*(\d{1,3})\s*[-–~至]\s*0*(\d{1,3})(?!\d)")
_FEATURE_SHELF_RE = re.compile(r"书架\s*0*(\d{1,3})(?:\s*[-–~至]\s*0*(\d{1,3}))?")


def _normalize(value: Any) -> str:
    """归一化信息"""
    return re.sub(r"[\u3000\s]+", " ", str(value or "")).strip()


@lru_cache(maxsize=1)
def load_layout() -> dict[str, Any]:
    """读取并缓存布局数据

    Returns:
        处理结果
    """
    with LAYOUT_PATH.open(encoding="utf-8") as handle:
        return json.load(handle)


def _floors() -> list[dict[str, Any]]:
    """floors信息"""
    return load_layout().get("floors") or []


def _level(floor_id: str | None) -> dict[str, Any] | None:
    """level信息"""
    return next((item for item in _floors() if item.get("id") == floor_id), None)


def _level_by_number(number: int | None) -> dict[str, Any] | None:
    """levelnumber信息"""
    return next((item for item in _floors() if item.get("floorNumber") == number), None)


def _zone(floor_id: str | None, zone_id: str | None) -> dict[str, Any] | None:
    """分区信息"""
    floor = _level(floor_id)
    if not floor or not zone_id:
        return None
    return next((zone for zone in floor.get("zones", []) if zone.get("id") == zone_id), None)


def _features_for_zone(floor: dict[str, Any] | None, zone: dict[str, Any] | None) -> list[dict[str, Any]]:
    """features分区信息"""
    if not floor or not zone:
        return []
    wanted = set(zone.get("featureIds") or [])
    return [feature for feature in floor.get("features", []) if feature.get("id") in wanted]


def _zone_anchors(floor: dict[str, Any] | None, zone: dict[str, Any] | None) -> list[dict[str, Any]]:
    """分区anchors信息"""
    return _anchors_for_features(_features_for_zone(floor, zone))


def _anchors_for_features(features: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """anchorsfeatures信息

    Args:
        features: 参数值

    Returns:
        处理结果
    """
    anchors = []
    for feature in features:
        anchor = feature.get("anchorUV")
        if isinstance(anchor, list) and len(anchor) == 2:
            anchors.append(
                {
                    "feature_id": feature.get("id"),
                    "label": feature.get("label") or feature.get("id"),
                    "anchor_uv": [float(anchor[0]), float(anchor[1])],
                }
            )
    return anchors


def _feature_shelf_range(feature: dict[str, Any]) -> tuple[int, int] | None:
    """feature书架range信息"""
    start = feature.get("shelfStart")
    end = feature.get("shelfEnd")
    if isinstance(start, int) and isinstance(end, int):
        return (start, end)
    match = _FEATURE_SHELF_RE.search(feature.get("label") or "")
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2) or match.group(1)))


def _requested_shelf_range(shelf_number: str | None, location_text: str) -> tuple[int, int] | None:
    """解析复本架号区间"""
    for raw in (_normalize(shelf_number), _normalize(location_text)):
        if not raw:
            continue
        match = _RACK_RANGE_RE.search(raw)
        if match:
            start, end = sorted((int(match.group(1)), int(match.group(2))))
            return (start, end)
        match = _RACK_CONTEXT_RE.search(raw) or _RACK_SUFFIX_RE.search(raw)
        if match:
            value = int(match.group(1))
            return (value, value)
        if _RACK_PURE_RE.fullmatch(raw):
            value = int(raw)
            return (value, value)
    return None


def _format_rack_label(shelf_range: tuple[int, int] | None) -> str | None:
    """格式rack标签信息"""
    if not shelf_range:
        return None
    start, end = shelf_range
    return f"{start:03d} 架" if start == end else f"{start:03d}–{end:03d} 架"


def _rank_shelf_matches(features: list[dict[str, Any]], requested: tuple[int, int]) -> list[dict[str, Any]]:
    """rank书架匹配信息

    Args:
        features: 参数值
        requested: 参数值

    Returns:
        处理结果
    """
    start, end = requested

    def score(feature: dict[str, Any]) -> tuple[int, int, int] | None:
        """评分信息

        Args:
            feature: 参数值

        Returns:
            处理结果
        """
        feature_range = _feature_shelf_range(feature)
        if not feature_range:
            return None
        feature_start, feature_end = feature_range
        overlap = max(0, min(feature_end, end) - max(feature_start, start) + 1)
        if not overlap:
            return None
        contains = int(feature_start <= start and feature_end >= end)
        width = feature_end - feature_start
        return (contains, overlap, -width)

    ranked = [(score(feature), feature) for feature in features]
    matches = [(value, feature) for value, feature in ranked if value is not None]
    matches.sort(key=lambda item: item[0], reverse=True)
    return [feature for _, feature in matches]


def _zone_for_feature(floor: dict[str, Any], feature: dict[str, Any]) -> dict[str, Any] | None:
    """分区feature信息"""
    zone_id = feature.get("semanticZoneId")
    return next(
        (zone for zone in floor.get("zones") or [] if zone.get("id") == zone_id),
        None,
    )


def _match_shelf_features(
    floor: dict[str, Any],
    zone: dict[str, Any] | None,
    requested: tuple[int, int],
    allow_floor_search: bool,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """在分区内选择具体色块"""
    zone_features = _features_for_zone(floor, zone)
    matched = _rank_shelf_matches(zone_features, requested)
    if matched:
        return matched, zone
    if zone_features:
        return zone_features, zone
    if allow_floor_search:
        matched = _rank_shelf_matches(floor.get("features") or [], requested)
        if matched:
            return matched, _zone_for_feature(floor, matched[0])
    return [], zone


def parse_call_number(call_number: str | None) -> dict[str, str | None]:
    """解析索书号分类号

    Args:
        call_number: 参数值

    Returns:
        处理结果
    """
    raw = str(call_number or "").strip()
    normalized = re.sub(r"[\u3000\s]+", " ", raw).upper()
    match = _CALL_RE.match(normalized)
    if not match:
        return {
            "raw": raw,
            "normalized": normalized,
            "classCode": None,
            "classLetter": None,
            "classPrefix": None,
        }
    class_code = match.group(1)
    prefix = class_code[:2] if class_code[:2] in _TWO_LETTER_PREFIXES else class_code[0]
    return {
        "raw": raw,
        "normalized": normalized,
        "classCode": class_code,
        "classLetter": class_code[0],
        "classPrefix": prefix,
    }


def parse_class(call_no: str | None) -> str | None:
    """取索书号中的分类号

    Args:
        call_no: 参数值

    Returns:
        处理结果
    """
    return parse_call_number(call_no).get("classCode")


def class_prefix_for_token(token: str | None) -> str | None:
    """归一化数据库分类前缀

    Args:
        token: 令牌参数

    Returns:
        处理结果
    """
    value = _normalize(token).upper()
    if not value:
        return None
    if value[:2] in _TWO_LETTER_PREFIXES:
        return value[:2]
    return value[0]


def parse_floor_from_text(text: str | None) -> int | None:
    """从馆藏地文本解析楼层号

    Args:
        text: 文本参数

    Returns:
        处理结果
    """
    value = _normalize(text)
    if not value:
        return None
    match = _FLOOR_RE.search(value)
    if match:
        token = match.group(1)
        return _CN_FLOOR.get(token) or int(token)
    match = _FLOOR_ID_RE.search(value) or _FLOOR_ID_SUFFIX_RE.search(value)
    return int(match.group(1)) if match else None


def parse_rack_number(text: str | None) -> int | None:
    """从文本解析架号

    Args:
        text: 文本参数

    Returns:
        处理结果
    """
    value = _normalize(text)
    if not value:
        return None
    if _RACK_PURE_RE.fullmatch(value):
        return int(value)
    match = _RACK_CONTEXT_RE.search(value) or _RACK_SUFFIX_RE.search(value)
    return int(match.group(1)) if match else None


@lru_cache(maxsize=1)
def class_zone_map() -> dict[str, tuple[int, str]]:
    """将分类代码映射到楼层与分区

    Returns:
        处理结果
    """
    mapping: dict[str, tuple[int, str]] = {}
    for floor in _floors():
        for zone in floor.get("zones") or []:
            for code in zone.get("classificationCodes") or []:
                mapping.setdefault(str(code).upper(), (int(floor["floorNumber"]), zone.get("id")))
    return mapping


def _class_fallback(class_prefix: str | None, class_letter: str | None) -> tuple[int | None, str | None]:
    """按分区分类代码反查楼层与分区"""
    for code in (class_prefix, class_letter):
        if not code:
            continue
        for floor in _floors():
            for zone in floor.get("zones") or []:
                if code in (zone.get("classificationCodes") or []):
                    return int(floor["floorNumber"]), zone.get("id")
    return None, None


def _locate_zone(
    floor_id: str | None, class_prefix: str | None, class_letter: str | None
) -> dict[str, Any] | None:
    """locate分区信息

    Args:
        floor_id: 参数值
        class_prefix: 参数值
        class_letter: 参数值

    Returns:
        处理结果
    """
    floor = _level(floor_id)
    if not floor:
        return None
    for code in (class_prefix, class_letter):
        if not code:
            continue
        matched = next(
            (zone for zone in floor.get("zones") or [] if code in (zone.get("classificationCodes") or [])),
            None,
        )
        if matched:
            return matched
    return None


def _special_rule(location_text: str) -> str | None:
    """筛选导航语义所需的馆藏地"""
    if "密集" in location_text:
        return "staff_assisted"
    if "嘉庚新书" in location_text or "新书架" in location_text:
        return "named_shelf"
    if (
        "过刊" in location_text
        or "合订本" in location_text
        or "期刊" in location_text
        or "现刊" in location_text
        or "报纸" in location_text
        or "过报" in location_text
    ):
        return "periodicals"
    return None


def _periodical_zone(location_text: str) -> dict[str, Any] | None:
    """将期刊馆藏地映射到五楼分区"""
    if "报纸" in location_text:
        return _zone("F5", "F5-报纸")
    if "外文" in location_text:
        return _zone("F5", "F5-FOREIGN")
    if "2013" in location_text or "2018" in location_text:
        return _zone("F5", "F5-BACK-2013-2018")
    if "2019" in location_text or "2024" in location_text:
        return _zone("F5", "F5-BACK-2019-2024")
    if "2015" in location_text or "过报" in location_text or "学报" in location_text:
        return _zone("F5", "F5-SOCIETY-2015")
    if "现刊" in location_text:
        return _zone("F5", "F5-CURRENT")
    # 缺少年份或类别时无法确定五楼分区
    return None


def _status_label(status: str) -> str:
    """状态标签信息"""
    return {
        "catalogue_exact_floor_and_rack": "目录：楼层与架号",
        "catalogue_floor_only": "目录：仅到楼层",
        "legacy_class_fallback": "分类推断",
        "staff_assisted": "需服务台协助",
        "unresolved": "无法确定",
    }.get(status, "无法确定")


def _empty_result(call_no: str | None) -> dict[str, Any]:
    """空值结果

    Args:
        call_no: 参数值

    Returns:
        处理结果
    """
    return {
        "call_no": _normalize(call_no) or None,
        "matched": False,
        "class_code": None,
        "class_prefix": None,
        "floor": None,
        "floor_name": None,
        "zone_id": None,
        "zone_label": None,
        "legend": None,
        "shelf": None,
        "rack_label": None,
        "feature_ids": [],
        "anchors": [],
        "anchor_uv": None,
        "status": "unresolved",
        "status_label": _status_label("unresolved"),
        "source": "none",
        "confidence": "low",
        "spatial_precision": "unresolved",
        "requires_onsite_verification": True,
        "map_reference_date": MAP_REFERENCE_DATE,
        "instruction": "",
        "message": "",
        "resolved_by": None,
    }


def locate(
    call_no: str | None,
    shelf_text: str | None = None,
    shelf_number: str | None = None,
) -> dict[str, Any]:
    """解析索书号与馆藏地为定位结果

    Args:
        call_no: 索书号
        shelf_text: 目录馆藏地原文
        shelf_number: 架号字段

    Returns:
        处理结果
    """
    result = _empty_result(call_no)
    parsed = parse_call_number(call_no)
    result.update({"class_code": parsed["classCode"], "class_prefix": parsed["classPrefix"]})
    location_text = _normalize(" ".join(part for part in (shelf_text, shelf_number) if part))
    if not parsed["classCode"] and not location_text:
        result["message"] = "缺少可识别的索书号或馆藏地"
        return result

    special = _special_rule(location_text)
    requested_shelf = _requested_shelf_range(shelf_number, location_text)
    rack_number = (
        requested_shelf[0]
        if requested_shelf
        else parse_rack_number(_normalize(shelf_number) or location_text)
    )
    rack_label = _format_rack_label(requested_shelf)
    if rack_label is None and rack_number is not None:
        rack_label = _format_rack_label((rack_number, rack_number))
    explicit_floor = parse_floor_from_text(location_text)
    fallback_floor, fallback_zone_id = _class_fallback(parsed["classPrefix"], parsed["classLetter"])

    if special == "staff_assisted":
        result.update(
            {
                "matched": True,
                "floor": 1,
                "floor_name": "一楼（未建模）",
                "shelf": rack_number,
                "rack_label": rack_label,
                "status": "staff_assisted",
                "status_label": _status_label("staff_assisted"),
                "source": "staff-assisted",
                "confidence": "high_for_collection_type",
                "resolved_by": "catalogue_location_special_rule",
                "spatial_precision": "no_public_shelf_coordinate",
                "instruction": "密集书库不开放读者自行进入，请携带馆藏信息到图书馆服务台确认取阅方式，并以馆员指引为准。",
                "message": "密集书库不开放读者自行进入，请向服务台确认。",
            }
        )
        return result

    floor_number = explicit_floor or (5 if special == "periodicals" else None) or fallback_floor
    floor_id = f"F{floor_number}" if floor_number else None
    floor = _level_by_number(floor_number)
    floor_name = floor.get("name") if floor else (f"{floor_number}楼" if floor_number else None)

    zone: dict[str, Any] | None = None
    if special == "periodicals" and floor_number == 5:
        zone = _periodical_zone(location_text)
    # 分类兜底分区仅在与显式楼层同层时有效
    if zone is None and fallback_zone_id and fallback_floor == floor_number:
        zone = _zone(f"F{fallback_floor}", fallback_zone_id) if fallback_floor else None
    if zone is None:
        zone = _locate_zone(floor_id, parsed["classPrefix"], parsed["classLetter"])

    if explicit_floor is not None:
        status = "catalogue_exact_floor_and_rack" if rack_number is not None else "catalogue_floor_only"
        source = "catalogue-location"
        confidence = "high_for_floor"
        resolved_by = "catalogue_holding_location_floor"
    elif special == "periodicals":
        status = "catalogue_floor_only"
        source = "catalogue-location"
        confidence = "medium_for_floor"
        resolved_by = "catalogue_special_collection_label"
    elif fallback_floor is not None:
        status = "legacy_class_fallback"
        source = "class-fallback"
        confidence = "low_legacy_fallback"
        resolved_by = "legacy_class_to_floor_fallback"
    else:
        status = "unresolved"
        source = "none"
        confidence = "low"
        resolved_by = "unresolved"

    if requested_shelf and floor is not None:
        # 新书架不覆盖同层精确架号
        allow_floor_search = special != "named_shelf" or (
            zone is not None and not _features_for_zone(floor, zone)
        )
        selected_features, matched_zone = _match_shelf_features(
            floor,
            zone,
            requested_shelf,
            allow_floor_search=allow_floor_search,
        )
        if matched_zone is not None:
            zone = matched_zone
        anchors = _anchors_for_features(selected_features)
    else:
        anchors = _zone_anchors(floor, zone)
    feature_ids = [item["feature_id"] for item in anchors]
    anchor_uv = anchors[0]["anchor_uv"] if len(anchors) == 1 else None
    result.update(
        {
            "matched": floor_number is not None,
            "floor": floor_number,
            "floor_name": floor_name,
            "zone_id": zone.get("id") if zone else None,
            "zone_label": ((zone.get("shortLabel") or zone.get("label")) if zone else None),
            "legend": (
                {
                    "key": zone["id"],
                    "label": zone.get("shortLabel") or zone.get("label"),
                    "color": zone.get("legendColor") or "#8f8b81",
                }
                if zone
                else None
            ),
            "shelf": rack_number,
            "rack_label": rack_label,
            "feature_ids": feature_ids,
            "anchors": anchors,
            "anchor_uv": anchor_uv,
            "status": status,
            "status_label": _status_label(status),
            "source": source,
            "confidence": confidence,
            "spatial_precision": (
                "catalogue_rack_label_no_rack_xy"
                if rack_number is not None
                else (
                    "schematic_zone_feature_anchors"
                    if anchors
                    else ("floor_only_no_xy" if floor_number else "unresolved")
                )
            ),
            "instruction": "",
            "message": "",
            "resolved_by": resolved_by,
        }
    )

    if rack_label is not None and explicit_floor is not None:
        result["instruction"] = (
            f"目录馆藏地指向{floor_number}楼，架号为{rack_label}。"
            "请以楼层当前导览牌核对该架位置；当前相对地图不包含移架后的书架级坐标。"
        )
    elif zone and anchors and floor_number is not None:
        result["instruction"] = (
            f"可先前往{floor_number}楼{zone.get('shortLabel') or zone.get('label')}区域作为示意锚点，"
            "再按现场最新架标查找。该区域来自 v5 手动描点模型，不是书架级坐标。"
        )
    elif zone and floor_number is not None:
        result["instruction"] = (
            f"目录信息可确定{floor_number}楼{zone.get('shortLabel') or zone.get('label')}，"
            "但当前 v5 模型尚未描绘该区域；请按现场新版导览标识定位。"
        )
    elif floor_number is not None:
        result["instruction"] = (
            f"目录信息可确定{floor_number}楼，但无法从当前底图确定具体区域或书架坐标；"
            "请按现场新版导览标识定位。"
        )
    else:
        result["message"] = "缺少可识别的馆藏地或索书号分类号，暂不能可靠确定楼层。"
        result["instruction"] = "请补充目录记录中的馆藏地和索书号。"

    return result


def _feature_out(feature: dict[str, Any]) -> dict[str, Any]:
    """feature信息

    Args:
        feature: 参数值

    Returns:
        处理结果
    """
    return {
        "id": feature.get("id"),
        "label": feature.get("label"),
        "type": feature.get("type"),
        "color": feature.get("color") or "#8f8b81",
        "trace_confidence": feature.get("traceConfidence") or "low",
        "polygon_uv": feature.get("polygonUV"),
        "anchor_uv": feature.get("anchorUV"),
        "bbox_uv": feature.get("bboxUV"),
        "semantic_zone_id": feature.get("semanticZoneId"),
        "rack_group": feature.get("rackGroup"),
        "note": feature.get("note") or "",
    }


def _open_area_out(area: dict[str, Any]) -> dict[str, Any]:
    """openarea信息"""
    return {
        "id": area.get("id"),
        "label": area.get("label"),
        "kind": area.get("kind"),
        "polygon_uv": area.get("polygonUV") or [],
        "trace_confidence": area.get("traceConfidence") or "low",
        "note": area.get("note") or "",
    }


def _zone_out(zone: dict[str, Any]) -> dict[str, Any]:
    """分区信息

    Args:
        zone: 分区参数

    Returns:
        处理结果
    """
    return {
        "id": zone.get("id"),
        "label": zone.get("label"),
        "short_label": zone.get("shortLabel") or zone.get("label"),
        "subject": zone.get("subject") or "",
        "class_codes": zone.get("classificationCodes") or [],
        "shelf_range_text": zone.get("shelfRangeText") or "",
        "color": zone.get("legendColor") or "#8f8b81",
        "trace_confidence": zone.get("traceConfidence") or "low",
        "feature_ids": zone.get("featureIds") or [],
    }


def _floor_out(floor: dict[str, Any]) -> dict[str, Any]:
    """楼层信息

    Args:
        floor: 楼层参数

    Returns:
        处理结果
    """
    aspect = floor.get("relativePlanAspect") or {}
    return {
        "level": floor.get("floorNumber"),
        "name": floor.get("name"),
        "aspect": {
            "east_west": aspect.get("eastWest") or 1.0,
            "north_south": aspect.get("northSouth") or 1.0,
            "source_width_over_height": aspect.get("sourceWidthOverHeight") or 1.0,
        },
        "source_crop": floor.get("sourceCropPx") or {},
        "footprint_uv": floor.get("footprintUV") or [],
        "open_areas": [_open_area_out(area) for area in floor.get("openAreas") or []],
        "zones": [_zone_out(zone) for zone in floor.get("zones") or []],
        "features": [_feature_out(feature) for feature in floor.get("features") or []],
    }


def floors_payload() -> dict[str, Any]:
    """生成平面图页面的完整数据

    Returns:
        处理结果
    """
    layout = load_layout()
    source = layout.get("source") or {}
    floors = [_floor_out(floor) for floor in _floors()]
    legend = [
        {
            "key": zone["id"],
            "label": zone["short_label"],
            "classes": zone["class_codes"],
            "floor": floor["level"],
            "color": zone["color"],
            "kind": "collection" if zone["class_codes"] else "functional",
        }
        for floor in floors
        for zone in floor["zones"]
        if zone["feature_ids"]
    ]
    note = source.get("traceDisclaimer") or ""
    note += (
        " 本模型只含 v5 主色块与中庭，不含卫生间、楼梯、房间号等设施点；"
        "不是 CAD/BIM，也没有书架级 XY 坐标，具体架位以馆藏目录和现场架标为准。"
    )
    return {
        "version": int(str(layout.get("schemaVersion") or "5").split(".")[0]),
        "source": SOURCE_PAGE,
        "source_title": SOURCE_TITLE,
        "note": note,
        "map_reference_date": source.get("sourcePageDate") or MAP_REFERENCE_DATE,
        "model_status": layout.get("modelStatus") or "",
        "floors": floors,
        "legend": legend,
    }


__all__ = [
    "LAYOUT_PATH",
    "MAP_REFERENCE_DATE",
    "class_prefix_for_token",
    "class_zone_map",
    "floors_payload",
    "load_layout",
    "locate",
    "parse_call_number",
    "parse_class",
    "parse_floor_from_text",
    "parse_rack_number",
]
