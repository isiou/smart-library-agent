"""Fetch real 闽南 source material from Wikidata and cache it as a local fixture.

## 为什么要有这一步

`seed_demo.py` 需要一批**真实的**闽南地方文献与语言文化资料 —— 编造出来的条目
在演示里经不起追问。Wikidata 是 CC0（可商用、可再分发），是少数几个既真实
又能在许可上放心用的来源。

抓取与播种**分成两个脚本**是刻意的：
  - 这一步需要联网，可能因网络或许可变化而失败
  - `seed_demo.py` 只读本地 fixture，因此**离线可复现**，CI 里也能跑

## 为什么不硬编码 QID

手写 `wd:Q68744` 这种编号看起来利落，但**写错时 SPARQL 不会报错，只会返回空**，
于是你会得到一份空 fixture 而毫无察觉。这里一律先用 `wbsearchentities` 按名称
查实体，查不到就**明确报错退出**，而不是产出一份空文件。

用法：
    .venv/Scripts/python.exe scripts/fetch_demo_sources.py
    .venv/Scripts/python.exe scripts/fetch_demo_sources.py --out data/demo_sources.json
"""

from __future__ import annotations

import argparse
import json
import logging
import pathlib
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


logger = logging.getLogger("fetch_demo_sources")

USER_AGENT = (
    "ai-library-ollama-demo-seeder/1.0 "
    "(https://github.com/local/ai-library-ollama; educational demo data; contact: local)"
)
WD_API = "https://www.wikidata.org/w/api.php"
WD_SPARQL = "https://query.wikidata.org/sparql"

# 这些是「种子实体」：先按名字查到 QID，再用它们做 SPARQL 的锚点。
SEED_ENTITIES: dict[str, list[str]] = {
    "cities": ["厦门", "泉州", "漳州", "闽南"],
    # 「厦门大学嘉庚学院」这条线：学院本体 + 它所属的厦大体系 + 校主创办的集美学校。
    # 加了这一组，图谱里就能从学院走到厦大、再走到陈嘉庚与集美。
    "institutions": [
        "厦门大学嘉庚学院",
        "厦门大学",
        "厦门大学漳州校区",
        "集美学校",
        "集美学村",
    ],
    "language_culture": [
        "闽南语",
        "南音",
        "梨园戏",
        "高甲戏",
        "歌仔戏",
        "泉州提线木偶戏",
        "妈祖",
        "送王船",
        "闽南红砖建筑",
        "福建土楼",
    ],
    # 厦门大学与集美学村已移到 institutions 组 —— 同一个实体出现在两组会产生
    # 重复的 qid，写库时会互相覆盖（同一个 source_url 认作同一条）。
    # `test_qids_are_unique` 会拦下这种重复。
    "places": ["鼓浪屿", "开元寺", "清源山", "东山岛", "云水谣"],
    "people": ["郑成功", "陈嘉庚", "林语堂", "李光前", "黄奕住", "辜鸿铭", "林巧稚"],
}


def _get(url: str, params: dict | None = None, timeout: int = 30) -> bytes:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def search_entity(name: str, lang: str = "zh") -> dict | None:
    """按名称查一个 Wikidata 实体；查不到返回 None（**不猜 QID**）。"""
    try:
        raw = _get(
            WD_API,
            {
                "action": "wbsearchentities",
                "search": name,
                "language": lang,
                "uselang": lang,
                "format": "json",
                "limit": 1,
                "type": "item",
            },
        )
    except (urllib.error.URLError, TimeoutError) as exc:
        logger.warning("搜索 %r 失败：%s", name, exc)
        return None

    hits = json.loads(raw).get("search") or []
    if not hits:
        return None
    hit = hits[0]
    return {
        "qid": hit.get("id"),
        "label": hit.get("label") or name,
        "description": hit.get("description") or "",
        "matched_query": name,
    }


def sparql(query: str) -> list[dict]:
    """跑一条 SPARQL，返回绑定列表。失败时抛异常而不是静默返回空。"""
    url = f"{WD_SPARQL}?{urllib.parse.urlencode({'query': query, 'format': 'json'})}"
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/sparql-results+json"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        payload = json.loads(response.read())
    return payload.get("results", {}).get("bindings", [])


def fetch_related(qids: list[str], limit: int = 40) -> list[dict]:
    """取这些实体所辖/所属的地点与建筑 —— 这是「闽南地方文献」的骨架。

    用 `P131`（所在行政实体）向下展开一层，再取这些实体的实例类型。
    """
    if not qids:
        return []
    values = " ".join(f"wd:{qid}" for qid in qids)
    query = f"""
SELECT DISTINCT ?item ?itemLabel ?itemDescription ?typeLabel WHERE {{
  VALUES ?root {{ {values} }}
  {{ ?item wdt:P131 ?root . }} UNION {{ ?item wdt:P131 ?mid . ?mid wdt:P131 ?root . }}
  ?item wdt:P31 ?type .
  FILTER NOT EXISTS {{ ?item wdt:P31 wd:Q4167410 }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "zh,en". }}
}}
LIMIT {limit}
"""
    rows = sparql(query)
    out = []
    seen = set()
    for row in rows:
        qid = row.get("item", {}).get("value", "").rsplit("/", 1)[-1]
        if not qid or qid in seen:
            continue
        seen.add(qid)
        out.append(
            {
                "qid": qid,
                "label": row.get("itemLabel", {}).get("value", ""),
                "description": row.get("itemDescription", {}).get("value", ""),
                "type": row.get("typeLabel", {}).get("value", ""),
            }
        )
    return out


def fetch_relations(qids: list[str]) -> dict[str, dict]:
    """取每个实体的 `P131`（所在行政实体）与 `P31`（性质）—— 用来生成**真实**的关系。

    没有这一步，知识图谱里的中文部分就只能靠编造「A 位于 B」这类断言。
    而 `P131` 在 Wikidata 里就是「位于」，取回来的是数据里真实存在的关系。
    """
    if not qids:
        return {}
    values = " ".join(f"wd:{qid}" for qid in qids)
    query = f"""
SELECT ?item ?parentLabel ?typeLabel WHERE {{
  VALUES ?item {{ {values} }}
  OPTIONAL {{ ?item wdt:P131 ?parent . }}
  OPTIONAL {{ ?item wdt:P31 ?type . }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "zh,en". }}
}}
"""
    out: dict[str, dict] = {}
    for row in sparql(query):
        qid = row.get("item", {}).get("value", "").rsplit("/", 1)[-1]
        if not qid:
            continue
        entry = out.setdefault(qid, {"parents": [], "types": []})
        parent = row.get("parentLabel", {}).get("value")
        if parent and parent not in entry["parents"]:
            entry["parents"].append(parent)
        type_label = row.get("typeLabel", {}).get("value")
        if type_label and type_label not in entry["types"]:
            entry["types"].append(type_label)
    return out


def build(out_path: pathlib.Path) -> int:
    fixture: dict = {
        "source": "Wikidata",
        "license": "CC0-1.0",
        "license_url": "https://www.wikidata.org/wiki/Wikidata:Copyright",
        "note": "由 scripts/fetch_demo_sources.py 抓取；seed_demo.py 只读这份缓存，不再联网。",
        "groups": {},
    }

    total = 0
    for group, names in SEED_ENTITIES.items():
        print(f"[{group}] 查询 {len(names)} 个实体…")
        resolved = []
        for name in names:
            hit = search_entity(name)
            if hit is None:
                print(f"    ** 查不到 {name!r} —— 跳过（不猜 QID）")
                continue
            resolved.append(hit)
            print(f"    {name} -> {hit['qid']}  {hit['label']}")
            time.sleep(0.2)  # 对公共 API 客气一点
        fixture["groups"][group] = resolved
        total += len(resolved)

    if total == 0:
        print("** 一个实体都没查到 —— 不写文件，避免留下一份空 fixture", file=sys.stderr)
        return 1

    # 以闽南三市为根，展开一层下级地点/建筑
    roots = [e["qid"] for e in fixture["groups"].get("cities", []) if e.get("qid")]
    if roots:
        print(f"[related] 以 {len(roots)} 个闽南城市为根展开下级地点…")
        # **排除已经显式列出的实体。**
        # 自动展开是「厦门市下辖的一切」，其中必然包含我手工放进 institutions 的
        # 厦门大学、集美学村。同一个 qid 出现在两组里会生成两条 source_url 相同的行，
        # 写库时后写的覆盖先写的 —— 数据不会错，但条目归属会变得不确定。
        # `test_qids_are_unique` 把这条约束锁住。
        listed = {
            e["qid"]
            for group, items in fixture["groups"].items()
            if group != "related_places"
            for e in items
            if e.get("qid")
        }
        try:
            related = [e for e in fetch_related(roots, limit=60) if e["qid"] not in listed]
            fixture["groups"]["related_places"] = related
            print(f"    得到 {len(related)} 条（已排除显式列出的 {len(listed)} 个实体）")
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            print(f"    ** 展开失败：{exc}")
            fixture["groups"]["related_places"] = []

    # 取每个实体的真实关系（P131 位于 / P31 性质），供 seed_demo 生成三元组
    all_qids = sorted({e["qid"] for items in fixture["groups"].values() for e in items if e.get("qid")})
    if all_qids:
        print(f"[relations] 取 {len(all_qids)} 个实体的 P131/P31…")
        try:
            fixture["relations"] = fetch_relations(all_qids)
            have_parent = sum(1 for v in fixture["relations"].values() if v["parents"])
            print(f"    得到 {len(fixture['relations'])} 个实体，其中 {have_parent} 个有『位于』关系")
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            print(f"    ** 关系抓取失败：{exc}")
            fixture["relations"] = {}

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="") as fh:
        json.dump(fixture, fh, ensure_ascii=False, indent=2)
        fh.write("\n")

    print()
    print(f"已写入 {out_path}（{out_path.stat().st_size:,} 字节）")
    for group, items in fixture["groups"].items():
        print(f"    {group:<18} {len(items)} 条")
    return 0


def main() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="从 Wikidata 抓取闽南演示语料并缓存到本地")
    parser.add_argument(
        "--out",
        default=str(pathlib.Path(__file__).resolve().parent.parent / "data" / "demo_sources.json"),
        help="输出路径（默认 backend/data/demo_sources.json）",
    )
    args = parser.parse_args()
    return build(pathlib.Path(args.out))


if __name__ == "__main__":
    raise SystemExit(main())
