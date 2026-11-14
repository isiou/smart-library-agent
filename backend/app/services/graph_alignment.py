"""实体对齐：把三元组里的字符串名字映射到统一的规范名。"""

from __future__ import annotations

import re
import unicodedata


# 常用简繁对照，只收语料里真实出现的字形，目标是同一实体不裂成两个节点。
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
# 修正多对一反向映射的高频字形（台→臺、钟→鍾），只覆盖实体名常用字。
_SIMP_TO_TRAD.update({"台": "臺", "钟": "鍾"})

TRAD_TO_SIMP_TABLE = str.maketrans(_TRAD_TO_SIMP)
SIMP_TO_TRAD_TABLE = str.maketrans(_SIMP_TO_TRAD)

# 收纳模型常写的类型别名，避免机构节点被降级成 concept。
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
    """把模型给的实体类型收窄到图谱支持的七类。"""
    key = str(value or "").strip().lower()
    kind = _KIND_ALIASES.get(key, key)
    return kind if kind in _ALLOWED_KINDS else default


# 末尾敬称不参与实体身份，只去后缀、不动中间的词。
_HONORIFIC_RE = re.compile(r"\s*(先生|女士|教授|博士|老师|馆长|院士|同志)$")

# 全角/半角统一后，名字内部的多余空白都要折叠。
_SPACE_RE = re.compile(r"\s+")


def to_simplified(text: str) -> str:
    """按内置字表转简体。"""
    return (text or "").translate(TRAD_TO_SIMP_TABLE)


def to_traditional(text: str) -> str:
    """按内置字表转繁体。"""
    return (text or "").translate(SIMP_TO_TRAD_TABLE)


def normalize_entity_name(name: str) -> str:
    """机械归一化：NFKC、空白折叠、去末尾敬称、转简体，不做大小写折叠。"""
    text = unicodedata.normalize("NFKC", str(name or "")).strip()
    text = _SPACE_RE.sub(" ", text)
    text = _HONORIFIC_RE.sub("", text).strip()
    return to_simplified(text)


def name_variants(name: str) -> set[str]:
    """返回 SQL 精确匹配用的表层写法集合：原始、归一化与简繁互换写法。"""
    raw = str(name or "").strip()
    base = normalize_entity_name(raw)
    if not base:
        return set()
    variants = {raw, base, to_simplified(raw), to_traditional(raw)}
    # 去掉敬称后的写法也要进集合：库里存的是「陈嘉庚先生」而用户输入「陈嘉庚」。
    variants.add(_HONORIFIC_RE.sub("", raw).strip())
    variants.add(to_simplified(_HONORIFIC_RE.sub("", raw).strip()))
    return {value for value in variants if value}


class EntityResolver:
    """按别名表把名字解析成规范名。"""

    def __init__(self, alias_map: dict[str, str] | None = None):
        self._alias: dict[str, str] = {}
        # 规范化后的别名 → 规范化后的规范名。保留原始写法用于展示。
        self._display: dict[str, str] = {}
        for alias, canonical in (alias_map or {}).items():
            alias_base = normalize_entity_name(alias)
            canonical_base = normalize_entity_name(canonical)
            if not alias_base or not canonical_base or alias_base == canonical_base:
                continue
            self._alias[alias_base] = canonical_base
            self._display[canonical_base] = str(canonical).strip()

    def canonical(self, name: str) -> str:
        """沿别名链解析出规范名。"""
        base = normalize_entity_name(name)
        if not base:
            return str(name or "").strip()
        seen: set[str] = set()
        while base in self._alias and base not in seen:
            seen.add(base)
            base = self._alias[base]
        return base

    def display(self, name: str) -> str:
        """节点展示名：规范名的原始写法（若有），否则归一化写法。"""
        canonical = self.canonical(name)
        return self._display.get(canonical, canonical)

    def variants(self, name: str) -> set[str]:
        """返回某实体在 SQL 里可能出现的全部写法，含简繁互换、敬称与别名链。"""
        canonical = self.canonical(name)
        surfaces = set(name_variants(name)) | set(name_variants(canonical))
        for alias_base in self._alias:
            # 别名可成链，需比较链末的规范名而不是直接目标。
            if self.canonical(alias_base) == canonical:
                surfaces |= name_variants(alias_base)
        return surfaces

    def aliases_of(self, name: str) -> list[str]:
        """返回以该名字为规范名的全部别名，按字典序排列。"""
        canonical = self.canonical(name)
        out = [alias for alias in self._alias if self.canonical(alias) == canonical]
        out.sort()
        return out
