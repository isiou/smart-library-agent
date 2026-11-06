"""馆藏空间布局：索书号解析、定位链路与数据完整性。

这一层没有数据库依赖，全部跑在 `resources/library_layout.json` 上。
"""

from __future__ import annotations

from itertools import pairwise

import pytest

from app.services import layout_service as svc


# ---------- 分类号解析 ----------


@pytest.mark.parametrize(
    ("call_no", "expected"),
    [
        ("TM1/16", "TM"),
        ("TP311.5/123", "TP"),
        ("TU-0/1", "TU"),
        ("I247.55/1", "I"),
        ("O13/6", "O"),
        ("D693.0/S957C", "D"),
        ("K825.6/1", "K"),
        ("  z12/3  ", "Z"),
        ("i242.4/5", "I"),
    ],
)
def test_parse_class_prefers_two_letters(call_no: str, expected: str) -> None:
    """两字母分类号必须先于单字母命中。

    回归绊线：`TP311.5` 若先取 `T`，会落到「工业技术总论」那段书架，
    而它实际在「计算机技术」那一段。
    """
    assert svc.parse_class(call_no) == expected


def test_parse_class_handles_empty() -> None:
    assert svc.parse_class(None) is None
    assert svc.parse_class("") is None
    assert svc.parse_class("123/456") is None


# ---------- 馆藏地原文 ----------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("四楼嘉庚新书45架", {"level": 4, "shelf": 45}),
        ("三楼嘉庚中文书库12架", {"level": 3, "shelf": 12}),
        ("二楼嘉庚新书1架", {"level": 2, "shelf": 1}),
    ],
)
def test_parse_shelf_text(text: str, expected: dict) -> None:
    assert svc.parse_shelf_text(text) == expected


def test_parse_shelf_text_returns_none_when_unparsable() -> None:
    assert svc.parse_shelf_text(None) is None
    assert svc.parse_shelf_text("嘉庚中文书库") is None
    assert svc.parse_shelf_text("四楼") is None


# ---------- 定位链路 ----------


def test_locate_resolves_floor_and_range() -> None:
    result = svc.locate("TM1/16")
    assert result["matched"] is True
    assert result["floor"] == 4
    assert result["floor_name"] == "四楼"
    assert result["class_code"] == "TM"
    assert result["legend"]["key"] == "T-TN"
    assert result["shelves"] == {"from": 42, "to": 49}
    assert result["blocks"], "定位结果必须给出可高亮的平面区块"
    assert result["source"] == "class-range"


def test_locate_uses_opac_shelf_when_given() -> None:
    """有馆藏地原文时用精确架号，并且楼层以原文为准。"""
    result = svc.locate("TM1/16", "四楼嘉庚新书45架")
    assert result["shelf"] == 45
    assert result["source"] == "opac-shelf"
    assert result["floor"] == 4


def test_locate_opac_shelf_can_move_floor() -> None:
    """跨层复本：分类号说四楼，馆藏地原文说三楼时，以原文为准。"""
    result = svc.locate("TM1/16", "三楼嘉庚中文书库12架")
    assert result["floor"] == 3
    assert result["floor_name"] == "三楼"
    assert result["shelf"] == 12


@pytest.mark.parametrize(
    ("call_no", "floor", "key"),
    [
        ("A123/1", 2, "A"),
        ("B223/1", 2, "B"),
        ("C91/1", 2, "C"),
        ("D693/1", 2, "D"),
        ("E19/1", 2, "E"),
        ("F830/1", 2, "F"),
        ("G40/1", 3, "G"),
        ("H319/1", 3, "H"),
        ("I247.5/1", 3, "I"),
        ("J205/1", 4, "J"),
        ("K825/1", 4, "K"),
        ("N02/1", 4, "N"),
        ("O13/1", 4, "O"),
        ("R5/1", 4, "P-S"),
        ("TM1/1", 4, "T-TN"),
        ("TP311/1", 4, "TP-TV"),
        ("U46/1", 4, "U-Z"),
    ],
)
def test_locate_covers_every_class(call_no: str, floor: int, key: str) -> None:
    result = svc.locate(call_no)
    assert result["matched"] is True
    assert result["floor"] == floor
    assert result["legend"]["key"] == key


def test_locate_unknown_class_is_not_matched() -> None:
    """L、M、W、Y 在中图法里没有对应类目，也不在本馆布局内。

    注意 `ZZZ999` 不适用：两位不在表里会退回单字母 `Z`（综合性图书），
    这是有意的降级，不是漏判。
    """
    result = svc.locate("L123/1")
    assert result["matched"] is False
    assert result["floor"] is None
    assert result["message"]


def test_locate_without_call_no() -> None:
    result = svc.locate(None)
    assert result["matched"] is False
    assert result["source"] == "none"


# ---------- 数据完整性 ----------


def test_every_floor_block_points_to_existing_legend() -> None:
    layout = svc.load_layout()
    keys = {item["key"] for item in layout["legend"]}
    for floor in layout["floors"]:
        for block in floor["blocks"]:
            assert block["legend"] in keys, f"{floor['level']}F 的区块 {block['id']} 指向不存在的图例"
            assert len(block["rect"]) == 4
            assert block["shelves"][0] <= block["shelves"][1]


def test_every_legend_has_blocks_on_its_floor() -> None:
    """图例说某类在第 N 层，那一层就必须真有它的书架段 —— 否则地图上点不到。"""
    layout = svc.load_layout()
    for item in layout["legend"]:
        floor = next(fl for fl in layout["floors"] if fl["level"] == item["floor"])
        assert any(block["legend"] == item["key"] for block in floor["blocks"]), (
            f"图例 {item['key']} 在 {item['floor']} 层没有对应区块"
        )


def test_legend_shelf_ranges_do_not_overlap_within_floor() -> None:
    """同一层的书架区间不能重叠，否则一个架号会同时属于两个大类。"""
    layout = svc.load_layout()
    by_floor: dict[int, list[tuple[int, int, str]]] = {}
    for item in layout["legend"]:
        by_floor.setdefault(item["floor"], []).append((item["shelves"][0], item["shelves"][1], item["key"]))
    for level, ranges in by_floor.items():
        ranges.sort()
        for (_, prev_end, prev_key), (next_start, _, next_key) in pairwise(ranges):
            assert next_start > prev_end, f"{level} 层 {prev_key} 与 {next_key} 的书架区间重叠"


def test_floors_payload_shape() -> None:
    payload = svc.floors_payload()
    assert payload["floors"] and len(payload["floors"]) == 4
    assert all(len(floor["outline"]) >= 4 for floor in payload["floors"])
    assert payload["source"].startswith("https://")


# ---------- API ----------


def test_layout_floors_endpoint(client) -> None:
    response = client.get("/api/v1/layout/floors")
    assert response.status_code == 200
    body = response.json()
    assert len(body["floors"]) == 4
    assert body["legend"]
    assert body["source_title"].startswith("厦门大学嘉庚学院")


def test_layout_locate_endpoint(client) -> None:
    response = client.get("/api/v1/layout/locate", params={"call_no": "TM1/16"})
    assert response.status_code == 200
    body = response.json()
    assert body["matched"] is True
    assert body["floor"] == 4
    assert body["legend"]["key"] == "T-TN"


def test_layout_locate_endpoint_with_shelf_text(client) -> None:
    response = client.get(
        "/api/v1/layout/locate",
        params={"call_no": "TM1/16", "shelf_text": "四楼嘉庚新书45架"},
    )
    body = response.json()
    assert body["shelf"] == 45
    assert body["source"] == "opac-shelf"


def _inside(point: tuple[float, float], polygon: list[list[float]]) -> bool:
    """射线法判断点是否在多边形内。"""
    x, y = point
    inside = False
    for index in range(len(polygon)):
        x1, y1 = polygon[index]
        x2, y2 = polygon[(index + 1) % len(polygon)]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def test_blocks_stay_inside_outline() -> None:
    """区块不能压在建筑轮廓外。

    回归绊线：二楼的 A 块曾落在轮廓缺口外侧，三维里表现为书架悬在楼板之外。
    """
    for floor in svc.load_layout()["floors"]:
        for block in floor["blocks"]:
            # 角点常压在轮廓线上（区块贴墙是正常布局），射线法在边界上不可靠，
            # 所以先朝区块中心缩 1 个单位再判。
            x1, y1, x2, y2 = block["rect"]
            cx = (x1 + x2) / 2
            cy = (y1 + y2) / 2
            corners = [
                (x1 + (1 if x1 < cx else -1), y1 + (1 if y1 < cy else -1)),
                (x2 + (1 if x2 < cx else -1), y1 + (1 if y1 < cy else -1)),
                (x2 + (1 if x2 < cx else -1), y2 + (1 if y2 < cy else -1)),
                (x1 + (1 if x1 < cx else -1), y2 + (1 if y2 < cy else -1)),
            ]
            for corner in corners:
                assert _inside(corner, floor["outline"]), (
                    f"{floor['level']}F 的区块 {block['id']} 有角点落在轮廓外：{corner}"
                )


def test_blocks_do_not_overlap() -> None:
    """同层区块不能重叠，否则一段书架会被画两次、点选也会命中错的那个。"""
    for floor in svc.load_layout()["floors"]:
        blocks = floor["blocks"]
        for i, first in enumerate(blocks):
            ax1, ay1, ax2, ay2 = first["rect"]
            for second in blocks[i + 1 :]:
                bx1, by1, bx2, by2 = second["rect"]
                overlap = ax1 < bx2 and bx1 < ax2 and ay1 < by2 and by1 < ay2
                assert not overlap, f"{floor['level']}F 的 {first['id']} 与 {second['id']} 重叠"
