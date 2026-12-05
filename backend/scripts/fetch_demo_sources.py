"""从 Wikidata 抓取真实闽南语料，缓存为本地 fixture 供离线播种"""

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

# 按名称解析的种子实体 QID
SEED_ENTITIES: dict[str, list[str]] = {
    "cities": ["厦门", "泉州", "漳州", "闽南"],
    # 学院线实体集合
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
    # 校验种子实体不跨组重复
    "places": ["鼓浪屿", "开元寺", "清源山", "东山岛", "云水谣"],
    "people": ["郑成功", "陈嘉庚", "林语堂", "李光前", "黄奕住", "辜鸿铭", "林巧稚"],
}


def _get(url: str, params: dict | None = None, timeout: int = 30) -> bytes:
    """带 `USER_AGENT` 发一次 GET 并返回原始响应体"""
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def search_entity(name: str, lang: str = "zh") -> dict | None:
    """按名称查一个 Wikidata 实体；查不到返回 None，不猜 QID

    Args:
        name: 文本结果
        lang: 文本结果

    Returns:
        处理结果
    """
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
    """跑一条 SPARQL，返回绑定列表。失败时抛异常而不是静默返回空

    Args:
        query: 文本结果

    Returns:
        处理结果
    """
    url = f"{WD_SPARQL}?{urllib.parse.urlencode({'query': query, 'format': 'json'})}"
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/sparql-results+json"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        payload = json.loads(response.read())
    return payload.get("results", {}).get("bindings", [])


def fetch_related(qids: list[str], limit: int = 40) -> list[dict]:
    """按 `P131` 向下展开一层，取所辖地点与建筑

    Args:
        qids: 参数值
        limit: 整数结果

    Returns:
        处理结果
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
    """取每个实体的 `P131`（位于）与 `P31`（性质）关系

    Args:
        qids: 参数值

    Returns:
        处理结果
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
    """抓取实体、地点与关系并写入 fixture 文件

    Args:
        out_path: 参数值

    Returns:
        整数结果
    """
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

    # 闽南三市的下级地点与建筑
    roots = [e["qid"] for e in fixture["groups"].get("cities", []) if e.get("qid")]
    if roots:
        print(f"[related] 以 {len(roots)} 个闽南城市为根展开下级地点…")
        # 排除跨组重复的实体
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

    # 实体关系查询：P131 与 P31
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
    """解析参数并执行抓取

    Returns:
        整数结果
    """
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="从 Wikidata 抓取闽南演示语料并缓存到本地")
    parser.add_argument(
        "--out",
        default=str(pathlib.Path(__file__).resolve().parent.parent / "data" / "seed" / "demo_sources.json"),
        help="输出路径（默认 backend/data/seed/demo_sources.json）",
    )
    args = parser.parse_args()
    return build(pathlib.Path(args.out))


if __name__ == "__main__":
    raise SystemExit(main())
