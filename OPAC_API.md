# 厦门大学嘉庚学院图书馆 OPAC 接口文档

本文记录 `http://catalog.xujc.com/opac/` 的真实请求格式与返回结构，面向需要把 OPAC 接入本项目
`BOOK_DATA_SOURCE=online`、独立脚本或管理工具的开发者。它是根据前端脚本和真实请求整理的
**非官方文档**，不是汇文软件或图书馆发布的接口契约。

> 测试日期：2026-10-25（北京时间）
> 测试对象：汇文 OPAC v5.7.0.240828，页面入口
> `http://catalog.xujc.com/opac/search_adv.php#/index` 与 `#/result`
> 测试方式：通过真实 HTTP 请求执行检索、筛选、排序、分页、详情与馆藏查询。
> 文中的命中数、分面计数是测试时快照，馆藏变化后会不同。

## 1. 结论摘要

1. **核心检索只有一个 JSON 接口**：
   `POST /opac/ajax_search_adv.php`。简单检索、高级检索、结果页二次检索都复用它。
2. **它不是标准的公开 REST API**。响应头的 `Content-Type` 是 `text/html`，但响应体是 JSON；
   应用层错误也返回 HTTP 200，需要读 `err` 字段。
3. **没有 CORS**，HTTPS 在当前网络 20 秒超时、未验证。浏览器跨域直接调用会被拦截，
   应由后端代理。
4. **检索必须至少有一个非空检索词**。`searchWords: []` 会返回 200 空响应体，
   不能靠筛选条件浏览全部馆藏。
5. **详情与馆藏分成两个接口**：
   - `GET /opac/ajax_item.php?marc_no=...`：馆藏复本 HTML 表格，最适合查馆藏地与状态；
   - `GET /opac/item.php?marc_no=...`：完整书目页 HTML，字段更多，但需要解析 HTML。
6. **几个必须注意的检索语义**：
   - 多个关键词按空格拆词并 AND；引号不是短语语法。
   - 索书号字段（`08`）区分大小写，调用前要转大写；分类号（`07`）不区分。
   - 分面筛选的多个值是 **AND**，不是 OR；馆藏地多选要用 `unionFilters`。
   - 分面值必须原样使用，出版社分面的 `code` 可能带尾部空格，去掉后结果为 0。
   - 双字段的 `fieldConj` 要放在**第二个字段**（或两个字段都放）；只放第一个字段会被忽略。
     三个及以上字段的 AND/OR 组合结果不稳定，建议拆成多次查询后在应用层合并。
7. **不要依赖以下接口获取有效数据**：
   `ajax_search_spec.php` 与 `ajax_search_ebook.php` 本次测试均为 0 条；
   `ajax_douban.php` 只返回空简介与占位图；`ajax_adv_lend_avl.php`、`ajax_douban_image.php`、
   `ajax_hist.php` 直接 404。
8. 本项目 `backend/app/services/catalog_service.py` 已经在用正确的两个核心接口。
   历史审查中提到的硬编码年份、索书号未转大写、把文献类型当同类书关键词等问题已修复或
   不再适用于当前实现；在线适配层的当前边界与端点见第 8 节。

## 2. 快速开始

### 2.1 一次完整检索

```http
POST /opac/ajax_search_adv.php HTTP/1.1
Host: catalog.xujc.com
Content-Type: application/json

{
  "searchWords": [
    {
      "fieldList": [
        { "fieldCode": "any", "fieldValue": "人工智能" }
      ]
    }
  ],
  "filters": [],
  "unionFilters": [],
  "limiter": [],
  "sortField": "relevance",
  "sortType": "desc",
  "pageSize": 20,
  "pageCount": 1,
  "locale": "zh_CN",
  "first": true
}
```

响应（节选）：

```json
{
  "total": 8455,
  "cost": 0.057,
  "content": [
    {
      "author": "人工智能教材编写组编",
      "callNo": "TP18/1574",
      "docTypeName": "中文图书",
      "isbn": "978-7-118-13847-4",
      "marcRecNo": "0004661997",
      "num": 1,
      "pubYear": "2025",
      "publisher": "国防工业出版社",
      "sourceMarcRecNo": "0004661997",
      "title": "人工智能应用基础"
    }
  ],
  "facetsList": [
    {
      "id": "subjectFacet",
      "label": "主题词",
      "facetList": [
        { "code": "人工智能", "count": 3802, "name": "人工智能" },
        {
          "code": "ren gong zhi neng",
          "count": 3647,
          "name": "ren gong zhi neng"
        }
      ]
    }
  ],
  "filters": []
}
```

### 2.2 查询馆藏

```http
GET /opac/ajax_item.php?marc_no=0004661997 HTTP/1.1
Host: catalog.xujc.com
```

返回 HTML 片段，每行是一个复本：

```html
<table width="100%" border="0" align="center" cellpadding="5" cellspacing="0" id="item">
  <tr align="left" class="greytext1">
    <td>索书号</td><td>条码号</td><td>年卷期</td><td>馆藏地</td><td>书刊状态</td>
  </tr>
  <tr align="left" class="whitetext">
    <td width="10%">TP18/1574</td>
    <td width="15%">JG00620015</td>
    <td width="15%">&nbsp;</td>
    <td width="25%" title="嘉庚中文书库"><img src="../tpl/images/place_marker.gif" />嘉庚中文书库</span> 四楼嘉庚新书50架</td>
    <td width="25%"><font color=green>可借</font></td>
  </tr>
</table>
```

### 2.3 Python 调用示例

项目依赖中已有 `httpx`：

```python
import httpx

BASE = "http://catalog.xujc.com/opac"
SEARCH = f"{BASE}/ajax_search_adv.php"

body = {
    "searchWords": [
        {"fieldList": [{"fieldCode": "any", "fieldValue": "人工智能"}]}
    ],
    "filters": [],
    "unionFilters": [],
    "limiter": [],
    "sortField": "relevance",
    "sortType": "desc",
    "pageSize": 20,
    "pageCount": 1,
    "locale": "zh_CN",
    "first": True,
}

with httpx.Client(timeout=15.0) as client:
    resp = client.post(SEARCH, json=body)
    resp.raise_for_status()
    data = resp.json()
    if data.get("err"):
        raise RuntimeError(data.get("errMsg"))
    for item in data.get("content", []):
        print(item["num"], item["marcRecNo"], item["title"])

    holdings = client.get(
        f"{BASE}/ajax_item.php",
        params={"marc_no": data["content"][0]["marcRecNo"]},
    )
    print(holdings.text)
```

## 3. 通用约定

### 3.1 站点与传输

| 项目        | 实测结果                                                  |
| ----------- | --------------------------------------------------------- |
| 站点根地址  | `http://catalog.xujc.com`                                 |
| OPAC 根路径 | `/opac/`                                                  |
| 协议        | 本次测试使用 HTTP；HTTPS 在当前网络 20 秒超时，未确认可用 |
| 字符集      | UTF-8（页面与响应均为 UTF-8）                             |
| 认证        | 匿名检索不需要登录                                        |
| Cookie      | 响应会下发 `PHPSESSID`，但匿名检索不要求携带              |
| CORS        | 未返回 `Access-Control-Allow-Origin`                      |
| 页面框架    | AngularJS 1.2 + jQuery；接口地址写在前端脚本里            |
| 版本标识    | 页脚 `OPAC v5.7.0.240828`                                 |

### 3.2 请求头

检索接口对以下请求头都不强制：

- `X-Requested-With: XMLHttpRequest`：不带也能正常检索；
- `Referer`：不带也能正常检索；
- `Cookie`：不带也能正常检索；
- `Content-Type`：服务端按原始请求体解析 JSON，带 `application/json` 最稳妥。

响应头示例：

```http
content-type: text/html; charset=UTF-8
cache-control: no-store, no-cache, must-revalidate
pragma: no-cache
x-frame-options: SAMEORIGIN
x-content-type-options: nosniff
set-cookie: PHPSESSID=...
```

注意：

- JSON 响应的 `Content-Type` 是 `text/html`，不能用响应头判断响应体类型；
- 没有 CORS 头，前端跨域请求无法直接读取结果；
- 动态接口普遍是 `no-store`，不要依赖中间层缓存。

### 3.3 接口总览

| 接口                                | 方法 | 返回    | 用途                                   | 状态                |
| ----------------------------------- | ---- | ------- | -------------------------------------- | ------------------- |
| `/opac/ajax_adv_info.php`           | GET  | JSON    | 检索字段、排序、馆藏地、文献类型等配置 | 已实测              |
| `/opac/ajax_search_adv.php`         | POST | JSON    | 检索、分页、筛选、排序                 | 已实测              |
| `/opac/item.php`                    | GET  | HTML    | 完整书目详情 + 馆藏表                  | 已实测              |
| `/opac/ajax_item.php`               | GET  | HTML    | 馆藏复本表                             | 已实测              |
| `/opac/ajax_isbn_marc_no.php`       | GET  | JSON    | 封面地址 + 复本/可借数量摘要           | 已实测              |
| `/opac/show_format_marc.php`        | GET  | HTML    | MARC 机读格式                          | 已实测              |
| `/opac/ajax_lend_trend.php`         | GET  | JSON    | 逐年借阅趋势                           | 已实测              |
| `/opac/ajax_lend_related.php`       | GET  | HTML    | 相关借阅                               | 已实测              |
| `/opac/ajax_shelf_related.php`      | GET  | HTML    | 相关收藏                               | 已实测              |
| `/opac/ajax_review_list.php`        | GET  | HTML    | 图书评论                               | 已实测              |
| `/opac/ajax_curriculum_list.php`    | GET  | HTML    | 参考书架/课程关联                      | 已实测              |
| `/opac/ajax_same_author.php`        | GET  | HTML    | 同作者图书                             | 已实测              |
| `/opac/ajax_likehood_book.php`      | GET  | HTML    | 相似图书                               | 已实测              |
| `/opac/ajax_search_spec.php`        | POST | JSON    | 责任者规范库                           | 可达，本次测试 0 条 |
| `/opac/ajax_search_ebook.php`       | POST | JSON    | 电子书检索                             | 可达，本次测试 0 条 |
| `/opac/ajax_adv_jump.php`           | GET  | 302     | 关键词深链跳转                         | 已实测              |
| `/opac/ajax_topten_adv.php`         | GET  | HTML    | 首页热门检索词                         | 已实测              |
| `/opac/ajax_top_lend_shelf.php`     | GET  | HTML    | 首页热门借阅                           | 已实测              |
| `/opac/ajax_topkeywords_js_adv.php` | GET  | HTML/JS | 首页热词云数据                         | 已实测              |

## 4. 检索配置接口

### 4.1 `GET /opac/ajax_adv_info.php`

用于获取检索字段、排序方式、馆藏地与分页所需的基础配置。无参数。

响应示例（已按原值整理）：

```json
{
  "docTypeList": [
    { "code": "ALL", "name": "所有书刊" },
    { "code": "01", "name": "中文图书" },
    { "code": "02", "name": "西文图书" },
    { "code": "11", "name": "中文期刊" },
    { "code": "12", "name": "西文期刊" }
  ],
  "langList": [
    { "code": "ALL", "name": "所有语种" },
    { "code": "CHI", "name": "Chinese 中文" },
    { "code": "ENG", "name": "Western 英语" }
  ],
  "locationList": [
    { "code": "00001", "name": "嘉庚中文书库" },
    { "code": "00002", "name": "嘉庚外文书库" },
    { "code": "00011", "name": "保存本二级书库" }
  ],
  "deptList": [{ "code": "00", "name": "总馆" }],
  "deptLocationList": {
    "00": ["00001", "00002", "00011"]
  },
  "sortsList": [
    { "code": "relevance", "name": "相关度" },
    { "code": "cataDate", "name": "入藏日期" },
    { "code": "title", "name": "题名" },
    { "code": "author", "name": "责任者" },
    { "code": "callNo", "name": "索书号" },
    { "code": "publisher", "name": "出版社" },
    { "code": "pubYear", "name": "出版日期" }
  ],
  "sortTypeList": [
    { "code": "desc", "name": "降序排列" },
    { "code": "asc", "name": "升序排列" }
  ],
  "searchFieldsList": [
    { "code": "any", "name": "任意词" },
    { "code": "02", "name": "题名" },
    { "code": "03", "name": "责任者" },
    { "code": "04", "name": "主题词" },
    { "code": "05", "name": "ISBN" },
    { "code": "07", "name": "分类号" },
    { "code": "08", "name": "索书号" },
    { "code": "09", "name": "出版社" },
    { "code": "10", "name": "丛书名" }
  ],
  "limitersList": [
    {
      "type": "ymrange",
      "id": "DT",
      "label": "出版年",
      "start": "1900",
      "end": "2026"
    }
  ],
  "spec_lib": "1",
  "ebook_lib": "1",
  "need_translate": "0",
  "locale": "zh_CN"
}
```

使用注意：

- `locationList` 只有 3 个馆藏地，但实际检索结果的分面里出现过 `00004`（嘉庚光盘库）
  和 `00007`（嘉庚教师资料库）。做筛选 UI 时应以 `facetsList[].facetList` 为准，
  不要只依赖这个配置列表。
- `limitersList[0].end` 是 `2026`，会随年份过时；需要开放上限时应取当前年份。
- `spec_lib`、`ebook_lib` 只表示页面是否显示对应模块，不代表一定有数据。
- 该接口的 `Content-Type` 同样是 `text/html`，需要按 JSON 解析。

## 5. 检索接口

### 5.1 请求

```http
POST /opac/ajax_search_adv.php
Content-Type: application/json
```

请求体字段：

| 字段           | 类型   | 必填 | 说明                                             |
| -------------- | ------ | ---- | ------------------------------------------------ |
| `searchWords`  | array  | 是   | 检索词组。至少一个，且至少一个 `fieldValue` 非空 |
| `filters`      | array  | 是   | 分面 AND 筛选，元素为 `{fieldName, values}`      |
| `unionFilters` | array  | 否   | 分面 OR 筛选，目前确认 `locationUnionFacet` 可用 |
| `limiter`      | array  | 否   | 限定条件，目前确认 `DT:起始年/结束年`            |
| `sortField`    | string | 否   | 排序字段，默认 `relevance`                       |
| `sortType`     | string | 否   | `asc` / `desc`，默认 `desc`                      |
| `pageSize`     | int    | 否   | 每页数量，默认 20；实测 1–1000 可用              |
| `pageCount`    | int    | 否   | 页码，从 1 开始                                  |
| `locale`       | string | 否   | `zh_CN` / `en_US`；检索结果未受其影响            |
| `first`        | bool   | 否   | 页面首次检索标记；省略不影响结果                 |

`filters` 必须是数组。缺失/`null`/字符串会返回应用层错误；即使没有筛选，也建议传 `[]`。

### 5.2 `searchWords` 与字段码

`searchWords` 的元素结构：

```json
{
  "fieldList": [{ "fieldCode": "02", "fieldValue": "人工智能", "fieldConj": "AND" }]
}
```

已确认的字段码：

| `fieldCode`      | 含义   | 说明                           |
| ---------------- | ------ | ------------------------------ |
| `any` 或空字符串 | 任意词 | 空字符串与 `any` 实测等价      |
| `02`             | 题名   | 支持题名片段                   |
| `03`             | 责任者 | 作者、编者、团体责任者         |
| `04`             | 主题词 | 主题标目                       |
| `05`             | ISBN   | 带不带连字符均可命中同一条记录 |
| `07`             | 分类号 | 中图法分类号；大小写不敏感     |
| `08`             | 索书号 | **大小写敏感**，调用前转大写   |
| `09`             | 出版社 | 出版社名称                     |
| `10`             | 丛书名 | 丛书/系列名                    |

检索值规则：

- 前后空格会被忽略；
- 多个词用空格分隔，服务端按 AND 处理，不是整串短语；
- 引号不是短语语法：`"人工智能 应用"` 与 `人工智能 应用` 命中数相同；
- `07` 分类号 `tp18` 与 `TP18` 都是 2664 条；
- `08` 索书号 `tp18/1574` 为 0 条，`TP18/1574` 为 1 条；
- `05` ISBN `978-7-118-13847-4` 与 `9787118138474` 都是同一条记录；
- 未知字段码（如 `99`）返回 0 条，不报错；
- 不要传 `null` 作为 `fieldValue`，实测会按字符串处理并产生不可预期结果。

### 5.3 多字段、AND 与 OR

默认同一组内的多个字段是 AND，多个 `searchWords` 组之间也是 AND。

`fieldConj` 的实测行为使用两组词：

- A 组：题名 `人工智能`（2838 条）与责任者 `焦李成`（27 条），交集 21 条；
- B 组：题名 `数学`（3664 条）与责任者 `焦李成`（27 条），无交集。

| 请求形态                        | 命中数 | 解释                   |
| ------------------------------- | ------ | ---------------------- |
| A 组，两个字段都 `AND`          | 21     | 交集                   |
| A 组，两个字段都 `OR`           | 2844   | 并集（2838 + 27 − 21） |
| A 组，只在第一个字段写 `OR`     | 21     | 被当作 AND             |
| B 组，只在第二个字段写 `OR`     | 3691   | 并集（3664 + 27）      |
| A 组，拆成两个 `searchWords` 组 | 21     | 组间 AND               |

结论：

1. `fieldConj` 只写第一个字段会被忽略。
2. 对两个字段，应把运算符写在第二个字段上，或两个字段都写。
3. 三个及以上字段的混合 AND/OR 结果无法用简单的左到右布尔组合解释。实测例如
   `[题名 数学, 责任者 焦李成 OR, 题名 人工智能]` 为 45 条，
   `[题名 数学, 题名 人工智能, 题名 计算机 OR]` 为 7387 条。
   生产代码不要依赖三条以上字段的组合语义，建议拆成多次单字段查询后在应用层合并、去重。

网页高级检索的行为：每行（除第一行）有一个 AND/OR 开关；前端在构造请求时会把后一行的
运算符复制到第一行。因此网页双字段 OR 能生效，但 API 调用方不要模仿“只写第一行”的写法。

### 5.4 分面筛选 `filters`

```json
"filters": [
  { "fieldName": "subjectFacet", "values": ["人工智能"] },
  { "fieldName": "pubYearFacet", "values": ["2025"] }
]
```

可用分面：

| `fieldName`      | 标签     | `code` 示例               | 说明                    |
| ---------------- | -------- | ------------------------- | ----------------------- |
| `subjectFacet`   | 主题词   | `人工智能`、`机器学习`    | 含拼音形式的主题词      |
| `locationFacet`  | 馆藏地   | `00001`、`00004`、`00007` | 5 位馆藏地代码          |
| `authorFacet`    | 作者     | `焦李成`、`王晓华著`      | 带“著”的变体也会出现    |
| `docTypeFacet`   | 文献类型 | `01`、`02`、`11`、`12`    | 与 `docTypeList` 对应   |
| `clsNoFacet`     | 分类     | `T`、`F`、`G`             | 中图法一级类目          |
| `langFacet`      | 语言     | `CHI`、`ENG`、`MUL`       | 语言代码                |
| `publisherFacet` | 出版社   | `人民邮电出版社 `         | **code 可能带尾部空格** |
| `pubYearFacet`   | 出版年份 | `2025`、`2024`            | 年份字符串              |

实测语义：

- 多个 `filters` 条目之间是 AND；
- 同一 `fieldName` 的多个 `values` 之间也是 AND，不是 OR；
  - `subjectFacet` 同时选 `人工智能` 与 `机器学习` → 33 条（交集）；
  - `locationFacet` 同时选 `00001` 与 `00002` → 0 条（要求同一书目在两个馆藏地都有复本）；
- 除 `unionFilters.locationUnionFacet` 外，本次未发现其它分面的 OR 入口；
  需要主题 OR 时，拆成多次查询后在应用层合并去重；
- 未知分面名不会报错，但会返回 0 条；
- 分面值必须原样使用。`publisherFacet` 的 `code` 是 `"人民邮电出版社 "`（末尾有空格），
  去掉空格后结果为 0；
- 响应里的 `filters` 只回显 `filters`，不回显 `unionFilters` 与 `limiter`；
- 分面计数按当前结果集计算；一条书目有多个馆藏复本时，可能同时出现在多个
  `locationFacet` 值中，所以各值计数之和不一定等于 `total`。

### 5.5 馆藏地 OR 与 `unionFilters`

```json
"unionFilters": [
  { "fieldName": "locationUnionFacet", "values": ["00002", "00004"] }
]
```

- 多个馆藏地是 OR：`00002`（1 条）与 `00004`（2 条）合并后为 3 条；
- 可与 `filters` 混用，二者之间是 AND；
  例如主题 `人工智能` + 馆藏地 `00002/00004` → 1 条；
- 前端高级检索会先根据“校区 + 馆藏地”算出馆藏地集合，再统一放进
  `locationUnionFacet`；`deptUnionFacet` 未单独验证，不建议直接使用。

### 5.6 出版年 `limiter`

```json
"limiter": ["DT:2020/2025"]
```

- 格式固定为 `DT:起始年/结束年`；`DT` 是出版年；
- 起始年可写 `0` 表示不设下限；结束年可写当前年份表示不设上限；
- `DT:2020/2025` 实测 6577 条；
- `DT:0/2020` 实测 1408 条；
- 非数字如 `DT:abc/xyz` 返回 HTTP 200 + 应用层错误：
  `{"err":true,"errMsg":"检索失败，For input string: \"abc\""}`；
- `limiter` 与 `filters` 是 AND 关系。

### 5.7 排序与分页

排序字段来自 `sortsList`：

| `sortField` | 含义     | 实测说明                                    |
| ----------- | -------- | ------------------------------------------- |
| `relevance` | 相关度   | 默认；相同分数时顺序可能变化                |
| `cataDate`  | 入藏日期 | 测试中最新入藏的记录排在前面                |
| `title`     | 题名     | 字典序；数字开头的题名会排在中文前          |
| `author`    | 责任者   | 字符串排序                                  |
| `callNo`    | 索书号   | 空索书号可能排在最前                        |
| `publisher` | 出版社   | 字符串排序                                  |
| `pubYear`   | 出版日期 | 年份是字符串，`[2017]` 之类格式可能影响顺序 |

- `sortType`：`asc` / `desc`；
- 无二级排序参数；相同排序键的顺序可能变化，分页抓取时建议按 `marcRecNo` 去重；
- 未知 `sortField` / `sortType` 不会报错，会退回某种默认顺序；不要依赖这种兜底；
- `pageSize` 默认为 20；`0` 或负数按 20 处理；实测 `1000` 也能返回 1000 条，
  但单次响应会变得很大，生产建议 ≤ 50；
- `pageCount` 从 1 开始；`0` 或负数按 1 处理；页码字符串 `"2"` 也能被接受；
- 页码超出末页时返回 `total` 不变、`content: []`，分面仍然存在；
- `num` 是全局序号，第 2 页从 21 开始，不是页内序号；
- 没有 `maxPage` / `hasNext` 字段，需要自行按 `total` 与 `pageSize` 计算。

### 5.8 响应结构

顶层字段：

| 字段         | 类型  | 说明                                                                          |
| ------------ | ----- | ----------------------------------------------------------------------------- |
| `total`      | int   | 命中总数                                                                      |
| `cost`       | float | 服务端返回的耗时数值，测试约 0.03–0.07；字段名虽为 cost，但不是金额，按秒理解 |
| `content`    | array | 当前页记录；无结果或超页时为 `[]`                                             |
| `facetsList` | array | 分面列表，固定 8 个                                                           |
| `filters`    | array | 回显本次 `filters`，不含 `unionFilters`、`limiter`                            |

`content` 元素字段：

| 字段              | 类型   | 说明                                                          |
| ----------------- | ------ | ------------------------------------------------------------- |
| `author`          | string | 责任者；可能为空                                              |
| `callNo`          | string | 索书号；可能为空                                              |
| `docTypeName`     | string | 文献类型中文名，如“中文图书”                                  |
| `isbn`            | string | ISBN；可能为空                                                |
| `marcRecNo`       | string | 10 位书目记录号；详情接口的主键；按字符串保存，保留前导零     |
| `num`             | int    | 全局序号，从 1 开始                                           |
| `pubYear`         | string | 出版年；可能为空或带方括号                                    |
| `publisher`       | string | 出版社；可能为空                                              |
| `sourceMarcRecNo` | string | 来源记录号；本次样本中与 `marcRecNo` 相同，但不要假定永远相同 |
| `title`           | string | 题名纯文本，无高亮标签、无封面地址                            |

分面 `facetsList` 的固定顺序与含义：

| 顺序 | `id`             | `label`  | 说明                                 |
| ---- | ---------------- | -------- | ------------------------------------ |
| 1    | `subjectFacet`   | 主题词   | 主题词，含拼音形式                   |
| 2    | `locationFacet`  | 馆藏地   | 5 位代码；可能包含配置列表中没有的值 |
| 3    | `authorFacet`    | 作者     | 可能出现“著”后缀变体                 |
| 4    | `docTypeFacet`   | 文献类型 | `01/02/11/12`                        |
| 5    | `clsNoFacet`     | 分类     | 中图法一级类目                       |
| 6    | `langFacet`      | 语言     | `CHI/ENG/MUL`                        |
| 7    | `publisherFacet` | 出版社   | `code` 可能带尾部空格                |
| 8    | `pubYearFacet`   | 出版年份 | 年份字符串                           |

每个分面元素的 `facetList` 元素为：

```json
{ "code": "人工智能", "count": 3802, "name": "人工智能" }
```

`code` 是筛选时传给 `filters` 的值，`name` 是展示名。两者可能不同，必须以 `code` 为准。

### 5.9 异常与边界

| 输入                          | HTTP | 响应体                                                                              | 处理建议               |
| ----------------------------- | ---- | ----------------------------------------------------------------------------------- | ---------------------- |
| 正常检索                      | 200  | JSON                                                                                | 正常解析               |
| 无命中                        | 200  | JSON，`total: 0`，`content: []`，分面为空列表                                       | 显示空态               |
| 页码超末页                    | 200  | JSON，`total` 正常，`content: []`                                                   | 回到末页或提示         |
| `searchWords: []`             | 200  | **空响应体（0 字节）**                                                              | 先在前端校验，不要请求 |
| 检索值为空字符串              | 200  | **空响应体（0 字节）**                                                              | 先校验非空             |
| 缺少 `searchWords`            | 200  | `{"err":true,"errMsg":"检索失败，JSONObject[\"searchWords\"] is not a JSONArray."}` | 读 `err`               |
| `fieldList` 缺少 `fieldCode`  | 200  | 应用层错误，提示 `fieldCode not found`                                              | 补全字段               |
| `fieldList` 缺少 `fieldValue` | 200  | 应用层错误，提示 `fieldValue not found`                                             | 补全字段               |
| `filters` 为 `null`/字符串    | 200  | 应用层错误，提示 `filters is not a JSONArray`                                       | 始终传数组             |
| `limiter` 年份非法            | 200  | 应用层错误，提示 `For input string`                                                 | 先做数字校验           |
| 未知分面                      | 200  | `total: 0`，分面为空                                                                | 校验分面名             |
| 未知字段码                    | 200  | `total: 0`                                                                          | 校验字段码             |
| 索书号小写                    | 200  | `total: 0`                                                                          | 调用前转大写           |
| GET 请求                      | 200  | 应用层错误（没有请求体）                                                            | 必须用 POST            |
| 非法 JSON                     | 500  | Apache HTML 错误页                                                                  | 记录 500，检查请求体   |

应用层错误统一是：

```json
{ "err": true, "errMsg": "检索失败，..." }
```

注意：它仍然是 HTTP 200，不能只用 `raise_for_status()` 判断成功。

### 5.10 检索测试记录

以下为 2026-10-25 的抽样，便于复核接口行为：

| 用例             | 请求要点                             | 命中数              |
| ---------------- | ------------------------------------ | ------------------- |
| 任意词           | `any=人工智能`                       | 8455                |
| 题名精确短语     | `02=人工智能应用基础`                | 15                  |
| 题名片段         | `02=人工智能`                        | 2838                |
| 责任者           | `03=焦李成`                          | 27                  |
| 主题词           | `04=人工智能`                        | 3868                |
| ISBN 带连字符    | `05=978-7-118-13847-4`               | 1                   |
| ISBN 不带连字符  | `05=9787118138474`                   | 1（同一条）         |
| 分类号小写       | `07=tp18`                            | 2664                |
| 索书号小写       | `08=tp18/1574`                       | 0                   |
| 索书号大写       | `08=TP18/1574`                       | 1                   |
| 出版社带空格     | `09=人民邮电出版社`                  | 9812                |
| 丛书名           | `10=人工智能系列教材`                | 71                  |
| 多词任意词       | `any=人工智能 应用`                  | 4992                |
| 多词题名         | `02=人工智能 应用`                   | 543                 |
| 引号题名         | `02="人工智能 应用"`                 | 543                 |
| 主题筛选         | `subjectFacet=人工智能`              | 3802                |
| 主题双值         | `subjectFacet=人工智能 + 机器学习`   | 33                  |
| 馆藏地双值       | `locationFacet=00001 + 00002`        | 0                   |
| 馆藏地 OR        | `unionFilters=00002 + 00004`         | 3                   |
| 主题 + 馆藏地 OR | `subjectFacet=人工智能` + 上述 OR    | 1                   |
| 出版年限制       | `DT:2020/2025`                       | 6577                |
| 出版年开放下限   | `DT:0/2020`                          | 1408                |
| 第 2 页          | `pageCount=2, pageSize=20`           | 8455，首条 `num=21` |
| 超末页           | `pageCount=9999`                     | 8455，`content=[]`  |
| 双字段 OR        | `人工智能` + `焦李成`，两个字段都 OR | 2844                |
| 双字段 AND       | 同上，两个字段都 AND                 | 21                  |

## 6. 详情与馆藏

### 6.1 `GET /opac/item.php?marc_no={marcRecNo}`

返回完整书目 HTML 页面。核心数据在：

- `<dl class="booklist">` 的 `<dt>` / `<dd>` 对；
- `#item` 馆藏表格；
- `#marc` 的 MARC 状态与浏览次数。

实测字段（以 `0004661997` 为例）：

| 标签         | 值                                     |
| ------------ | -------------------------------------- |
| 题名/责任者  | 人工智能应用基础/人工智能教材编写组编  |
| 出版发行项   | 北京:国防工业出版社,2025               |
| ISBN及定价   | 978-7-118-13847-4/CNY58.00             |
| 载体形态项   | xiii, 229页:图;24cm                    |
| 丛编项       | 人工智能系列教材                       |
| 团体责任者   | 人工智能教材编写组 编                  |
| 学科主题     | 人工智能-教材                          |
| 中图法分类号 | TP18                                   |
| 一般附注     | 新时代通识课教材 学生版                |
| 书目附注     | 有书目                                 |
| 提要文摘附注 | 本书涵盖人工智能的基础理论与核心技术…… |

字段并不固定，缺失的标签不会出现。值中的中文常以 `&#x...;` 数字字符引用形式出现，
解析前要执行 HTML 反转义。

馆藏表在 `#item`，有 6 列：

`索书号 | 条码号 | 年卷期 | 馆藏地 | 书刊状态 | 还书位置`

其中“馆藏地”同时包含馆名与架位（例如“嘉庚中文书库 四楼嘉庚新书50架”）。

页面还提供 MARC 格式、预约申请、委托申请、参考书架、评论、相关借阅、相关收藏、CADAL
电子书、借阅趋势、同作者图书、相似图书等入口；这些入口大多会再请求第 6.5 节的 HTML 片段。

**不存在的记录不会返回 404**。`item.php?marc_no=0000000000` 与不带参数都返回 HTTP 200，
页面里虽然有空的 `dl.booklist` 容器，但没有有效的 `dt` / `dd` 数据，
且 `document.title` 为空。因此不能用 HTTP 状态判断书目是否存在，
必须检查有效字段（题名）是否为空。

注意：“请访问厦门大学图书馆书目检索系统查询”**不是**未找到标记 ——
无复本的有效记录在馆藏表里同样会输出这句话。用它做哨兵会把整类无馆藏书目误判为不存在。

### 6.2 `GET /opac/ajax_item.php?marc_no={marcRecNo}`

返回馆藏复本 HTML 片段，是查馆藏地与状态的首选接口。

- 表格 `table#item`；
- 数据行带 `class="whitetext"`；
- 每行 5 列：索书号、条码号、年卷期、馆藏地、书刊状态；
- 馆藏地单元格的 `title` 属性是馆名，单元格文本还包含架位；
- 状态在 `<font color="green">可借</font>` 之类的标签里；本次样本只观察到“可借”，
  不要把状态写死成枚举，按字符串展示；
- 不存在的 `marc_no` / 缺少参数：HTTP 200，返回只有表头的空表；
- 该接口不返回“还书位置”；需要该字段时用 `item.php`。

解析建议：

1. 选择 `table#item tr.whitetext`；
2. 取 5 个 `td`；
3. 第 4 列的 `title` 属性做馆藏地，第 4 列去掉馆名后的文本做架位；
4. 第 5 列取 `<font>` 文本作为状态；
5. 行数为 0 即“无馆藏记录”，不要当作 404。

### 6.3 `GET /opac/ajax_isbn_marc_no.php?marc_no={marcRecNo}&isbn={isbn}`

返回封面与复本数量摘要。`isbn` 可省略。

```json
{
  "image": "../tpl/images/nobook.jpg",
  "lendAvl": "<b>馆藏复本：</b>2<br><b>可借复本：</b>2"
}
```

- `Content-Type` 仍是 `text/html`；
- `image` 是相对当前接口路径的地址（例如 `../tpl/images/nobook.jpg`）；本次样本均为
  占位图 `nobook.jpg`，不要假定一定有封面；
- `lendAvl` 是可读 HTML，解析数量时按文本提取；渲染前必须做 HTML 清洗；
- 不存在的 `marc_no` 仍返回 200，但数量为 0：
  `馆藏复本：0 / 可借复本：0`；
- 搜索结果页会对每条结果调用一次这个接口，属于 N+1 请求；批量接入时建议按需调用，
  或直接用 `ajax_item.php` 计算复本数。

### 6.4 `GET /opac/show_format_marc.php?marc_no={marcNo}`

返回 MARC 机读格式的 HTML 片段。参数不是搜索结果里的 `marcRecNo`，而是 `item.php`
页面“机读格式(MARC)”链接中的一长串 opaque id。例如：

```html
<a href="show_format_marc.php?marc_no=5534043507665467056653610065056854635339"></a>
```

- 用 opaque id 请求：200，返回 000/001/005/010/100… 等 MARC 字段；
- 直接用 `marcRecNo=0004661997`：仍返回 200，但 MARC 内容为空；
- 一般集成不需要 MARC；优先使用 `item.php` 的结构化字段。

### 6.5 借阅趋势与相关资源

| 接口                             | 关键参数             | 返回      | 说明                               |
| -------------------------------- | -------------------- | --------- | ---------------------------------- |
| `/opac/ajax_lend_trend.php`      | `id={marcRecNo}`     | JSON 数组 | 逐年借阅趋势                       |
| `/opac/lendline.php`             | `id={marcRecNo}`     | HTML      | 趋势图页面，不是 API               |
| `/opac/ajax_lend_related.php`    | `marc_no`, `call_no` | HTML 表格 | 相关借阅                           |
| `/opac/ajax_shelf_related.php`   | `marc_no`, `call_no` | HTML 表格 | 相关收藏，可能“暂无数据”           |
| `/opac/ajax_review_list.php`     | `marc_no`            | HTML      | 评论列表与登录提示                 |
| `/opac/ajax_curriculum_list.php` | `marc_no`            | HTML      | 参考书架/课程关联                  |
| `/opac/ajax_same_author.php`     | `marc_no`            | HTML 表格 | 同作者图书                         |
| `/opac/ajax_likehood_book.php`   | `marc_no`            | HTML      | 相似图书轮播                       |
| `/opac/cadal_book.php`           | `isbn`, `title`      | HTML      | CADAL 电子书链接，外部资源可能失效 |

`ajax_lend_trend.php` 示例：

```json
[
  { "year": 2017, "month": 0, "day": 1, "y": 0 },
  { "year": 2018, "month": 0, "day": 1, "y": 0 },
  { "year": 2019, "month": 0, "day": 1, "y": 0 }
]
```

`month` 从 0 开始；`y` 是该年借阅次数。接口会返回连续年份（包括 0 次）。

### 6.6 已失效或不可用

| 接口                          | 实测                                         | 替代                    |
| ----------------------------- | -------------------------------------------- | ----------------------- |
| `/opac/ajax_adv_lend_avl.php` | 404 `File not found.`                        | `ajax_isbn_marc_no.php` |
| `/opac/ajax_douban_image.php` | 404 `File not found.`                        | 无                      |
| `/opac/ajax_hist.php`         | 404 `File not found.`                        | 无                      |
| `/opac/ajax_douban.php`       | 200，但 `summary`/`author_intro`/`link` 为空 | 不要依赖                |

## 7. 其它检索与辅助接口

### 7.1 `POST /opac/ajax_search_spec.php`

请求（`application/x-www-form-urlencoded`）：

```text
authorValue=焦李成&pageSize=10&page=1
```

响应：

```json
{ "resultList": [], "total": "0" }
```

本次用 `焦李成`、`张`、`王`、`Jiao` 等值测试，均返回 0。接口可达，但没有观察到可用的
责任者规范记录；字段结构无法从非空样本确认。不要把它作为检索主路径。

### 7.2 `POST /opac/ajax_search_ebook.php`

请求：

```text
q=人工智能&sType=02&pageSize=10&page=1
```

响应：

```json
{ "resultList": null, "total": "0" }
```

本次用 `Python`、`人工智能` 等值测试，均返回 0。前端模板期望的电子书字段包括
`NUM`、`TITLE`、`AUTHOR`、`PUBLISHER`、`PUB_YEAR`、`FULL_LINK`、`E_LINK`、`SOURCE_NAME`，
但这些字段在本次测试中没有得到非空样本。该模块可能与电子书库授权或配置有关，
不要把“接口返回 200”当成“电子书可用”。

### 7.3 深链与页面跳转

| 接口                                                              | 行为                                       |
| ----------------------------------------------------------------- | ------------------------------------------ |
| `GET /opac/ajax_adv_jump.php?locale=zh_CN&sType0=any&q0=人工智能` | 302 到 `search_adv.php#/index?...`         |
| `GET /opac/ajax_adv_author_jump.php?marc_no=...`                  | 302 到 `search_adv.php#/index?sType0=03`   |
| `GET /opac/openlink.php?title=...`                                | 返回服务端渲染的检索结果 HTML，不是 JSON   |
| `GET /locale/ajax_change_locale.php?lan=English`                  | 200 空响应，设置页面语言；不是检索语言参数 |

深链适合给用户一个可点击的检索入口，不适合程序化取数。

### 7.4 首页与热门榜数据

首页小挂件：

| 接口                                    | 返回                                      | 缓存           |
| --------------------------------------- | ----------------------------------------- | -------------- |
| `GET /opac/ajax_topten_adv.php`         | HTML 热门检索词链接                       | `max-age=360`  |
| `GET /opac/ajax_top_lend_shelf.php`     | HTML 热门借阅（10 条）+ 热门图书（10 条） | `max-age=7200` |
| `GET /opac/ajax_topkeywords_js_adv.php` | HTML/JS 热词云数据（`options.list`）      | `max-age=360`  |

完整榜单页（HTML，表格 `table.table_line`，默认最多 100 条）：

| 页面                                       | 统计口径          | 列                                                             |
| ------------------------------------------ | ----------------- | -------------------------------------------------------------- |
| `/top/top_lend.php`                        | 近 3 个月借阅次数 | 排名、题名、责任者、出版信息、索书号、馆藏数、借阅册次、借阅比 |
| `/top/top_score.php?cls_no=ALL&sort=score` | 总体评价          | 排名、题名、责任者、出版信息、索书号、星级图片、评价人次       |
| `/top/top_shelf.php`                       | 收藏人次          | 排名、题名、责任者、出版信息、索书号、收藏人次                 |
| `/top/top_book.php`                        | 浏览次数          | 排名、题名、责任者、出版信息、索书号、浏览次数                 |
| `/opac/top100_adv.php`                     | 近 1 个月检索次数 | 热门检索词与次数（单元格文本形如 `人工智能 (48)`）             |

这些页面可以按中图法一级类目筛选（`?cls_no=A`、`?cls_no=T` 等）；评分页还可通过
`sort=score/person/best/worst` 切换口径。星级不是文本，需从 `star5.gif` 之类的图片名解析。
标题链接指向 `opac/item.php?marc_no=...`，可直接复用详情接口。

### 7.5 图书馆官网书单

图书馆官网 `https://library.xujc.com/` 首页“图书选项卡区域”提供 7 个栏目：

| 栏目                     | 首页 tab id            | 列表页                                                |
| ------------------------ | ---------------------- | ----------------------------------------------------- |
| “嘉”有新书               | 无卡片，直接链接列表页 | `https://library.xujc.com/wjwyxs/list.htm`            |
| ❤·嘉圖（图书借阅榜单）   | `jtbd`                 | `https://library.xujc.com/wwjtwtsjybdw_7884/list.htm` |
| 遇见Book（精读图书推荐） | `yjbk`                 | `https://library.xujc.com/yjBookwjdtstjw/list.htm`    |
| 专题书单                 | `ztsd`                 | `https://library.xujc.com/ztsd_7886/list.htm`         |
| 获奖图书推荐             | `recommend`            | `https://library.xujc.com/lxwxj/list.htm`             |
| 节日节气书单             | `time`                 | `https://library.xujc.com/mdwxj/list.htm`             |
| 码上看书                 | `data`                 | `https://library.xujc.com/snawxj/list.htm`            |

首页每个 tab 通常有 8 张 `.book-card`，可直接解析出：

- `.book-title`：题名（个别缺书名号，可按图书类型补齐）；
- `.book-author`：责任者（去掉“作者：”前缀）；
- `.book-meta span`：索书号、出版社；
- 卡片链接：多数指向 `catalog.xujc.com/opac/item.php?marc_no=...`，少数是官网推文或
  `gdread.sslibrary.com` 的电子书；
- `img`：封面，需相对 `https://library.xujc.com/` 补全。

判断图书与文章：有 `marc_no`、索书号或出版社的是图书；只有推文标题和日期的
`item_type` 应为 `article`，前端只做外链。列表页 `ul.NUDT-list05 li` 可解析标题、
日期和文章 URL；“嘉”有新书目前只有文章级信息，没有稳定书目元数据。

### 7.6 简单检索与多字段检索页面

`/opac/search.php` 与 `/opac/search_more.php` 是面向浏览器的 HTML 表单流程：

- `search.php` 的表单最终提交到 `openlink.php`，参数包括 `t`、`m`、`q`、`d`、`e`、
  `pn`、`i`、`o`、`da`、`l`、`locale`、`h`、`csrf_token`；
- 返回的是完整 HTML 页面，不是 JSON；
- 需要跟随页面结构、CSRF 或会话状态时容易失效。

程序化检索优先使用第 5 节的 `ajax_search_adv.php`，不要解析这两个 HTML 表单页。

## 8. 本项目的在线适配层

实现位置：

- [backend/app/services/catalog_service.py](backend/app/services/catalog_service.py)：
  OPAC 检索、详情与馆藏的解析和错误收敛；
- [backend/app/services/catalog_fields.py](backend/app/services/catalog_fields.py)：
  字段、排序与参数归一化；
- [backend/app/routers/catalog.py](backend/app/routers/catalog.py)：
  阅读端公开端点；
- [backend/app/tools/book_descriptions.py](backend/app/tools/book_descriptions.py)：
  online 模式下四个图书工具的描述。

### 8.1 公开端点

`BOOK_DATA_SOURCE=online` 时，前端图书检索页使用：

| 方法 | 路径                                       | 说明                                              |
| ---- | ------------------------------------------ | ------------------------------------------------- |
| GET  | `/api/v1/catalog/config`                   | 当前数据源、检索字段、能力开关与提示              |
| GET  | `/api/v1/catalog/search`                   | `q`、`field`、`page`、`size`、`sort`、`order`     |
| GET  | `/api/v1/catalog/books/{marc_no}`          | 书目详情 + 馆藏复本                               |
| GET  | `/api/v1/catalog/books/{marc_no}/holdings` | 复本馆藏地、架位与状态                            |
| GET  | `/api/v1/catalog/highlights`               | OPAC 热门榜与官网书单快照（每组 `limit` 上限 20） |

`db` 模式下检索/详情/馆藏返回 409，`config` 仍返回本地模式信息；本地面向管理端的
`/api/v1/books` 端点不变。

`search` 的应用层限制：

- `q` 不能为空；OPAC 没有浏览全部接口；
- `size` 上限 50（OPAC 本身接受更大值，但公开端点不放宽）；
- `field` 支持 `any/title/author/isbn/call_no`，服务层内部还支持
  `subject/classification/publisher/series`；
- 记录号（10 位数字）在任意词检索时会改走详情接口；
- 服务层把 OPAC 的 200 + `err`、空响应、非 JSON 响应统一转换为
  `CatalogError`，路由映射为 400/404/502/503。

### 8.2 四个图书工具

工具名保持不变，online 模式只替换实现与描述：

| 工具                  | online 行为                                                                                         |
| --------------------- | --------------------------------------------------------------------------------------------------- |
| `search_books`        | 支持 `field`（any/title/author/isbn/call_no/marc_no），返回 marc_no、题名、责任者、出版信息与索书号 |
| `get_book_detail`     | 支持 `title` 或 `marc_no`，解析 item.php 的书目字段与 ajax_item.php 的复本                          |
| `get_book_location`   | 优先 marc_no，其次 call_no（自动转大写），最后 title；返回各复本位置与状态                          |
| `recommend_books`     | 按偏好并发检索 OPAC，去重后最多 8 本；空偏好时按入藏日期取候选                                      |
| `get_book_highlights` | 读取热门榜与官网书单快照；`kind` 支持 borrow/score/favorite/view/search/curated                     |

工具描述会明确说明在线模式不含本地借阅状态、不能执行预约/委托/借阅操作；
游客模式不保存推荐记录，登录用户的推荐记录仍会写入 `RecommendationRecord`。

搜索页在 online 模式下隐藏本地分类、馆藏总数与“浏览全部馆藏”，详情抽屉展示
OPAC 的复本列表与“在 OPAC 查看原始记录”链接。本地管理端的图书增删改仍走本地库。

### 8.3 仍需注意

- OPAC 可能限流或临时不可用，服务层只做错误提示，不做自动重试；
- 在线馆藏状态按 OPAC 文本展示，不映射为本地 `available/borrowed/reserved`；
- 搜索结果的 `cost` 是服务端耗时字段，不是费用；
- 馆藏地分面可能包含 `ajax_adv_info.php` 配置里没有的代码，筛选值要用分面返回的 `code`。
- 热门/推荐快照由 `catalog_highlight_service` 每 6 小时刷新一次（可配置），单组抓取
  失败保留旧数据；管理员可调用 `POST /api/v1/admin/catalog/highlights/refresh` 立即刷新。

## 9. 接入建议

### 9.1 最小可用方案

1. 用 `ajax_adv_info.php` 缓存字段码、排序方式与展示标签（建议缓存 1 天）；
2. 用 `ajax_search_adv.php` 做关键词检索，默认 `fieldCode="any"`，`sortField="relevance"`，
   `pageSize` 取 10–20；
3. 需要馆藏地与状态时，拿 `marcRecNo` 调 `ajax_item.php`；
4. 需要摘要、丛编、主题时，再调 `item.php` 并解析 `dl.booklist`；
5. 所有请求由后端发起，前端只接收本项目的结构化结果。

### 9.2 数据映射

| OPAC 字段                     | 本项目可用字段                  | 说明                                                               |
| ----------------------------- | ------------------------------- | ------------------------------------------------------------------ |
| `marcRecNo`                   | `Book.marc_no`                  | 唯一记录号；详情与馆藏查询的键；按字符串保存，保留前导零           |
| `title`                       | `Book.title`                    | 题名                                                               |
| `author`                      | `Book.author`                   | 责任者                                                             |
| `publisher`                   | `Book.publisher`                | 出版社                                                             |
| `pubYear`                     | 无直接对应列                    | 年份是字符串，可能带方括号；不要误写到 `Book.category`             |
| `isbn`                        | `Book.isbn`                     | 可能为空                                                           |
| `callNo`                      | `Book.call_no`                  | 可能为空；架位回退时可用                                           |
| 馆藏地表 `title`              | `Location` / `Book.location_id` | 来自 `ajax_item.php`，不是搜索结果字段                             |
| 馆藏状态                      | `Book.status` 需归一化          | OPAC 文本（如“可借”）与本地枚举 `available/borrowed/reserved` 不同 |
| `docTypeName`                 | 无直接对应列                    | 它是文献类型，不是分类；不要写进 `Book.category`                   |
| `clsNoFacet` / `中图法分类号` | 可用于 `Book.category`          | 只有分类号，需映射为完整类别名后再复用                             |

OPAC 的一条书目可以对应多个复本、多个馆藏地，而本地 `Book.location_id` 是单一位置；
需要保留多馆藏时应在本地拆成馆藏表或只选一个主馆藏地，不要把多个馆藏地拼成一个字符串。

### 9.3 并发、缓存与错误处理

- 控制并发。OPAC 是面向读者的页面服务，不是为批量抓取设计的高吞吐 API；
- 对相同关键词的短时间重复请求做进程内短缓存，并给缓存设置分钟级 TTL；
- 区分三种“没有结果”：
  1. 请求成功、`total=0`（正常无命中）；
  2. 请求成功、响应体为空（输入不合法）；
  3. 请求成功、`err=true`（服务端参数/查询错误）；
- 对 HTTP 500、空响应、非 JSON 响应做重试或降级，但不要无限重试；
- 不要用前端直接 `fetch` 该接口：没有 CORS，且混合内容会被浏览器拦截；
- 不要信任 HTML 片段，展示前清洗；`lendAvl` 是可读 HTML，不是纯文本。

### 9.4 安全与合规

- 这些接口只返回公开书目信息，不需要登录凭据；不要发送读者账号、密码或借阅信息；
- 站点使用 HTTP，传输内容可能被中间人篡改；如部署环境允许，优先通过受信任网络访问，
  或由后端代理并做结果校验；
- 不要批量抓取与业务无关的全量数据；只取当前用户问题需要的结果；
- 页面结构和接口可能随 OPAC 升级变化（页脚版本号是线索），升级后重新跑本文的测试矩阵。

## 10. 未验证项与后续测试

以下内容本次没有确认，文档中不应视为承诺：

- HTTPS 是否在其他网络可用（当前网络 20 秒超时）；
- 登录后的预约、委托、收藏、评论、借阅历史等个人功能；
- `ajax_search_spec.php`、`ajax_search_ebook.php` 在非空数据下的完整字段结构；
- 馆藏状态的全部枚举（本次样本只观察到“可借”）；
- 全部馆藏地代码（本次分面观察到 5 个，配置只列出 3 个）；
- 高频并发下的限流、封禁或性能表现；
- 移动端/微信端是否有另一套 API；
- `deptUnionFacet`、多 `limiter` 叠加、多字段三条件以上的精确布尔语义；
- `sourceMarcRecNo` 与 `marcRecNo` 在合并记录中的差异（本次样本两者相同）。

## 11. 附录：最小复现脚本

```python
"""用真实 OPAC 检索并解析馆藏，便于复核文档中的结论。"""

import httpx
from bs4 import BeautifulSoup

BASE = "http://catalog.xujc.com/opac"


def search(keyword: str, *, field: str = "any", page: int = 1) -> dict:
    body = {
        "searchWords": [
            {"fieldList": [{"fieldCode": field, "fieldValue": keyword}]}
        ],
        "filters": [],
        "unionFilters": [],
        "limiter": [],
        "sortField": "relevance",
        "sortType": "desc",
        "pageSize": 20,
        "pageCount": page,
        "locale": "zh_CN",
        "first": True,
    }
    with httpx.Client(timeout=15.0) as client:
        resp = client.post(f"{BASE}/ajax_search_adv.php", json=body)
        resp.raise_for_status()
        data = resp.json()
    if data.get("err"):
        raise RuntimeError(data["errMsg"])
    return data


def holdings(marc_no: str) -> list[dict[str, str]]:
    with httpx.Client(timeout=15.0) as client:
        resp = client.get(f"{BASE}/ajax_item.php", params={"marc_no": marc_no})
        resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    rows = soup.select("table#item tr.whitetext")
    result = []
    for row in rows:
        cells = row.find_all("td")
        if len(cells) < 5:
            continue
        status = cells[4].find("font")
        result.append(
            {
                "call_no": cells[0].get_text(strip=True),
                "barcode": cells[1].get_text(strip=True),
                "location": cells[3].get_text(strip=True),
                "status": (status or cells[4]).get_text(strip=True),
            }
        )
    return result


if __name__ == "__main__":
    data = search("人工智能")
    print(data["total"], data["content"][0]["title"])
    for item in holdings(data["content"][0]["marcRecNo"]):
        print(item)
```

---

文档版本：2026-10-25。若 OPAC 升级或馆藏数据变化，请重新采集第 5.10 节的测试矩阵。
