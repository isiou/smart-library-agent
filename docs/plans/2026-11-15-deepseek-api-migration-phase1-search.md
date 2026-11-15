# DeepSeek API 迁移 Phase 1 实现计划：Search/Fetch 字段对齐

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 Search Provider 对齐官方最新契约：请求传 `ori_question`，响应映射 `site_icon`/`rerank_score`/`authority`，来源面板展示站点图标。

**Architecture:** `current_question` ContextVar 由 chat 路由设置、`search_web` 工具读取并传给 Provider；`SearchProvider.search` 抽象签名增加仅关键字参数 `ori_question`，只有 DeepSeek Provider 真正发送；`SearchResult` 增加三个可选字段，来源收集器透传 `site_icon` 到前端。

**Tech Stack:** FastAPI、httpx、ContextVar、Vue 3、pytest（离线 mock）。

**Spec:** `docs/specs/2026-11-15-deepseek-api-migration-design.md`（§3）

> 本计划只覆盖规格 P1。语音（P2）、附件/OCR（P3）、联网工具深度对齐（P4）各自另立计划。

## Global Constraints

- 虚拟环境在 `backend/.venv`，一律用 `.venv/Scripts/python.exe`，不用裸 `python`/`py`。
- 测试强制离线：不发起真实网络请求；httpx 用现有 `mock_httpx` fixture。
- 注释与 docstring 中文、单反引号引用标识符、无 Markdown 装饰；公共函数 Google 段名英文描述中文。
- 不自动重试 Search/Fetch（计费约定）；`localization` 不启用。
- 未提供 `ori_question` 时请求体必须与现状完全一致（现有快照测试锁住）。
- 前端处理器只写单个方法调用（Prettier 多语句陷阱）；CSS 只用 `style.css` 已有令牌。
- 提交信息风格：`feat-261115-…` / `test-261115-…`（类型-YYMMDD-中文描述）。
- 每个任务结束跑对应测试；全部任务完成后跑 `python start.py --check`。

---

### Task 1: SearchResult 新字段与 DeepSeek 映射

**Files:**

- Modify: `backend/app/services/search/base.py:15-27`（`SearchResult`）
- Modify: `backend/app/services/search/deepseek_search.py:43-84`（`_text` 附近与 `_map_item`）
- Test: `backend/tests/test_search_providers.py`（`TestDeepSeek` 内追加）

**Interfaces:**

- Consumes: 现有 `SearchResult` dataclass、`_map_item`、`mock_httpx` fixture。
- Produces: `SearchResult.site_icon: str = ""`、`SearchResult.rerank_score: float = 0.0`、`SearchResult.authority: int = -1`（-1 表示未知，与官方一致）。Task 3 依赖 `site_icon`。

- [ ] **Step 1: 写失败测试**

在 `backend/tests/test_search_providers.py` 的 `TestDeepSeek` 类内追加：

```python
    @pytest.mark.asyncio
    async def test_maps_ranking_and_icon_fields(self, mock_httpx):
        def handler(request):
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "t",
                            "url": "u",
                            "site_icon": "https://example.com/favicon.ico",
                            "rerank_score": 2.4,
                            "authority": 3,
                        }
                    ]
                },
            )

        mock_httpx(handler)
        results = await DeepSeekSearchProvider().search("q", 5)
        assert results[0].site_icon == "https://example.com/favicon.ico"
        assert results[0].rerank_score == 2.4
        assert results[0].authority == 3

    @pytest.mark.asyncio
    async def test_ranking_fields_degrade_on_bad_types(self, mock_httpx):
        def handler(request):
            return httpx.Response(
                200,
                json={"results": [{"site_icon": None, "rerank_score": "high", "authority": None}]},
            )

        mock_httpx(handler)
        results = await DeepSeekSearchProvider().search("q", 5)
        assert results[0].site_icon == ""
        assert results[0].rerank_score == 0.0
        assert results[0].authority == -1
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_search_providers.py -k "ranking" -n 0`
Expected: FAIL，`SearchResult` 无 `site_icon` 等属性（TypeError/AttributeError）。

- [ ] **Step 3: 实现字段与映射**

`backend/app/services/search/base.py` 的 `SearchResult` 在 `site_name` 之后追加：

```python
    site_icon: str = ""
    rerank_score: float = 0.0
    authority: int = -1
```

`backend/app/services/search/deepseek_search.py` 在 `_text` 之后追加两个安全转换函数：

```python
def _float(value: Any) -> float:
    """把数值字段安全转成 float；非数值降级为 0.0。"""
    if isinstance(value, bool):
        return 0.0
    return float(value) if isinstance(value, (int, float)) else 0.0


def _int(value: Any) -> int:
    """把整数字段安全转成 int；非整数降级为 -1（未知）。"""
    if isinstance(value, bool):
        return -1
    return value if isinstance(value, int) else -1
```

`_map_item` 的 `SearchResult(...)` 追加三个字段：

```python
        site_icon=_text(item.get("site_icon")),
        rerank_score=_float(item.get("rerank_score")),
        authority=_int(item.get("authority")),
```

- [ ] **Step 4: 运行测试确认通过**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_search_providers.py -n 0`
Expected: 全部 PASS（含既有快照测试）。

- [ ] **Step 5: 提交**

```bash
git add backend/app/services/search/base.py backend/app/services/search/deepseek_search.py backend/tests/test_search_providers.py
git commit -m "feat-261115-Search 结果映射站点图标与排序字段"
```

---

### Task 2: ori_question 全链路

**Files:**

- Modify: `backend/app/utils/context.py`（新增 ContextVar）
- Modify: `backend/app/services/search/base.py:140-147`（抽象签名）
- Modify: `backend/app/services/search/bocha.py:46`、`baidu.py:46`、`searxng.py:45`（签名兼容）
- Modify: `backend/app/services/search/deepseek_search.py:106-127`（发送字段）
- Modify: `backend/app/tools/online_search.py:12,66`（读取并传递）
- Modify: `backend/app/routers/chat.py:47-49,651,780`（设置与重置）
- Test: `backend/tests/test_search_providers.py`（`TestDeepSeek` 与 `TestToolIntegration`）

**Interfaces:**

- Consumes: Task 1 的 `SearchResult`；现有 `current_user_id` 等 ContextVar 的设置/重置模式（chat.py 的 token 列表）。
- Produces: `app.utils.context.current_question: ContextVar[str]`（默认 `""`）；`SearchProvider.search(query, limit, *, ori_question: str = "")`。P2–P4 不改此签名。

- [ ] **Step 1: 写失败测试**

`TestDeepSeek` 内追加：

```python
    @pytest.mark.asyncio
    async def test_ori_question_is_forwarded(self, mock_httpx):
        seen = {}

        def handler(request):
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json={"results": []})

        mock_httpx(handler)
        await DeepSeekSearchProvider().search("q", 5, ori_question="帮我找三体的相关资料")
        assert seen["body"]["ori_question"] == "帮我找三体的相关资料"

    @pytest.mark.asyncio
    async def test_ori_question_omitted_when_empty(self, mock_httpx):
        seen = {}

        def handler(request):
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json={"results": []})

        mock_httpx(handler)
        await DeepSeekSearchProvider().search("q", 5)
        assert "ori_question" not in seen["body"]
```

`TestToolIntegration` 内追加（验证工具从 ContextVar 取值）：

```python
    @pytest.mark.asyncio
    async def test_tool_passes_current_question_as_ori_question(self, monkeypatch):
        seen = {}

        class FakeProvider:
            name = "fake"

            async def search(self, query, limit, *, ori_question=""):
                seen["ori_question"] = ori_question
                return []

        monkeypatch.setattr("app.tools.online_search.get_search_provider", lambda: FakeProvider())
        from app.tools.online_search import search_web
        from app.utils.context import current_question

        token = current_question.set("最近有什么科幻新书")
        try:
            await search_web.ainvoke({"query": "科幻新书"})
        finally:
            current_question.reset(token)
        assert seen["ori_question"] == "最近有什么科幻新书"
```

同时把 `TestToolIntegration` 中所有既有 FakeProvider 的 `async def search(self, query, limit):` 改为 `async def search(self, query, limit, *, ori_question=""):`（用 grep 数命中：`grep -n "async def search(self, query, limit)" backend/tests/test_search_providers.py`，逐一修改，预计 4 处左右；漏改会在调用时 TypeError）。

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_search_providers.py -k "ori_question" -n 0`
Expected: FAIL（`search()` 不接受 `ori_question` 关键字）。

- [ ] **Step 3: 实现 ContextVar 与签名**

`backend/app/utils/context.py` 在 `web_search_allowed` 定义之后追加：

```python
# 本轮用户原始问题：搜索工具把它作为 ori_question 传给搜索服务，帮助理解检索意图。
current_question: contextvars.ContextVar[str] = contextvars.ContextVar("current_question", default="")
```

并把 `"current_question"` 加入 `__all__`（按字母序插在 `current_cards` 之后）。

`backend/app/services/search/base.py` 抽象方法改为：

```python
    @abstractmethod
    async def search(self, query: str, limit: int, *, ori_question: str = "") -> list[SearchResult]:
        """执行搜索，返回不超过 `limit` 条结果，失败时抛 `SearchProviderError`。

        Args:
            query: 检索词。
            limit: 最多返回的结果条数。
            ori_question: 触发搜索的用户原始问题；不支持的 Provider 可忽略。
        """
```

`bocha.py`、`baidu.py`、`searxng.py` 的 `search` 签名同样改为 `async def search(self, query: str, limit: int, *, ori_question: str = "") -> list[SearchResult]:`，函数体不变。

- [ ] **Step 4: 实现 DeepSeek 发送与工具接线**

`backend/app/services/search/deepseek_search.py` 的 `search` 改为：

```python
    async def search(self, query: str, limit: int, *, ori_question: str = "") -> list[SearchResult]:
        """执行 DeepSeek 搜索，畸形响应降级为空结果。

        Args:
            query: 检索词。
            limit: 最多返回的结果条数。
            ori_question: 触发搜索的用户原始问题，非空时随请求发送。
        """
        payload = {
            "query": _normalize_query(query),
            "count": max(1, min(limit, MAX_COUNT)),
            "need_content": DEEPSEEK_SEARCH_NEED_CONTENT,
        }
        question = (ori_question or "").strip()[:MAX_QUERY_CHARS]
        if question:
            payload["ori_question"] = question
        body = await request_json(
            tools_endpoint(DEEPSEEK_SEARCH_BASE_URL, "search"),
            json_body=payload,
            headers=_headers(),
        )
        entries = body.get("results") if isinstance(body, dict) else None
        if not isinstance(entries, list):
            logger.warning("deepseek search payload has no usable results array; degrading to empty")
            entries = []
        return build_results(entries, _map_item, limit)
```

`backend/app/tools/online_search.py`：导入行改为 `from app.utils.context import current_question, get_sources_collector, web_search_blocked`；调用改为：

```python
        results = await provider.search(query, limit, ori_question=current_question.get() or query)
```

`backend/app/routers/chat.py`：导入块（47–49 行附近）加入 `current_question`；在 `token_web_search = web_search_allowed.set(bool(body.web_search))` 之后追加：

```python
        token_question = current_question.set(body.content)
```

在 `finally` 的 `web_search_allowed.reset(token_web_search)` 之后追加：

```python
                current_question.reset(token_question)
```

- [ ] **Step 5: 运行测试确认通过**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_search_providers.py tests/test_chat_streaming.py -n 0`
Expected: 全部 PASS。

- [ ] **Step 6: 提交**

```bash
git add backend/app/utils/context.py backend/app/services/search/ backend/app/tools/online_search.py backend/app/routers/chat.py backend/tests/test_search_providers.py
git commit -m "feat-261115-Search 请求携带用户原始问题 ori_question"
```

---

### Task 3: 来源面板展示站点图标

**Files:**

- Modify: `backend/app/tools/online_search.py:83-93`（收集器载荷）
- Modify: `frontend/src/components/chat/ChatBubble.vue:460-485`（网络来源条目）
- Test: `backend/tests/test_search_providers.py`（`TestToolIntegration` 追加）

**Interfaces:**

- Consumes: Task 1 的 `SearchResult.site_icon`；`SourcesCollector.add` 原样透传 dict 字段。
- Produces: 来源条目含 `site_icon`（随 `sources` SSE 帧与 `chat_messages.sources` 落库）；前端 `.source-icon` 样式。

- [ ] **Step 1: 写失败测试**

`TestToolIntegration` 内追加：

```python
    @pytest.mark.asyncio
    async def test_tool_publishes_site_icon(self, monkeypatch):
        class FakeProvider:
            name = "fake"

            async def search(self, query, limit, *, ori_question=""):
                from app.services.search.base import SearchResult

                return [
                    SearchResult(
                        title="t",
                        url="https://x/one",
                        site_icon="https://x/favicon.ico",
                    )
                ]

        monkeypatch.setattr("app.tools.online_search.get_search_provider", lambda: FakeProvider())
        from app.tools.online_search import search_web
        from app.utils.context import SourcesCollector, current_sources

        collector = SourcesCollector()
        token = current_sources.set(collector)
        try:
            await search_web.ainvoke({"query": "q"})
        finally:
            current_sources.reset(token)
        assert collector.items[0]["site_icon"] == "https://x/favicon.ico"
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_search_providers.py -k site_icon -n 0`
Expected: FAIL，KeyError `site_icon`。

- [ ] **Step 3: 后端透传**

`backend/app/tools/online_search.py` 收集器载荷（`"site_name": result.site_name,` 之后）追加：

```python
                    "site_icon": result.site_icon,
```

- [ ] **Step 4: 前端渲染**

`frontend/src/components/chat/ChatBubble.vue` 网络来源 `<a>` 内、`source-index` 之后、`source-title` 之前插入：

```html
<img
  v-if="src.site_icon"
  :src="src.site_icon"
  class="source-icon"
  alt=""
  loading="lazy"
  @error="hideSourceIcon"
/>
```

script setup 中（`useSpeech` 解构附近）追加单语句处理器：

```js
/** 站点图标加载失败时隐藏，避免破图。 */
function hideSourceIcon(event) {
  event.target.style.display = 'none'
}
```

样式区（`.source-site` 附近）追加，尺寸与现有 12px 图标一致：

```css
.source-icon {
  width: 12px;
  height: 12px;
  border-radius: 2px;
  flex-shrink: 0;
}
```

- [ ] **Step 5: 运行测试与前端守卫**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_search_providers.py -n 0`
Expected: PASS。
Run: `cd frontend && npm run verify && npm run build`
Expected: 模板绑定守卫与构建通过。

- [ ] **Step 6: 提交**

```bash
git add backend/app/tools/online_search.py backend/tests/test_search_providers.py frontend/src/components/chat/ChatBubble.vue
git commit -m "feat-261115-网络来源面板展示站点图标"
```

---

### Task 4: P1 文档同步与全量守卫

**Files:**

- Modify: `backend/README.md`（Search Provider 字段说明，若有）
- Modify: `AGENTS.md`（§3.2 补一句 `ori_question` 契约，若守卫测试已覆盖则只写约束）

**Interfaces:**

- Consumes: Task 1–3 的全部改动。
- Produces: 文档与代码一致，`python start.py --check` 全绿。

- [ ] **Step 1: 同步文档**

`grep -n "need_content\|Search API\|ori_question" backend/README.md AGENTS.md`：凡描述 Search 请求字段处补 `ori_question`（用户原始问题，经 `current_question` ContextVar 传入，取不到时退回检索词）；响应字段处补 `site_icon`/`rerank_score`/`authority`。AGENTS.md §3.2 追加一条：`search_web` 必须把 `current_question` 作为 `ori_question` 传给 Provider，取不到时退回 `query`；Provider 在 `ori_question` 归一化为空时省略该键。不改动任何计数数字。

- [ ] **Step 2: 格式化与全量守卫**

Run: `cd frontend && npx prettier --config .prettierrc --write ../backend/README.md ../AGENTS.md`
Run: `python start.py --check`
Expected: pytest、ruff check、ruff format --check、check_docs、前端 format/verify/build 全部通过。

- [ ] **Step 3: 提交**

```bash
git add backend/README.md AGENTS.md
git commit -m "docs-261115-同步 Search 字段对齐说明"
```
