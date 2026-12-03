"""静态 SVG 预览校验与发布"""

from __future__ import annotations

import math
import re
from xml.etree.ElementTree import ParseError, tostring

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring
from langchain_core.tools import tool

from app.tools.arguments import clean_text
from app.utils.context import get_cards_collector


_SVG_NS = "http://www.w3.org/2000/svg"
_MAX_SVG_CHARS = 24_000
_MAX_ELEMENTS = 256
_ELEMENTS = frozenset(
    [
        "svg",
        "g",
        "title",
        "desc",
        "path",
        "rect",
        "circle",
        "ellipse",
        "line",
        "polyline",
        "polygon",
        "text",
        "tspan",
        "defs",
        "linearGradient",
        "radialGradient",
        "stop",
        "marker",
    ]
)
_ATTRIBUTES = frozenset(
    [
        "viewBox",
        "width",
        "height",
        "x",
        "y",
        "x1",
        "y1",
        "x2",
        "y2",
        "cx",
        "cy",
        "r",
        "rx",
        "ry",
        "dx",
        "dy",
        "d",
        "points",
        "id",
        "transform",
        "fill",
        "fill-opacity",
        "fill-rule",
        "stroke",
        "stroke-width",
        "stroke-opacity",
        "stroke-linecap",
        "stroke-linejoin",
        "stroke-dasharray",
        "opacity",
        "font-family",
        "font-size",
        "font-weight",
        "letter-spacing",
        "text-anchor",
        "dominant-baseline",
        "preserveAspectRatio",
        "gradientUnits",
        "gradientTransform",
        "offset",
        "stop-color",
        "stop-opacity",
        "fx",
        "fy",
        "marker-start",
        "marker-mid",
        "marker-end",
        "markerWidth",
        "markerHeight",
        "markerUnits",
        "refX",
        "refY",
        "orient",
    ]
)
_PAINT_ATTRIBUTES = {"fill", "stroke", "stop-color"}
_MARKER_ATTRIBUTES = {"marker-start", "marker-mid", "marker-end"}
_LOCAL_REF = re.compile(r"url\(\s*#[\w-]+\s*\)", re.ASCII)
_COLOR = re.compile(
    r"(?:[a-z]+|#[0-9a-f]{3,8}|(?:rgb|rgba|hsl|hsla)\([0-9.,%+\s-]+\))", re.I
)


def _validate_svg(svg: str) -> str:
    """生成仅含静态元素的 SVG"""
    if not svg or len(svg) > _MAX_SVG_CHARS:
        raise ValueError("SVG 长度须介于 1 到 24000 字符。")
    try:
        root = fromstring(
            svg, forbid_dtd=True, forbid_entities=True, forbid_external=True
        )
    except (ParseError, DefusedXmlException, UnicodeError) as exc:
        raise ValueError(
            "请提供完整 SVG XML，且去掉文档类型声明与 XML 实体定义。"
        ) from exc

    if root.tag not in ("svg", f"{{{_SVG_NS}}}svg"):
        raise ValueError("根元素须为 svg。")
    try:
        x, y, width, height = map(
            float, re.split(r"[\s,]+", root.get("viewBox", "").strip())
        )
    except ValueError as exc:
        raise ValueError("viewBox 须包含四个数值，例如 0 0 640 360。") from exc
    if not all(
        math.isfinite(value) and abs(value) <= 10_000 for value in (x, y, width, height)
    ):
        raise ValueError("viewBox 数值须在 -10000 到 10000 之间。")
    if width < 1 or height < 1:
        raise ValueError("viewBox 的宽高须至少为 1。")

    namespace = f"{{{_SVG_NS}}}" if root.tag.startswith("{") else ""
    for count, element in enumerate(root.iter(), 1):
        if count > _MAX_ELEMENTS:
            raise ValueError("SVG 最多包含 256 个元素。")
        tag = element.tag.removeprefix(namespace)
        if element.tag != namespace + tag or tag not in _ELEMENTS:
            raise ValueError("SVG 包含不支持的元素。请使用基础图形、文字、渐变与箭头。")
        for name, value in element.attrib.items():
            if name not in _ATTRIBUTES:
                raise ValueError("SVG 包含不支持的属性。请使用直接绘制属性。")
            if name in _PAINT_ATTRIBUTES and not (
                _COLOR.fullmatch(value) or _LOCAL_REF.fullmatch(value)
            ):
                raise ValueError("颜色须使用纯色或 SVG 内部引用 url(#id)。")
            if (
                name in _MARKER_ATTRIBUTES
                and value != "none"
                and not _LOCAL_REF.fullmatch(value)
            ):
                raise ValueError("箭头须使用 SVG 内部引用 url(#id)。")
        element.tag = tag
    # 重新序列化以统一命名空间
    root.set("xmlns", _SVG_NS)
    root.set("viewBox", f"{x:g} {y:g} {width:g} {height:g}")
    return tostring(root, encoding="unicode")


@tool
async def render_svg(title: str, svg: str) -> str:
    """
    工具作用：把你绘制的静态 SVG 以图片卡片展示在当前聊天回答中。
    使用条件：读者要求 SVG、图表、示意图或插图时调用。绘制真实数据前先查证数据、单位和来源。
    参数与可选：提供简短的 title 和完整的 svg XML；用 viewBox 设置画布，使用 rect、circle、path、text 等基础图形和直接绘制属性。渐变与箭头用 url(#id) 引用图内定义。
    返回值：成功后返回展示确认，页面在回答结束时显示卡片。正文概述图意与来源，省略 SVG 源码。
    失败与边界：每轮一张图，最多 24000 字符和 256 个元素。脚本、动画、外链、style、嵌入网页或图片一律拒绝。校验失败时简化图形并重试一次，仍失败则用文字说明。
    """
    collector = get_cards_collector()
    if collector is None:
        return "SVG 预览只能在对话中发布。"
    try:
        safe_svg = _validate_svg(svg)
    except ValueError as exc:
        return f"SVG 预览未生成。{exc}"
    title = clean_text(title, max_chars=80) or "SVG 示意图"
    if not collector.publish("svg", "preview", [{"title": title, "svg": safe_svg}]):
        return "本轮已发布 SVG 或已达到卡片上限。"
    return f"已生成「{title}」SVG 预览。请简要说明图意，正文无需再次输出 SVG 源码。"
