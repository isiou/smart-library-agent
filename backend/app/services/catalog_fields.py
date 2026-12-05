"""在线目录字段与参数归一化"""

from __future__ import annotations

from app.services.catalog_models import CatalogOption


# 阅读端公开的检索字段
SEARCH_FIELD_OPTIONS = [
    CatalogOption(code="any", label="任意词"),
    CatalogOption(code="title", label="题名"),
    CatalogOption(code="author", label="责任者"),
    CatalogOption(code="isbn", label="ISBN"),
    CatalogOption(code="call_no", label="索书号"),
]

SORT_OPTIONS = [
    CatalogOption(code="relevance", label="相关度"),
    CatalogOption(code="cata_date", label="入藏日期"),
    CatalogOption(code="title", label="题名"),
    CatalogOption(code="author", label="责任者"),
    CatalogOption(code="call_no", label="索书号"),
    CatalogOption(code="publisher", label="出版社"),
    CatalogOption(code="pub_year", label="出版日期"),
]

# 检索字段的可用别名
_FIELD_ALIASES = {
    "": "any",
    "any": "any",
    "任意词": "any",
    "keyword": "any",
    "title": "title",
    "题名": "title",
    "02": "title",
    "author": "author",
    "责任者": "author",
    "著者": "author",
    "03": "author",
    "subject": "subject",
    "主题": "subject",
    "主题词": "subject",
    "04": "subject",
    "isbn": "isbn",
    "05": "isbn",
    "classification": "classification",
    "分类": "classification",
    "分类号": "classification",
    "07": "classification",
    "call_no": "call_no",
    "callno": "call_no",
    "索书号": "call_no",
    "08": "call_no",
    "publisher": "publisher",
    "出版社": "publisher",
    "09": "publisher",
    "series": "series",
    "丛书": "series",
    "丛书名": "series",
    "10": "series",
    "marc_no": "marc_no",
    "marc": "marc_no",
    "书目记录号": "marc_no",
    "记录号": "marc_no",
}

# 内部字段到 OPAC 检索字段码的映射
_FIELD_TO_OPAC = {
    "any": "any",
    "title": "02",
    "author": "03",
    "subject": "04",
    "isbn": "05",
    "classification": "07",
    "call_no": "08",
    "publisher": "09",
    "series": "10",
}

_SORT_ALIASES = {
    "": "relevance",
    "relevance": "relevance",
    "相关度": "relevance",
    "cata_date": "cataDate",
    "catadate": "cataDate",
    "入藏日期": "cataDate",
    "title": "title",
    "题名": "title",
    "author": "author",
    "责任者": "author",
    "call_no": "callNo",
    "callno": "callNo",
    "索书号": "callNo",
    "publisher": "publisher",
    "出版社": "publisher",
    "pub_year": "pubYear",
    "pubyear": "pubYear",
    "出版日期": "pubYear",
    "出版年": "pubYear",
}

_SORT_TYPES = {"asc", "desc"}


def normalize_search_field(field: str | None) -> str:
    """将用户输入字段名归一化为内部字段

    Args:
        field: 字段参数

    Returns:
        文本结果
    """
    return _FIELD_ALIASES.get((field or "").strip().lower(), "any")


def opac_field_code(field: str | None) -> str:
    """返回 OPAC 检索字段码

    Args:
        field: 字段参数

    Returns:
        文本结果
    """
    normalized = normalize_search_field(field)
    return _FIELD_TO_OPAC.get(normalized, "any")


def normalize_sort_field(field: str | None) -> str:
    """将排序字段归一化为 OPAC 排序字段

    Args:
        field: 字段参数

    Returns:
        文本结果
    """
    return _SORT_ALIASES.get((field or "").strip().lower(), "relevance")


def normalize_sort_type(sort_type: str | None) -> str:
    """归一化排序方向

    Args:
        sort_type: 参数值

    Returns:
        文本结果
    """
    value = (sort_type or "desc").strip().lower()
    return value if value in _SORT_TYPES else "desc"


def is_marc_query(value: str) -> bool:
    """判断查询值是否为书目记录号

    Args:
        value: 文本结果

    Returns:
        布尔结果
    """
    text = (value or "").strip()
    return len(text) == 10 and text.isdigit()
