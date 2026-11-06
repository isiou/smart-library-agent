"""馆藏空间布局服务。

数据源是 `resources/library_layout.json` —— 按图书馆官网「馆藏布局」图
（2025-09-01）手工建模的四层平面：建筑轮廓、中庭、分类区、书架区间、房间与设施。
**布局的唯一事实源是这个 JSON**，页面与接口都从它读，改布局只改数据。

定位链路（三级，逐级降级）：

  1. 索书号 → 分类号（`TM1/16` → `TM`）：中文图书馆按索书号排架，分类号决定楼层与区段；
  2. 分类号 → 楼层 + 书架区间：来自 JSON 的 legend，区间与官方图上印的一致；
  3. 可选：线上 OPAC 的「馆藏地」原文（如 `四楼嘉庚新书45架`）→ 精确架号。

第 3 级只有在调用方**已经拿到**馆藏地原文时才生效。不在本模块里发起网络请求：
把一次馆藏查询塞进定位接口，会让平面图在断网时整页不可用，而前两级纯属静态数据。

一个已知的数据边界：本地 45 万册馆藏只有索书号、没有架位字段，所以离线只能定位到
「四楼 · T-TN 区（42–49 架）」这一级。不要把区间内的位置按比例插值成某个具体架号 ——
那是在编造馆藏事实。
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any


LAYOUT_PATH = Path(__file__).resolve().parents[2] / "resources" / "library_layout.json"

# 索书号以 1–2 个字母开头（中图法分类号），后面可能直接跟数字或小数点。
_CLASS_RE = re.compile(r"^\s*([A-Za-z]{1,2})")

# OPAC 馆藏地原文里的架位：`四楼嘉庚新书45架`、`三楼嘉庚中文书库12架`。
_SHELF_RE = re.compile(r"([一二三四五六七八九\d]+)\s*楼.*?(\d+)\s*架")

_CN_DIGITS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


@lru_cache(maxsize=1)
def load_layout() -> dict[str, Any]:
    """读取并缓存布局数据。文件缺失时抛错而不是返回空结构 —— 静默空图比报错更难查。"""
    with LAYOUT_PATH.open(encoding="utf-8") as handle:
        return json.load(handle)


def _legend_by_class() -> dict[str, dict[str, Any]]:
    """分类号 → 图例项。两字母优先，所以 `TP` 不会先命中 `T`。"""
    index: dict[str, dict[str, Any]] = {}
    for item in load_layout()["legend"]:
        for code in item["classes"]:
            index.setdefault(code.upper(), item)
    return index


def parse_class(call_no: str | None) -> str | None:
    """从索书号取分类号。

    先试两字母（`TP`、`TM`、`TU`），再退回单字母（`I`、`O`、`K`）。
    顺序不能反：`TP311.5/123` 若先取单字母会落到 `T`，跑到「工业技术总论」那一段去。
    """
    if not call_no:
        return None
    match = _CLASS_RE.match(call_no)
    if not match:
        return None
    letters = match.group(1).upper()
    index = _legend_by_class()
    if len(letters) == 2 and letters in index:
        return letters
    if letters[0] in index:
        return letters[0]
    return letters


def parse_shelf_text(text: str | None) -> dict[str, int] | None:
    """从 OPAC 馆藏地原文里取楼层与架号。

    `四楼嘉庚新书45架` → `{"level": 4, "shelf": 45}`。取不到就返回 None，
    由调用方退回「分类区段」这一级。
    """
    if not text:
        return None
    match = _SHELF_RE.search(text)
    if not match:
        return None
    floor_token, shelf = match.groups()
    level = int(floor_token) if floor_token.isdigit() else _CN_DIGITS.get(floor_token)
    if not level:
        return None
    return {"level": level, "shelf": int(shelf)}


def _blocks_for(legend_key: str, level: int) -> list[str]:
    """该楼层上属于这个图例项的所有书架段（一个大类常被拆成几段排架）。"""
    for floor in load_layout()["floors"]:
        if floor["level"] != level:
            continue
        return [block["id"] for block in floor["blocks"] if block["legend"] == legend_key]
    return []


def locate(call_no: str | None, shelf_text: str | None = None) -> dict[str, Any]:
    """把索书号解析成平面图上的位置。

    返回值是**统一结构**，前端只认这一种：命中与否、楼层、图例项、书架区间、
    涉及的平面区块、以及（可能有的）精确架号。
    """
    payload: dict[str, Any] = {
        "call_no": (call_no or "").strip() or None,
        "matched": False,
        "class_code": None,
        "floor": None,
        "floor_name": None,
        "legend": None,
        "shelves": None,
        "blocks": [],
        "shelf": None,
        "source": "none",
        "message": "",
    }

    if not call_no:
        payload["message"] = "没有可解析的索书号"
        return payload

    code = parse_class(call_no)
    payload["class_code"] = code
    entry = _legend_by_class().get(code) if code else None
    if not entry:
        payload["message"] = f"索书号「{call_no}」的分类号不在馆藏布局内"
        return payload

    level = int(entry["floor"])
    floor = next((item for item in load_layout()["floors"] if item["level"] == level), None)
    payload.update(
        {
            "matched": True,
            "floor": level,
            "floor_name": floor["name"] if floor else f"{level}楼",
            "legend": {
                "key": entry["key"],
                "label": entry["label"],
                "color": entry["color"],
            },
            "shelves": {"from": entry["shelves"][0], "to": entry["shelves"][1]},
            "blocks": _blocks_for(entry["key"], level),
            "source": "class-range",
            "message": "",
        }
    )

    # 有馆藏地原文时再往下一级：它比分类区间精确，但可能指向别的楼层（跨层复本），
    # 所以楼层以原文为准 —— 读者手上的那本书确实在那层。
    exact = parse_shelf_text(shelf_text)
    if exact:
        payload["shelf"] = exact["shelf"]
        payload["source"] = "opac-shelf"
        if exact["level"] != level:
            payload["floor"] = exact["level"]
            moved = next((item for item in load_layout()["floors"] if item["level"] == exact["level"]), None)
            payload["floor_name"] = moved["name"] if moved else f"{exact['level']}楼"

    return payload


def floors_payload() -> dict[str, Any]:
    """平面图页面的完整数据：楼层几何 + 图例。"""
    layout = load_layout()
    return {
        "version": layout["version"],
        "source": layout["source"],
        "source_title": layout["source_title"],
        "note": layout["note"],
        "floors": layout["floors"],
        "legend": layout["legend"],
    }
