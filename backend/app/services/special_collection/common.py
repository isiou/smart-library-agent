"""特藏领域共享常量、来源判定与关键词展开工具"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass


logger = logging.getLogger(__name__)


SPECIAL_COLLECTION_CHROMA = "special_collections"
# 批量索引正文截断长度，兼顾研究方向可检索性与嵌入成本
BULK_EMBED_MAX_CONTENT = 2000


# 特藏类型标识常量
TYPE_MINNAN = "minnan"  # 闽南地方文献
TYPE_HONGSHU = "hongshu"  # 红树学人档案
TYPE_LANGUAGE = "language"  # 语言文化资料
TYPE_OTHER = "other"

COLLECTION_TYPES = {
    TYPE_MINNAN: "闽南地方文献",
    TYPE_HONGSHU: "红树学人档案",
    TYPE_LANGUAGE: "语言文化资料",
    TYPE_OTHER: "其他特藏",
}

# 仅此前缀的条目按学人档案处理，避免把文章段落当论文
SCHOLAR_SOURCE_PREFIX = "libdata:scholar:"


def is_scholar_source(source_url: str | None) -> bool:
    """判断来源是否为开放数据导入的学人档案

    Args:
        source_url: 参数值

    Returns:
        布尔结果
    """
    return (source_url or "").startswith(SCHOLAR_SOURCE_PREFIX)


def public_source_url(value: str | None) -> str | None:
    """将内部来源标记还原为可公开访问的链接

    Args:
        value: 参数值

    Returns:
        处理结果
    """
    text = str(value or "").strip()
    if text.startswith("demo:wikidata:"):
        qid = text.rsplit(":", 1)[-1]
        return f"https://www.wikidata.org/wiki/{qid}" if qid else None
    if text.startswith(("http://", "https://")):
        return text
    return None


ENTITY_TYPES = ("person", "place", "org", "work", "event", "time", "concept")

# 文献类型与 Wikidata P31 标签不是主题词，排除出关键词云
_GENERIC_KEYWORDS = {
    "article",
    "review",
    "proceedings paper",
    "editorial material",
    "letter",
    "meeting abstract",
    "article in press",
    "article; early access",
    "journal article (ja)",
    "conference article (ca)",
    "review article",
    "early access",
    "unknown",
    # Wikidata P31 类型标签，非主题词
    "文化遺產",
    "文化遗产",
    "人類",
    "人类",
    "区（市辖区）",
    "文物保护单位",
    "地级市",
    "大城市",
    "国家5a级旅游景区",
    "教育机构",
    "教育機構",
    "島嶼",
    "岛屿",
    "大學",
    "大学",
    "博物館",
    "博物馆",
    "佛寺",
    "港口",
    "鐵路車站",
    "铁路车站",
    "高等教育机构",
    "高等教育機構",
    "音乐类型",
    "歌劇體裁",
    "歌剧体裁",
    "電影",
    "电影",
    "组织",
    "機構",
    "机构",
    "地点",
    "人物",
}


@dataclass
class Triple:
    """一条知识三元组及其类型、置信度与原文依据"""

    subject: str
    predicate: str
    object: str
    subject_type: str = "concept"
    object_type: str = "concept"
    confidence: str = "medium"
    source_span: str = ""


ARCHIVED_STATUS = "archived"

_KIND_RANK = {
    "person": 6,
    "org": 5,
    "work": 4,
    "event": 3,
    "place": 2,
    "time": 1,
    "keyword": 1,
    "concept": 0,
}

_CONFIDENCE_RANK = {"high": 3, "medium": 2, "low": 1}

# 中英术语对照，用于以中文主题匹配英文论文题名与期刊
CURATION_TERM_ALIASES = {
    "红树林": "mangrove",
    "红树": "mangrove",
    "海岸": "coastal",
    "湿地": "wetland",
    "海洋": "marine",
    "生态": "ecolog",
    "河口": "estuar",
    "潮间带": "intertidal",
    "渔业": "fisher",
    "水产": "aquacultur",
    "蓝碳": "blue carbon",
}


def flatten_keywords(value) -> list[str]:
    """将条目关键词摊平为字符串列表并剔除元数据字段

    Args:
        value: 参数值

    Returns:
        处理结果
    """
    out: list[str] = []

    def walk(node) -> None:
        """walk信息

        Args:
            node: 节点参数
        """
        if isinstance(node, str):
            word = node.strip()
            # 原生 SQL 取出的 JSON 列为字符串，需先解析再摊平
            if word.startswith(("[", "{")):
                try:
                    walk(json.loads(word))
                    return
                except (ValueError, TypeError) as exc:
                    logger.warning("关键词 JSON 解析失败：%s", exc)
            if word and len(word) <= 80 and not word.isdigit():
                out.append(word)
        elif isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            for key, item in node.items():
                if str(key) in {"paper_count", "source"}:
                    continue
                walk(item)

    walk(value)
    # dict.fromkeys 保序去重，避免同一词在关键词云重复出现
    return list(dict.fromkeys(out))
