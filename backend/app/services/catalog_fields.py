"""在线目录的字段、排序与参数归一化。

OPAC 的检索字段与排序字段是前端脚本里的字符串约定；这里只做映射，不复制检索逻辑。
工具、路由与服务共用同一份映射，避免某一处接受 title 而另一处只接受 02。
"""

from __future__ import annotations

from app.schemas.catalog import CatalogOption


# 阅读端公开的检索字段。search_books 工具只暴露这一组；服务层仍支持更细的
# 字段映射，供详情页的同作者/同类线索使用。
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

# 工具与接口可接受的别名。中文标签也接受，模型偶尔会把展示名直接传回来。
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

# 内部字段 -> OPAC fieldCode。marc_no 不是 OPAC 检索字段，由服务层改走详情接口。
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
    """把用户输入的字段名归一化为内部字段。未知字段按任意词处理。"""
    return _FIELD_ALIASES.get((field or "").strip().lower(), "any")


def opac_field_code(field: str | None) -> str:
    """返回 OPAC 检索字段码；marc_no 没有检索字段码。"""
    normalized = normalize_search_field(field)
    return _FIELD_TO_OPAC.get(normalized, "any")


def normalize_sort_field(field: str | None) -> str:
    return _SORT_ALIASES.get((field or "").strip().lower(), "relevance")


def normalize_sort_type(sort_type: str | None) -> str:
    value = (sort_type or "desc").strip().lower()
    return value if value in _SORT_TYPES else "desc"


def is_marc_query(value: str) -> bool:
    """10 位纯数字按书目记录号处理。

    OPAC 的任意词检索不包含 marcRecNo；记录号只能走详情接口。这个判断只用于
    在线模式的 search_books，避免把普通 10 位数字题名误判成记录号。
    """
    text = (value or "").strip()
    return len(text) == 10 and text.isdigit()
