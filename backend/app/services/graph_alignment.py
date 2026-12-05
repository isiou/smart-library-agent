"""三元组实体名到规范名的对齐"""

from __future__ import annotations

import re
import unicodedata


# 语料中出现的简繁字形对照表
_TRAD_SIMP_PAIRS = """
臺台 檯台 灣湾 閩闽 廈厦 門门 陳陈 鄭郑 語语 學学 國国 縣县 區区 鎮镇 島岛
陽阳 龍龙 鳳凤 華华 僑侨 慶庆 廣广 東东 寧宁 蘇苏 紀纪 錄录 術术 藝艺 館馆
書书 圖图 電电 鐵铁 車车 線线 橋桥 場场 業业 產产 權权 會会 議议 員员 團团
隊队 軍军 戰战 時时 間间 點点 數数 體体 醫医 藥药 衛卫 護护 環环 樹树 紅红
綠绿 藍蓝 黃黄 長长 開开 關关 劉刘 張张 楊杨 趙赵 吳吴 孫孙 馬马 羅罗 謝谢
許许 韓韩 鄧邓 蕭萧 蔣蒋 葉叶 盧卢 鍾钟 譚谭 陸陆 賈贾 韋韦 鄒邹 閻阎
顧顾 龔龚 萬万 錢钱 嚴严 湯汤 雲云 謠谣 遺遗 跡迹 鄉乡 慶庆 廟庙 窯窑
磚砖 業业 職职 術术 專专 屬属 級级 轄辖 稱称 嶺岭 嶼屿 灘滩 濱滨 漁渔
養养 種种 植植 動动 濕湿 澤泽 鹽盐 鹼碱 質质 統统 計计 標标 準准 則则
規规 範范 圍围 擴扩 敘叙 讀读 寫写 編编 輯辑 譯译 註注 釋释 檔档 庫库
檢检 索索 尋寻 聯联 繫系 網网 絡络 訊讯 號号 碼码 軟软 盤盘 鍵键 題题
籤签 頁页 鏈链 結结 節节 導导 覽览 觀观 賞赏 廳厅 願愿 歲岁 曆历 鐘钟
"""

_TRAD_TO_SIMP = {}
for _pair in _TRAD_SIMP_PAIRS.split():
    if len(_pair) == 2:
        _TRAD_TO_SIMP[ord(_pair[0])] = _pair[1]
_SIMP_TO_TRAD = {value: chr(key) for key, value in _TRAD_TO_SIMP.items()}
# 多对一反向映射的高频字形修正表
_SIMP_TO_TRAD.update({"台": "臺", "钟": "鍾"})

TRAD_TO_SIMP_TABLE = str.maketrans(_TRAD_TO_SIMP)
SIMP_TO_TRAD_TABLE = str.maketrans(_SIMP_TO_TRAD)

# 模型常用实体类型别名表
_KIND_ALIASES = {
    "people": "person",
    "human": "person",
    "organization": "org",
    "organisation": "org",
    "institution": "org",
    "company": "org",
    "location": "place",
    "place": "place",
    "work": "work",
    "publication": "work",
    "event": "event",
    "time": "time",
    "date": "time",
    "concept": "concept",
}
_ALLOWED_KINDS = ("person", "place", "org", "work", "event", "time", "concept")


def canonical_kind(value: str | None, default: str = "concept") -> str:
    """将实体类型收窄到图谱支持的类型

    Args:
        value: 参数值
        default: 文本结果

    Returns:
        文本结果
    """
    key = str(value or "").strip().lower()
    kind = _KIND_ALIASES.get(key, key)
    return kind if kind in _ALLOWED_KINDS else default


# 仅去除末尾敬称
_HONORIFIC_RE = re.compile(r"\s*(先生|女士|教授|博士|老师|馆长|院士|同志)$")

# 统一全角半角并折叠名字内部空白
_SPACE_RE = re.compile(r"\s+")


def to_simplified(text: str) -> str:
    """按内置字表转换简体

    Args:
        text: 文本结果

    Returns:
        文本结果
    """
    return (text or "").translate(TRAD_TO_SIMP_TABLE)


def to_traditional(text: str) -> str:
    """按内置字表转换繁体

    Args:
        text: 文本结果

    Returns:
        文本结果
    """
    return (text or "").translate(SIMP_TO_TRAD_TABLE)


def normalize_entity_name(name: str) -> str:
    """机械归一化实体名

    Args:
        name: 文本结果

    Returns:
        文本结果
    """
    text = unicodedata.normalize("NFKC", str(name or "")).strip()
    text = _SPACE_RE.sub(" ", text)
    text = _HONORIFIC_RE.sub("", text).strip()
    return to_simplified(text)


def name_variants(name: str) -> set[str]:
    """返回 SQL 精确匹配的表层写法集合

    Args:
        name: 文本结果

    Returns:
        处理结果
    """
    raw = str(name or "").strip()
    base = normalize_entity_name(raw)
    if not base:
        return set()
    variants = {raw, base, to_simplified(raw), to_traditional(raw)}
    # 将去敬称后的写法纳入匹配集合
    variants.add(_HONORIFIC_RE.sub("", raw).strip())
    variants.add(to_simplified(_HONORIFIC_RE.sub("", raw).strip()))
    return {value for value in variants if value}


class EntityResolver:
    """按别名表解析规范名"""

    def __init__(self, alias_map: dict[str, str] | None = None):
        """初始化信息"""
        self._alias: dict[str, str] = {}
        # 规范化别名到规范化规范名的映射
        self._display: dict[str, str] = {}
        for alias, canonical in (alias_map or {}).items():
            alias_base = normalize_entity_name(alias)
            canonical_base = normalize_entity_name(canonical)
            if not alias_base or not canonical_base or alias_base == canonical_base:
                continue
            self._alias[alias_base] = canonical_base
            self._display[canonical_base] = str(canonical).strip()

    def canonical(self, name: str) -> str:
        """沿别名链解析规范名

        Args:
            name: 文本结果

        Returns:
            文本结果
        """
        base = normalize_entity_name(name)
        if not base:
            return str(name or "").strip()
        seen: set[str] = set()
        while base in self._alias and base not in seen:
            seen.add(base)
            base = self._alias[base]
        return base

    def display(self, name: str) -> str:
        """取节点展示名

        Args:
            name: 文本结果

        Returns:
            文本结果
        """
        canonical = self.canonical(name)
        return self._display.get(canonical, canonical)

    def variants(self, name: str) -> set[str]:
        """返回实体在 SQL 中的全部可能写法

        Args:
            name: 文本结果

        Returns:
            处理结果
        """
        canonical = self.canonical(name)
        surfaces = set(name_variants(name)) | set(name_variants(canonical))
        for alias_base in self._alias:
            # 别名可成链，需比较链末的规范名
            if self.canonical(alias_base) == canonical:
                surfaces |= name_variants(alias_base)
        return surfaces

    def aliases_of(self, name: str) -> list[str]:
        """返回以该名字为规范名的全部别名

        Args:
            name: 文本结果

        Returns:
            处理结果
        """
        canonical = self.canonical(name)
        out = [alias for alias in self._alias if self.canonical(alias) == canonical]
        out.sort()
        return out
