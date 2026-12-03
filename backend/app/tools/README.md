# 工具模块大纲

本文件是 `app/tools/` 的**索引大纲**：分组、职责一句话与参数速览，供维护时对照。
**契约正典是每个 `@tool` 函数的五段式 docstring**（工具作用 / 使用条件 / 参数与可选 /
返回值 / 失败与边界），模型可见的描述就是它；改行为必须同步 docstring，本文件只跟着改索引。

## 通用约定

- **工具名 = 函数名**（`@tool` 从函数名推导 `tool.name`），动词开头。改名要同步三处：
  `registry.py`、`app/prompts/` 的 `TOOL_GUIDANCE`「场景 → 工具速查」表、前端
  `src/utils/toolMeta.js`；历史消息里的旧名登记进 `toolMeta.js` 的 `LEGACY_TOOL_ALIASES`。
  `tests/test_feedback_and_registry.py` 与 `tests/test_prompts.py` 锁定这三份清单。
- **入参**统一经 `app/tools/arguments.py` 的 `clean_text()` / `clamp_int()` 清理与限界；
  `tool_guard()` 把未捕获异常收敛为固定提示。错误文本不得包含异常类型、SQL、文件路径或配置项。
- **返回值**一律面向模型的中文文本；书目类工具（检索 / 详情 / 架位 / 推荐）另经
  `common.py::publish_books_card()` 发布书目卡片，检索类工具经 `SourcesCollector`
  发布 `[参考 N]` 引用并把编号写回给模型。
- **db / online 双模式**：图书四工具在两种数据源下共用同一工具名，只替换描述
  （`book_descriptions.py`），避免两套工具名漂移。
- 单个工具的适用 / 不适用、参数、返回与失败边界见该函数 docstring，此处不重复。

## 工具一览（31 个）

### 通用与交互

| 工具                   | 职责                                      | 参数                                       | 模块                  |
| ---------------------- | ----------------------------------------- | ------------------------------------------ | --------------------- |
| `get_current_datetime` | 取当前北京时间、日期与星期                | 无                                         | `utility.py`          |
| `ask_user`             | 歧义需求展示有限选项表单（return_direct） | title / description / questions / submit_* | `ask_user.py`         |
| `get_library_workflow` | 展示「寻找一本书」流程卡                  | workflow_id                                | `library_workflow.py` |
| `render_svg`           | 展示 Agent 绘制的静态 SVG 预览            | title, svg                                 | `svg_preview.py`      |

### 书目（db / online 双模式）

| 工具                  | 职责                       | 参数                      | 模块                 |
| --------------------- | -------------------------- | ------------------------- | -------------------- |
| `search_books`        | 馆藏书目检索               | query / field / limit     | `book_search.py`     |
| `get_book_detail`     | 单书详情 + 同作者/同类线索 | marc_no / title           | `book_detail.py`     |
| `get_book_location`   | 复本架位与借阅状态         | marc_no / call_no / title | `book_location.py`   |
| `recommend_books`     | 按偏好荐书并写推荐记录     | preferences / limit       | `book_recommend.py`  |
| `get_book_highlights` | 榜单、馆员书单与新书到馆   | kind / limit              | `book_highlights.py` |

### 读者账户与社群

| 工具                          | 职责                   | 参数                    | 模块        |
| ----------------------------- | ---------------------- | ----------------------- | ----------- |
| `get_my_borrowing`            | 本人借阅记录与应还状态 | 无                      | `reader.py` |
| `get_my_reading_profile`      | 本人确定性阅读画像     | 无                      | `reader.py` |
| `find_reading_peers`          | 兴趣相近的学习伙伴     | limit                   | `reader.py` |
| `list_reading_communities`    | 可见阅读社群           | limit                   | `reader.py` |
| `remember_user_preference`    | 明确表达的稳定偏好落库 | tag / detail            | `memory.py` |
| `log_recommendation_feedback` | 荐书反馈落库           | book_title / interested | `memory.py` |

### 馆藏与空间分析（管理员）

| 工具                      | 职责                           | 参数 | 模块                       |
| ------------------------- | ------------------------------ | ---- | -------------------------- |
| `get_collection_insights` | 采购 / 闲置 / 重复复本分析快照 | kind | `collection_management.py` |
| `get_space_utilization`   | 空间使用与研讨室利用快照       | kind | `space_usage.py`           |

### 资料检索与联网

| 工具                    | 职责                      | 参数                  | 模块                  |
| ----------------------- | ------------------------- | --------------------- | --------------------- |
| `search_knowledge_base` | 规章与服务知识库 RAG 检索 | query / scope / limit | `knowledge_search.py` |
| `search_web`            | 联网搜索公开网络信息      | query / limit         | `online_search.py`    |
| `fetch_web_page`        | 抓取网页正文 / 图片直链   | url                   | `web_fetch.py`        |
| `search_web_images`     | 联网搜索可溯源网页图片    | query                 | `image_search.py`     |

### 特藏数字人文

| 工具                            | 职责                   | 参数                            | 模块                    |
| ------------------------------- | ---------------------- | ------------------------------- | ----------------------- |
| `search_special_collections`    | 特藏条目检索           | query / collection_type / limit | `special_collection.py` |
| `get_special_collection_detail` | 特藏条目著录与正文     | collection_item_id              | `special_collection.py` |
| `get_scholar_profile`           | 红树学人论文与机构档案 | scholar_item_id                 | `special_collection.py` |
| `list_special_exhibitions`      | 已发布特藏数字展览     | limit                           | `special_collection.py` |
| `get_special_exhibition_detail` | 展览展线与展项说明     | exhibition_id                   | `special_collection.py` |

### 活动、消息与推广

| 工具                         | 职责                         | 参数                      | 模块                    |
| ---------------------------- | ---------------------------- | ------------------------- | ----------------------- |
| `list_activities`            | 活动中心排期活动与报名       | when / keyword / limit    | `activity.py`           |
| `get_activity_detail`        | 单场活动详情                 | activity_id               | `activity.py`           |
| `list_reading_activities`    | 阅读活动档案文章（非排期）   | project / keyword / limit | `reading_activities.py` |
| `search_latest_news`         | 最新消息、通知与讲座预告     | query / category / limit  | `latest_news.py`        |
| `get_latest_news_detail`     | 官网消息全文                 | news_id                   | `latest_news.py`        |
| `generate_reading_promotion` | 书评 / 荐书文案 / 读书会策划 | book_title / kind         | `reading_promotion.py`  |
